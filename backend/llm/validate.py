"""Check the scorer's decoded answer against the whole contract, before `combine` reads it.
The grammar guarantees the shape, not the meaning; every correction is recorded and
counted, so a level nulled here can be told from one the model left null. The rules:

- Evidence is article ids that were sent; indicator names are dropped (the data is
  scored in code, so citing it would count it twice) and counted apart.
- A level needs surviving evidence, a quote copied from a cited article, and at least
  one cited article that was not a headline alone; otherwise it becomes null.
- A scheduled event needs a strict ISO date inside the horizon and written in its
  article, a sent article, a known question and direction, and not a routine deadline.
- The conflict and investability readings are held to the same evidence rules as a level,
  and a conflict with a size but no theatre is read as fought abroad, the smaller addition.
"""

from __future__ import annotations

import datetime as dt
import re
import unicodedata
from collections.abc import Sequence
from typing import Any

from backend.llm import instrument
from backend.util import indicators
from backend.util.shapes import ScorerPayload

__all__ = ["validate", "ValidationResult", "COUNT_KEYS", "ROUTINE_DEADLINE_PATTERNS",
           "article_texts", "title_only_ids", "date_in_text", "is_routine_deadline",
           "normalise_quote_text", "quote_found", "QUOTE_MATCH", "QUOTE_MIN_WORDS", "empty_addon"]

COUNT_KEYS = (
    "levels_nulled_no_evidence",
    "levels_nulled_quote_not_found",
    "levels_nulled_title_only",
    "levels_out_of_range",
    "evidence_dropped",
    "evidence_dropped_non_article",
    "events_dropped",
    "events_dropped_date_not_in_article",
    "events_dropped_routine_deadline",
    "addons_nulled",
)

#: How a quote is matched against the cited articles' text.
#: ``"exact"``: the normalised quote is a substring of one cited article's
#: normalised text. ``"ordered_90"``: at least 90% of the quote's words appear
#: in order in one cited article (a fallback for near-misses). ``"report"``:
#: count and record, never null.
QUOTE_MATCH = "exact"
QUOTE_MIN_WORDS = 4
QUOTE_ORDERED_SHARE = 0.9

_CURLY = str.maketrans({
    "‘": "'", "’": "'", "‚": "'", "‛": "'",
    "“": '"', "”": '"', "„": '"', "‟": '"',
    "′": "'", "″": '"', "´": "'", "`": "'",
    "–": "-", "—": "-", "−": "-", " ": " ",
})
_EDGE_PUNCT = ".,;:!?\"'()[]{}<>…-/\\|*_~`"


def normalise_quote_text(text: Any) -> str:
    """Return `text` lower-cased, quotes and dashes straightened, whitespace collapsed, ends stripped.

    The same function runs on the quote and on the article text, so a curly
    apostrophe on one side cannot fail the match.

    Args:
        text: Any value; None becomes the empty string.

    Returns:
        The normalised text.
    """
    s = unicodedata.normalize("NFC", str(text or "")).translate(_CURLY).lower()
    s = re.sub(r"\s+", " ", s).strip()
    return s.strip(_EDGE_PUNCT + " ")


def _words(text: str) -> list[str]:
    """Return the words of `text` with edge punctuation stripped, empty ones dropped."""
    return [w.strip(_EDGE_PUNCT) for w in text.split() if w.strip(_EDGE_PUNCT)]


def _ordered_share(quote_words: list[str], text_words: list[str]) -> float:
    """The share of `quote_words` that appear in `text_words` in order."""
    if not quote_words:
        return 0.0
    hit = 0
    pos = 0
    for w in quote_words:
        try:
            pos = text_words.index(w, pos) + 1
            hit += 1
        except ValueError:
            continue
    return hit / len(quote_words)


def quote_found(quote: Any, texts: Sequence[str], *, mode: str | None = None) -> bool:
    """Return whether `quote` is copied from one of `texts`.

    A quote shorter than `QUOTE_MIN_WORDS` never counts: below that a match says
    nothing about the article.

    Args:
        quote: The model's quote; any value, normalised as text.
        texts: The cited articles' texts.
        mode: `"exact"` or `"ordered_90"` (see `QUOTE_MATCH`); defaults to `QUOTE_MATCH`.

    Returns:
        True if the quote matches one text.
    """
    mode = mode or QUOTE_MATCH
    q = normalise_quote_text(quote)
    qw = _words(q)
    if len(qw) < QUOTE_MIN_WORDS:
        return False
    for t in texts:
        nt = normalise_quote_text(t)
        if q in nt:
            return True
        if mode == "ordered_90" and _ordered_share(qw, _words(nt)) >= QUOTE_ORDERED_SHARE:
            return True
    return False


#: An event whose text matches one of these (case-insensitive, anywhere in the
#: text) is a routine, recurring deadline and is dropped. Elections,
#: referendums, court rulings, votes, treaty and sanction dates, summits,
#: strikes, debt maturities and central bank decisions match none of them.
ROUTINE_DEADLINE_PATTERNS = (
    r"deadline",
    r"filing",
    r"due date",
    r"payment date",
    r"tax return",
    r"tax payment",
    r"statistical release",
    r"data release",
    r"release of .* data",
    r"scheduled session",
    r"regular session",
    r"quarterly",
    r"monthly",
    r"annual report",
    r"earnings",
)
_ROUTINE_DEADLINE_RE = re.compile("|".join(f"(?:{p})" for p in ROUTINE_DEADLINE_PATTERNS),
                                  re.IGNORECASE)


def is_routine_deadline(text: str) -> bool:
    """Return whether an event's text reads as a routine, recurring deadline.

    Args:
        text: The event's description.

    Returns:
        True if it matches one of `ROUTINE_DEADLINE_PATTERNS`.
    """
    return bool(text) and _ROUTINE_DEADLINE_RE.search(text) is not None


_MONTHS = ("january", "february", "march", "april", "may", "june", "july",
           "august", "september", "october", "november", "december")


def article_texts(payload: ScorerPayload) -> dict[str, str]:
    """Return everything the model could read about each article, keyed by id.

    The title, date and digest fields of every article, and the body of those sent
    in full: what quotes and event dates are checked against.

    Args:
        payload: The scorer payload as sent.

    Returns:
        Article id to its text, the parts joined by newlines.
    """
    texts: dict[str, list[str]] = {}
    for a in payload.get("articles") or []:
        parts = [str(a.get("title") or ""), str(a.get("published") or "")]
        digest = a.get("digest") or {}
        for v in digest.values():
            parts.append(" ".join(map(str, v)) if isinstance(v, list) else str(v or ""))
        texts.setdefault(a.get("id"), []).extend(parts)
    for f in payload.get("full_texts") or []:
        texts.setdefault(f.get("id"), []).append(str(f.get("text") or ""))
    return {aid: "\n".join(p) for aid, p in texts.items() if aid}


def title_only_ids(payload: ScorerPayload) -> list[str]:
    """Return the ids of the articles the model saw as a headline alone.

    Args:
        payload: The scorer payload as sent.

    Returns:
        The ids whose `body_status` is `title-only` (or missing).
    """
    return [a.get("id") for a in payload.get("articles") or []
            if a.get("id") and a.get("body_status", "title-only") == "title-only"]


def date_in_text(when: dt.date, text: str) -> bool:
    """Return whether `when` is written in `text`, as day-month or month-year.

    Accepts "3 November", "November 3", "Nov. 3rd", "3 Nov 2026", "November 2026",
    "2026-11-03", "3/11/2026" and "11/3/2026"; not the year or the month alone.

    Args:
        when: The date to find.
        text: The article text.

    Returns:
        True if one of the accepted forms appears.
    """
    if not text:
        return False
    t = text.lower()
    month = _MONTHS[when.month - 1]
    mon = month[:3]
    d, y = when.day, when.year
    month_re = rf"(?:{month}|{mon}\.?)"
    day_re = rf"{d}(?:st|nd|rd|th)?"
    patterns = [
        rf"\b{day_re}\s+(?:of\s+)?{month_re}\b",
        rf"\b{month_re}\s+{day_re}\b",
        rf"\b{month_re},?\s+{y}\b",
        rf"\b{y}-{when.month:02d}-{d:02d}\b",
        rf"\b{d}[/.]{when.month}[/.]{y}\b",
        rf"\b{d:02d}[/.]{when.month:02d}[/.]{y}\b",
        rf"\b{when.month}[/.]{d}[/.]{y}\b",
        rf"\b{when.month:02d}[/.]{d:02d}[/.]{y}\b",
    ]
    return any(re.search(pat, t) for pat in patterns)


#: Registry codes and labels, lower-cased, so an indicator cited as evidence can
#: be told from an invented article id when it is counted.
_INDICATOR_NAMES = {
    s.lower()
    for code, spec in indicators.INDICATOR_REGISTRY.items()
    for s in (code, spec["label"], spec["label"].split(" (")[0])
}


class ValidationResult(dict):
    """The checked answer, plus what was wrong with it.

    A dict so it can go straight into JSONB, with the fields named rather than
    positional: `answer`, `violations`, `counts`.
    """

    @property
    def violations(self) -> list[dict[str, Any]]:
        """Every problem found, in the order found."""
        return self["violations"]

    @property
    def counts(self) -> dict[str, int]:
        """The tallies, one per `COUNT_KEYS`."""
        return self["counts"]

    @property
    def ok(self) -> bool:
        """Whether nothing was wrong."""
        return not self["violations"]


def _looks_like_indicator(item: str) -> bool:
    """Return whether an evidence item names a registry indicator rather than an article."""
    text = item.strip().lower()
    if text in _INDICATOR_NAMES:
        return True
    # "Inflation (% y/y) 8.7%" or "FP.CPI.TOTL.ZG: 8.72" still name the indicator.
    return any(name in text for name in _INDICATOR_NAMES if len(name) > 5)


_EVENT_DATE_RE = re.compile(instrument.EVENT_DATE_CONSTRAINT["pattern"])


def _parse_date(raw: Any) -> dt.date | None:
    """Return `raw` as a date if it is a strict YYYY-MM-DD string, else None."""
    # The schema's own pattern, not just its length: `date.fromisoformat`
    # also reads ISO week dates ("2026-W51-2"), which are ten characters too.
    if not isinstance(raw, str) or len(raw.strip()) != 10 or not _EVENT_DATE_RE.fullmatch(raw.strip()):
        return None
    try:
        return dt.date.fromisoformat(raw.strip())
    except ValueError:
        return None


def validate(
    answer: Any,
    *,
    article_ids: Sequence[str] = (),
    run_date: dt.date | None = None,
    texts: dict[str, str] | None = None,
    title_only: Sequence[str] = (),
    addons: bool = True,
) -> ValidationResult:
    """Validate a decoded checklist answer against the full contract.

    Args:
        answer: What the model returned, already JSON-decoded (anything: a non-dict
            yields a None answer and one violation).
        article_ids: The ids that were actually sent, so a citation of an
            article that was never supplied can be dropped.
        run_date: The date the evidence is read as of; the scheduled-event
            horizon is measured from it. Defaults to today, local time.
        texts: `article_texts(payload)`. When given, a level's quote must be copied
            from an article it cites and an event's date must be written in its
            article; when None both checks are skipped.
        title_only: The ids the model saw as a headline alone. A level whose
            only evidence is such articles is nulled and counted (a tripwire:
            selection sends none, so it should always be 0).
        addons: Whether the instrument asked for the conflict and investability readings;
            False leaves both null without a violation.

    Returns:
        A :class:`ValidationResult` carrying the cleaned answer under
        ``"answer"``, every problem under ``"violations"`` and the tallies
        under ``"counts"``.
    """
    violations: list[dict[str, Any]] = []
    counts: dict[str, int] = {k: 0 for k in COUNT_KEYS}
    run_date = run_date or dt.date.today()

    if not isinstance(answer, dict):
        return ValidationResult({
            "answer": None,
            "violations": [{"field": "<root>", "problem": "not an object",
                            "raw": type(answer).__name__}],
            "counts": counts,
        })

    known = set(article_ids)
    headline_only = set(title_only)
    cleaned: dict[str, Any] = {"questions": {}}

    _check_questions(answer, cleaned, violations, counts, known, headline_only, texts)
    _check_addons(answer, cleaned, violations, counts, known, headline_only, texts, addons)
    _check_events(answer, cleaned, violations, counts, known, texts, run_date)
    _check_flags(answer, cleaned, violations)

    summary = answer.get("bullet_summary")
    if not isinstance(summary, str) or not summary.strip():
        violations.append({"field": "bullet_summary", "problem": "missing",
                           "raw": summary})
        summary = ""
    cleaned["bullet_summary"] = summary.strip()

    return ValidationResult({"answer": cleaned, "violations": violations, "counts": counts})


def _parse_level(qid: str, level: Any, violations: list[dict[str, Any]], counts: dict[str, int]) -> int | None:
    """Return the answered level as an int in range, or None (recording why)."""
    level_max = instrument.SCORING["level_max"]
    if level is not None:
        try:
            as_int = int(round(float(level)))
        except (TypeError, ValueError):
            violations.append({"field": f"{qid}.level", "problem": "not a number",
                               "raw": level})
            as_int = None
        if as_int is not None and not (0 <= as_int <= level_max):
            violations.append({"field": f"{qid}.level", "problem": "out of range",
                               "raw": level})
            counts["levels_out_of_range"] += 1
            as_int = None
        level = as_int
    return level


def _clean_evidence(qid: str, raw_evidence: Any, violations: list[dict[str, Any]], counts: dict[str, int],
                    known: set[str]) -> list[str]:
    """Return the cited ids that were sent, in order and once each, recording every one dropped."""
    if not isinstance(raw_evidence, list):
        violations.append({"field": f"{qid}.evidence", "problem": "not a list",
                           "raw": raw_evidence})
        raw_evidence = []
    evidence: list[str] = []
    for item in raw_evidence:
        text = item.strip() if isinstance(item, str) else item
        if text in known and text not in evidence:
            evidence.append(text)
        elif text in evidence:
            continue
        elif isinstance(text, str) and _looks_like_indicator(text):
            counts["evidence_dropped_non_article"] += 1
            violations.append({"field": f"{qid}.evidence", "problem": "indicator cited",
                               "raw": item})
        else:
            counts["evidence_dropped"] += 1
            violations.append({"field": f"{qid}.evidence", "problem": "unknown article",
                               "raw": item})
    return evidence


def _check_questions(answer: dict[str, Any], cleaned: dict[str, Any], violations: list[dict[str, Any]],
                     counts: dict[str, int], known: set[str], headline_only: set[str],
                     texts: dict[str, str] | None) -> None:
    """Fill `cleaned["questions"]`: each level kept only with sent evidence and a found quote."""
    for qid in instrument.QUESTION_IDS:
        row = answer.get(qid)
        if not isinstance(row, dict):
            violations.append({"field": qid, "problem": "missing", "raw": row})
            cleaned["questions"][qid] = {"level": None, "evidence": [], "quote": "", "note": ""}
            continue

        level = _parse_level(qid, row.get("level"), violations, counts)

        evidence = _clean_evidence(qid, row.get("evidence"), violations, counts, known)

        if level is not None and not evidence:
            # A level with nothing behind it is the model's reputation of the country.
            violations.append({"field": f"{qid}.level", "problem": "no evidence",
                               "raw": level})
            counts["levels_nulled_no_evidence"] += 1
            level = None

        quote = row.get("quote")
        quote = quote.strip() if isinstance(quote, str) else ""
        if level is not None and texts is not None:
            # An id that exists says nothing about the question; copied words do.
            cited_texts = [texts.get(aid, "") for aid in evidence]
            if not quote_found(quote, cited_texts):
                violations.append({"field": f"{qid}.quote", "problem": "quote not found",
                                   "raw": quote})
                counts["levels_nulled_quote_not_found"] += 1
                if QUOTE_MATCH != "report":
                    level = None

        if level is not None and evidence and all(aid in headline_only for aid in evidence):
            # A level built on eight to twelve words of headline; selection sends none, so this should be 0.
            violations.append({"field": f"{qid}.level", "problem": "title-only evidence",
                               "raw": level})
            counts["levels_nulled_title_only"] += 1
            level = None

        cleaned["questions"][qid] = {
            "level": level,
            "evidence": evidence,
            "quote": quote,
            "note": (row.get("note") or "").strip() if isinstance(row.get("note"), str) else "",
        }


def empty_addon(name: str) -> dict[str, Any]:
    """Return a reading that says nothing: every value field null, no evidence.

    Args:
        name: `conflict` or `investability`.

    Returns:
        The null reading, in the shape `_check_addons` writes.
    """
    values = {"scale": None, "theatre": None, "facts": None} if name == "conflict" else {"status": None}
    return {**values, "evidence": [], "quote": "", "note": ""}


def _check_addons(answer: dict[str, Any], cleaned: dict[str, Any], violations: list[dict[str, Any]],
                  counts: dict[str, int], known: set[str], headline_only: set[str],
                  texts: dict[str, str] | None, asked: bool) -> None:
    """Set `cleaned["conflict"]` and `cleaned["investability"]`, each kept only with sent evidence and a found quote."""
    for name in instrument.ADDONS:
        row = answer.get(name)
        if not isinstance(row, dict):
            if asked:
                violations.append({"field": name, "problem": "missing", "raw": row})
            cleaned[name] = empty_addon(name)
            continue

        field = f"{name}.{instrument.ADDON_VALUE_FIELD[name]}"
        facts = _parse_conflict_facts(row, violations) if name == "conflict" else None
        value = instrument.conflict_scale(facts) if facts is not None else _parse_addon_value(name, row, field, violations)
        # A country said to be a party must show where the articles say so, even when nothing reaches a cutoff.
        claimed = value is not None or bool(facts and facts["party"])
        evidence = _clean_evidence(name, row.get("evidence"), violations, counts, known)
        quote = row.get("quote")
        quote = quote.strip() if isinstance(quote, str) else ""

        problem = None
        if claimed:
            if not evidence:
                problem = "no evidence"
            elif texts is not None and not quote_found(quote, [texts.get(aid, "") for aid in evidence]):
                problem = "quote not found"
            elif all(aid in headline_only for aid in evidence):
                problem = "title-only evidence"
        if problem:
            violations.append({"field": field, "problem": problem,
                               "raw": quote if problem == "quote not found" else value})
            counts["addons_nulled"] += 1
            value = None
            facts = None if facts is None else {**facts, "party": None}

        reading = empty_addon(name)
        reading.update({"evidence": evidence, "quote": quote,
                        "note": (row.get("note") or "").strip() if isinstance(row.get("note"), str) else ""})
        if name == "conflict":
            reading["scale"] = value
            reading["facts"] = facts
            reading["theatre"] = _parse_theatre(value, row.get("theatre"), violations)
        else:
            reading["status"] = value
        cleaned[name] = reading


def _parse_conflict_facts(row: dict[str, Any], violations: list[dict[str, Any]]) -> dict[str, Any]:
    """Return the conflict facts the scorer reported, each read as nothing when it is malformed (recording why)."""
    party = row.get("party")
    if party is not None and not isinstance(party, bool):
        violations.append({"field": "conflict.party", "problem": "not true, false or null", "raw": party})
        party = None
    facts: dict[str, Any] = {"party": party}
    for key in ("deaths", "attacks", "outage_days"):
        raw = row.get(key)
        if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
            violations.append({"field": f"conflict.{key}", "problem": "not a count", "raw": raw})
            raw = 0
        facts[key] = raw if party else 0
    reach = row.get("outage_reach")
    if reach is not None and reach not in instrument.CONFLICT_OUTAGE_REACHES:
        violations.append({"field": "conflict.outage_reach", "problem": "unknown reach", "raw": reach})
        reach = None
    facts["outage_reach"] = reach if party and facts["outage_days"] else None
    facts["war"] = bool(party) and row.get("war") is True
    return facts


def _parse_addon_value(name: str, row: dict[str, Any], field: str,
                       violations: list[dict[str, Any]]) -> Any:
    """Return the investability status if it is one the instrument defines, else None (recording why)."""
    raw = row.get(instrument.ADDON_VALUE_FIELD[name])
    if raw is None:
        return None
    if raw not in instrument.INVESTABILITY_STATUSES:
        violations.append({"field": field, "problem": "unknown status", "raw": raw})
        return None
    return raw


def _parse_theatre(scale: int | None, raw: Any, violations: list[dict[str, Any]]) -> str | None:
    """Return the conflict's theatre: None without a conflict, and `abroad` when a conflict names none."""
    if not scale:
        return None
    if raw in instrument.CONFLICT_THEATRES:
        return raw
    # A conflict with a size is counted; read as abroad it adds the smaller number.
    violations.append({"field": "conflict.theatre", "problem": "missing, read as abroad", "raw": raw})
    return instrument.CONFLICT_THEATRES[0]


def _check_events(answer: dict[str, Any], cleaned: dict[str, Any], violations: list[dict[str, Any]],
                  counts: dict[str, int], known: set[str], texts: dict[str, str] | None,
                  run_date: dt.date) -> None:
    """Set `cleaned["scheduled_events"]` to the events that pass every rule."""
    # Every dropped event is named, because a dropped event is three points of score_3m.
    horizon = dt.timedelta(days=instrument.SCORING["event_horizon_days"])
    raw_events = answer.get("scheduled_events")
    if not isinstance(raw_events, list):
        violations.append({"field": "scheduled_events", "problem": "not a list",
                           "raw": raw_events})
        raw_events = []
    events: list[dict[str, Any]] = []
    seen_events = set()
    for i, ev in enumerate(raw_events):
        field = f"scheduled_events[{i}]"
        if not isinstance(ev, dict):
            violations.append({"field": field, "problem": "not an object", "raw": ev})
            counts["events_dropped"] += 1
            continue
        problem = None
        when = _parse_date(ev.get("date"))
        aid = ev.get("article_id")
        qid = ev.get("question")
        direction = ev.get("direction")
        if when is None:
            problem = "unparseable date"
        elif when <= run_date:
            problem = "past"
        elif when > run_date + horizon:
            problem = "beyond horizon"
        elif known and aid not in known:
            problem = "unknown article"
        elif qid not in instrument.QUESTION_IDS:
            problem = "unknown question"
        elif direction not in instrument.EVENT_DIRECTIONS:
            problem = "unknown direction"
        elif (aid, qid, when) in seen_events:
            problem = "duplicate"
        elif texts is not None and not date_in_text(when, texts.get(aid, "")):
            problem = "date not in article"
        elif is_routine_deadline(str(ev.get("event") or "")):
            problem = "routine deadline"
        if problem:
            violations.append({"field": field, "problem": problem, "raw": ev})
            counts["events_dropped"] += 1
            if problem == "date not in article":
                counts["events_dropped_date_not_in_article"] += 1
            elif problem == "routine deadline":
                counts["events_dropped_routine_deadline"] += 1
            continue
        seen_events.add((aid, qid, when))
        events.append({
            "article_id": aid,
            "date": when.isoformat(),
            "event": (ev.get("event") or "").strip(),
            "question": qid,
            "direction": direction,
        })
    cleaned["scheduled_events"] = events


def _check_flags(answer: dict[str, Any], cleaned: dict[str, Any], violations: list[dict[str, Any]]) -> None:
    """Set `cleaned["condition_flags"]`: every known flag as a bool, unknown ones reported."""
    flags = answer.get("condition_flags")
    if not isinstance(flags, dict):
        violations.append({"field": "condition_flags", "problem": "missing",
                           "raw": flags})
        cleaned["condition_flags"] = {}
    else:
        clean_flags = {}
        for name in instrument.CONDITION_FLAGS:
            value = flags.get(name)
            if not isinstance(value, bool):
                violations.append({
                    "field": f"condition_flags.{name}",
                    "problem": "not a boolean", "raw": value,
                })
                value = bool(value)
            clean_flags[name] = value
        for name in flags:
            if name not in instrument.CONDITION_FLAGS:
                violations.append({"field": f"condition_flags.{name}",
                                   "problem": "unknown flag", "raw": flags[name]})
        cleaned["condition_flags"] = clean_flags

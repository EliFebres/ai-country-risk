"""
The economics block: what the scorer reads about the country's numbers.

Organised **by ledger**, so the model reads friction's indicators together, then
order's, then information's, then edge's. That is not presentation. The score is
four ledger judgements plus a composite, and an indicator list in registry order
asks the model to do the sorting itself on every call.

Every value carries its trajectory, not just its level. 7.2% inflation on the
way down from 20% is a different country from 7.2% on the way up from 2%, and a
level alone cannot tell them apart. The last five annual observations travel
with the number, with the direction stated in words and computed in code.

Every value also carries when it became knowable, from `util.vintage` and never
from the clock, along with the scheme that produced that date and how stale it
is against the series' own cadence.

**An indicator with no observation is omitted, and named in the census.** It is
never a zero and never a padded null: a zero reads as reassurance, and a null
reads as a measurement. Absence is absence, and the place to say so is the
census, loudly, not the payload, quietly.
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Dict, List, Optional, Sequence, Tuple

from backend.util import indicators, vintage
from backend.util.shapes import Economics, ScorerPayload

__all__ = [
    "build_economics_block",
    "seen_key",
    "build_scoring_payload",
    "count_tokens",
    "LEDGER_QUESTIONS",
]


# What each ledger is asking, put in front of the model with the numbers rather
# than left to the scoring prompt. The indicators only mean something against
# the question they are answering.
LEDGER_QUESTIONS: Dict[str, str] = {
    "friction": "What is taken, and how well does it convert?",
    "order": "How much doubt is there about the load-bearing rules?",
    "information": "Can the country's own instruments be trusted?",
    "edge": "Is the system learning?",
}


# --- Trajectory ------------------------------------------------------------
# Trajectory, computed here so the model does not have to do it in its head.
#
# The scorer used to see levels: inflation is 7.2%. A level says almost nothing
# about risk on its own — 7.2% on the way down from 20% is a different country
# from 7.2% on the way up from 2%. So the payload carries the last five annual
# observations, and beside them the direction **in words**, worked out in code.
#
# Trend detection is not the model's job. Asked to infer a direction from five
# numbers it will usually get it right, sometimes not, and never reproducibly;
# and every token spent doing arithmetic is a token not spent on judgement.
#
# Two rules that matter more than the arithmetic:
#
# **Nothing is interpolated.** A year with no observation reads `"unknown"`. A
# filled gap is a number the model will treat as measured, and it never was.
#
# **A direction needs enough to be a direction.** Two points is a line, not a
# trend. Fewer than three observations reports `"unknown"` rather than a
# confident-sounding word derived from almost nothing.


# How much a series has to move, relative to its own level, before the movement
# is called rather than described as flat. A tenth of the level over the window
# is a real move on a percentage series and on an index alike; below that, the
# honest word is "flat" rather than a direction invented from noise.
FLAT_BAND = 0.10

# The window the payload carries.
YEARS = 5

# Below this many observations there is no trend to state.
MIN_POINTS = 3


def direction_of(values: Sequence[Optional[float]]) -> str:
    """Return `rising`, `falling`, `flat`, or `unknown` for a series.

    Args:
        values: Observations oldest-first; None for a year with no value.
    """
    seen = [v for v in values if v is not None]
    if len(seen) < MIN_POINTS:
        return "unknown"

    first, last = seen[0], seen[-1]
    move = last - first
    scale = max(abs(first), abs(last), 1e-9)
    if abs(move) / scale < FLAT_BAND:
        return "flat"
    return "rising" if move > 0 else "falling"


def _accelerating(values: Sequence[Optional[float]]) -> Optional[bool]:
    """Whether the movement in the later half outpaced the earlier half.

    Returns None when there is not enough to say — which is most short series,
    and is a better answer than a coin flip.
    """
    seen = [v for v in values if v is not None]
    if len(seen) < 4:
        return None
    mid = len(seen) // 2
    early = seen[mid] - seen[0]
    late = seen[-1] - seen[mid]
    if early == 0:
        return abs(late) > 0
    # Same direction, and faster.
    if (early > 0) != (late > 0):
        return False
    return abs(late) > abs(early)


def annual_history(
    series: Dict[Any, Optional[float]],
    *,
    years: int = YEARS,
    latest_year: Optional[int] = None,
) -> List[Tuple[int, Optional[float]]]:
    """Return the last `years` calendar years as ``(year, value_or_None)``.

    Years the series does not cover are present and carry None, rather than
    being absent. The gap is the point: a five-year window with two holes in it
    is a different statement about the evidence than a three-year window, and
    silently shortening the window hides that.
    """
    numeric = {}
    for k, v in (series or {}).items():
        try:
            numeric[int(k)] = None if v is None else float(v)
        except (TypeError, ValueError):
            continue

    if latest_year is None:
        latest_year = max(numeric) if numeric else None
    if latest_year is None:
        return []

    return [(y, numeric.get(y)) for y in range(latest_year - years + 1, latest_year + 1)]


def describe(
    series: Dict[Any, Optional[float]],
    *,
    years: int = YEARS,
    latest_year: Optional[int] = None,
) -> Dict[str, Any]:
    """Return the trajectory block for one indicator.

    Returns:
        ``{"history": [{"year", "value"}...], "direction", "accelerating",
        "observed", "missing"}``. `value` is the string ``"unknown"`` where a
        year has no observation, so the model reads the gap in the same words it
        reads everything else.
    """
    pairs = annual_history(series, years=years, latest_year=latest_year)
    values = [v for _, v in pairs]
    observed = sum(1 for v in values if v is not None)

    return {
        "history": [
            {"year": y, "value": ("unknown" if v is None else v)} for y, v in pairs
        ],
        "direction": direction_of(values),
        "accelerating": _accelerating(values),
        "observed": observed,
        "missing": len(pairs) - observed,
    }


def seen_key(code: str, period: Any, value: Any) -> tuple:
    """The key a value's first-seen date is looked up by.

    The value is in it: a revision is a different number, first seen on the
    day it arrived, not on the day its predecessor did.
    """
    try:
        period = int(period)
    except (TypeError, ValueError):
        pass
    try:
        value = float(value)
    except (TypeError, ValueError):
        pass
    return (code, period, value)


def _resolve_one(
    code: str,
    spec: Dict[str, Any],
    panel: Dict[str, Dict[str, Any]],
    curated: Dict[str, Dict[str, Any]],
    today: dt.date,
    first_seen: Optional[Dict[tuple, dt.date]] = None,
) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Resolve one registry code. Returns ``(entry, drop_reason)``."""
    panel_col = spec.get("panel_col")

    if panel_col:
        got = panel.get(panel_col)
        if not got:
            return None, "unmapped" if panel_col not in panel else "no row"
        series = got.get("series") or {}
        latest_year = got.get("latest_year")
        value = got.get("latest")
        published = None
    else:
        got = curated.get(code)
        if not got:
            return None, "no row"
        series = got.get("series") or {}
        latest_year = got.get("period")
        value = got.get("value")
        published = got.get("as_of")

    if value is None:
        return None, "no row"

    # A series may say how old its latest period can be before it no longer
    # describes the country (added 2026-11-28 for RU's interest payments,
    # whose latest World Bank year is 2020). Too old is dropped by the same
    # route as a missing value: named in `dropped`, out of the ledger mean.
    max_age = spec.get("max_age_years")
    if max_age and isinstance(latest_year, int) and today.year - latest_year > max_age:
        return None, f"stale (latest period {latest_year}, older than {max_age} years)"

    try:
        # A value we already hold keeps the day we first saw it; one we have
        # never seen is being seen today.
        seen = (first_seen or {}).get(seen_key(code, latest_year, value), today)
        as_of, scheme = vintage.as_of_for(
            spec["source"], latest_year, freq=spec.get("freq", "A"),
            published=published, seen=seen,
        )
    except (KeyError, ValueError) as e:
        return None, f"undatable ({e.__class__.__name__})"

    # A source-stated date is believed as given, so it is the one `as_of` the
    # first-seen ceiling cannot cap. A value its own source dates after the
    # run was not knowable on the run date (a week rebuilt before RSF
    # published that year's index), and is dropped the way a missing one is.
    if as_of > today:
        return None, f"not yet published (as_of {as_of.isoformat()} is after {today.isoformat()})"

    cadence = vintage.CADENCE_DAYS.get(spec.get("freq", "A"), 365)
    stale = vintage.staleness_days(as_of, today)

    entry = {
        "code": code,
        "label": spec["label"],
        "unit": spec["unit"],
        "source": spec["source"],
        "value": value,
        "period": latest_year,
        "as_of": as_of.isoformat(),
        "as_of_scheme": scheme,
        "staleness_days": stale,
        # Stated rather than left to be worked out: "older than this series'
        # own rhythm" is the judgement the freshness instruction needs.
        "stale_for_its_cadence": stale > cadence,
        **describe(series, latest_year=latest_year if isinstance(latest_year, int) else None),
    }
    return entry, None


def build_economics_block(
    panel: Dict[str, Dict[str, Any]],
    curated: Optional[Dict[str, Dict[str, Any]]] = None,
    *,
    today: Optional[dt.date] = None,
    first_seen: Optional[Dict[tuple, dt.date]] = None,
) -> Economics:
    """Assemble the by-ledger economics block, and say what did not resolve.

    Args:
        panel: ``{panel_col: {"latest", "latest_year", "series"}}`` from the
            World Bank parquet panel.
        curated: ``{registry_code: {"value", "period", "as_of", "series"}}``
            from `backend/data/curated.csv`.
        today: For staleness, and the day a never-seen value is first seen;
            defaults to today. The run passes its own date.
        first_seen: ``{seen_key(code, period, value): date}`` for values
            already in `indicator_series`, so a value keeps the day it was
            first held rather than being re-seen every week.

    Returns:
        ``{"ledgers": {...}, "resolution": {...}}``. `resolution` is what the
        census reads: expected against resolved, per ledger and per source, with
        every dropped code named and the reason given.
    """
    curated = curated or {}
    today = today or dt.date.today()

    ledgers: Dict[str, Dict[str, Any]] = {
        name: {"question": LEDGER_QUESTIONS[name], "indicators": []}
        for name in indicators.LEDGERS
    }
    dropped: List[Dict[str, str]] = []
    by_source: Dict[str, Dict[str, int]] = {}
    schemes: Dict[str, int] = {}

    for code, spec in indicators.INDICATOR_REGISTRY.items():
        ledger = spec["ledger"]
        source = spec["source"]
        slot = by_source.setdefault(source, {"expected": 0, "resolved": 0})
        slot["expected"] += 1

        entry, reason = _resolve_one(code, spec, panel, curated, today, first_seen)
        if entry is None:
            dropped.append({
                "code": code, "ledger": ledger, "source": source,
                "label": spec["label"], "reason": reason,
            })
            continue

        ledgers[ledger]["indicators"].append(entry)
        slot["resolved"] += 1
        schemes[entry["as_of_scheme"]] = schemes.get(entry["as_of_scheme"], 0) + 1

    expected_by_ledger = {name: 0 for name in indicators.LEDGERS}
    for spec in indicators.INDICATOR_REGISTRY.values():
        expected_by_ledger[spec["ledger"]] += 1

    resolved_by_ledger = {
        name: len(block["indicators"]) for name, block in ledgers.items()
    }

    # A ledger that resolved nothing is stated in the payload as well as in the
    # census. The model is told the evidence is absent rather than being left to
    # infer it from an empty list.
    for name, block in ledgers.items():
        if not block["indicators"]:
            block["note"] = (
                "No indicator resolved for this ledger. Nothing is known about it "
                "from the numbers this run; judge it from the articles alone, and "
                "do not read the absence as a good result."
            )

    return {
        "ledgers": ledgers,
        "resolution": {
            "expected_by_ledger": expected_by_ledger,
            "resolved_by_ledger": resolved_by_ledger,
            "empty_ledgers": [n for n, c in resolved_by_ledger.items() if c == 0],
            "by_source": by_source,
            "dropped": dropped,
            "as_of_schemes": schemes,
        },
    }


# --- What the scorer actually receives --------------------------------------


def build_scoring_payload(
    iso2: str,
    country_name: str,
    *,
    structural: Optional[Dict[str, Any]],
    economics: Dict[str, Any],
    pool_report: Dict[str, Any],
    gate: Dict[str, Any],
    coverage: Dict[str, Any],
    full_text_k: int,
    body_cap_chars: int,
    as_of: Any = None,
    mode: str = "named",
    window_days: int = 30,
    masked_publishers: bool = False,
) -> ScorerPayload:
    """Assemble the payload, in the order the model reads it.

    `masked_publishers` puts the publisher back into a masked payload: only a
    rebuild of a week sent before 2026-11-28 needs it.

    `as_of` is the run date and `window_days` how far back retrieval reached;
    both are written at the top (step 5e, Fix 5), because the articles carry
    dates up to a month apart and the model has to know what "today" is.

    `mode` is ``"named"`` or ``"masked"`` (step 5e, Fix 8). Masked is what
    production sends: no `country` block, no `name` in the structural facts,
    each article's title and digest replaced by its `masked_title` and
    `masked_digest`, each full text by its `masked_text`, and no publisher
    (removed 2026-11-28: the identifiability probe named Hong Kong from "South
    China Morning Post"; the publisher stays in the database and the frontend).
    Named is the twin kept for measurement and keeps its publishers. Both are built from the same
    selected list, so the ids match.

    The order is deliberate and is the argument of the whole session:

    1. **The structural facts**, first, so everything after is read against them.
       A 7% policy rate means something different in a country that sets its own
       rate than in one that imports Frankfurt's.
    2. **The per-theme article counts**, with the note that a zero means no
       relevant coverage was found — not that nothing happened.
    3. **The digests** of every admitted article.
    4. **The top-k full texts**, each labelled with how much of it was read.
    5. **The computed coverage components**, so the model can see how much it
       was given without being asked to assess that itself.

    The economics block is **not** in the payload since step 5c. The data half
    is scored in code from the same numbers (`data_score`), and when the model
    could see them it cited them as evidence for the questions they answer,
    which counted them twice. The block stays in the manifest and the census.
    `economics` is still taken so the call site does not change.

    Every article carries an id (``a1``, ``a2``, ...) so the returned
    per-article scores can be matched back, and the validator can notice one
    that was never answered.
    """
    if mode not in ("named", "masked"):
        raise ValueError(f"payload mode must be 'named' or 'masked', not {mode!r}")
    masked = mode == "masked"
    selected = gate["selected"]

    articles = []
    for i, a in enumerate(selected, start=1):
        a["id"] = f"a{i}"
        if masked:
            digest = a.get("masked_digest")
            title = (digest or {}).get("masked_title") or a.get("masked_title")
            if a.get("digest") and not digest:
                raise ValueError(f"{iso2} {a['id']}: no masked digest for a masked payload")
            if title is None:
                title = a.get("title") if not a.get("text", "").strip() else None
            if title is None:
                raise ValueError(f"{iso2} {a['id']}: no masked title for a masked payload")
        else:
            digest = a.get("digest")
            title = a.get("title")
        entry = {
            "id": a["id"],
            **({} if masked and not masked_publishers else {"publisher": a.get("source")}),
            "published": (a.get("page_published_at") or a.get("published") or "")[:10],
            "title": title,
            "themes": a.get("themes", []),
            "ledgers": (a.get("relevance") or {}).get("ledgers", []),
            "body_status": a.get("body_status", "title-only"),
        }
        if digest and a.get("digest"):
            entry["digest"] = {
                "what_happened": digest.get("what_happened"),
                "institutions": digest.get("institutions", []),
                "direction": digest.get("direction"),
                "numbers": digest.get("numbers", []),
            }
        articles.append(entry)
    title_by_id = {e["id"]: e["title"] for e in articles}

    # The bodies read in full are the ones marked so, not the first k by rank:
    # a body the digest called partial or not_article is never sent as a full
    # text, and the next article the digest vouched for takes its place.
    full_texts = []
    for a in [a for a in selected if a.get("body_status") in ("full", "clipped")][:full_text_k]:
        body = (a.get("text") or "")[:body_cap_chars]
        if not body.strip():
            continue
        if masked:
            text = a.get("masked_text")
            if not text:
                raise ValueError(f"{iso2} {a['id']}: no masked full text for a masked payload")
        else:
            text = body
        full_texts.append({
            "id": a["id"],
            "title": title_by_id[a["id"]],
            **({} if masked and not masked_publishers else {"publisher": a.get("source")}),
            "body_status": a.get("body_status"),
            "chars_read": len(body),
            "chars_original": a.get("body_chars_original"),
            "text": text,
        })

    theme_counts = {
        theme: gate["per_theme"].get(theme, 0)
        for theme in pool_report.get("per_theme", {})
    }

    facts: Any = structural or {
        "note": "No structural facts are on file for this country. Do not "
                "assume a default monetary regime or income level."
    }
    if masked and isinstance(facts, dict):
        facts = {k: v for k, v in facts.items() if k != "name"}

    as_of_text = as_of.isoformat() if hasattr(as_of, "isoformat") else str(as_of or "")
    head: Dict[str, Any] = {}
    if not masked:
        head["country"] = {"iso2": iso2, "name": country_name}
    head["as_of"] = as_of_text
    head["window"] = f"articles published in the {window_days} days before as_of"

    return {
        **head,
        "structural_facts": facts,
        "article_coverage": {
            "note": "Counts are of articles that passed the relevance gate. A "
                    "zero means no relevant coverage was found for that theme "
                    "this week — it does not mean nothing happened, and it is "
                    "not a good sign.",
            "selected_per_theme": _key_sorted(theme_counts),
            "selected_per_ledger": _key_sorted(gate["per_ledger"]),
            "candidates_fetched": pool_report.get("fetched", 0),
            "passed_the_gate": gate["counts"]["eligible"],
            "selected": gate["counts"]["selected"],
            "budget": gate["counts"]["budget"],
        },
        "articles": articles,
        "full_texts": full_texts,
        "evidence_coverage_components": {
            "note": "Computed from what you were sent. Do not return a coverage "
                    "figure of your own.",
            **_key_sorted(coverage),
        },
    }


def _key_sorted(value: Any) -> Any:
    """A dict with its keys in sorted order, all the way down.

    These blocks come back from the manifest through Postgres `jsonb`, which
    keeps its own key order, so a payload rebuilt from the record differed
    from the one sent by key order alone (step 6 audit, 2026-11-28). In a
    fixed order the rebuild is byte-identical.
    """
    if isinstance(value, dict):
        return {k: _key_sorted(value[k]) for k in sorted(value)}
    return value


# --- How big the thing is ---------------------------------------------------

def count_tokens(text: str, model: str = "gpt-4o-2024-08-06") -> Dict[str, Any]:
    """Return a token count and how it was arrived at.

    Falls back to a characters-over-four estimate if `tiktoken` is not
    installed, and says which it used — an estimate reported as a measurement is
    how a self-hosting decision gets made on the wrong number.
    """
    try:
        import tiktoken

        try:
            enc = tiktoken.encoding_for_model(model)
        except KeyError:
            enc = tiktoken.get_encoding("o200k_base")
        return {"tokens": len(enc.encode(text)), "method": f"tiktoken/{enc.name}"}
    except Exception:
        return {"tokens": round(len(text) / 4), "method": "estimate (chars/4)"}



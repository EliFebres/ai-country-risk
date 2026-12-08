"""The arithmetic: from validated checklist levels and fixed-scale data scores to a score,
and the vote rule that turns several scorer calls into one answer. Nothing here calls
a model or a database, so the weekly run and the measurement harness share one path.

    item(q)       = news_scale × level(q) if answered, else the ledger's data score
    news_ledger   = mean(item over every question in the ledger)
    ledger_score  = w_data × data + w_news × news      (one half alone if the
                                                        other is missing)
    composite     = round(Σ composite_weights × ledger_score)
    score_12m     = clamp(composite + conflict_points[theatre][scale], 0, 100)
    score_3m      = score_12m + clamp(Σ ±event_step, ±event_cap)
    article_weight = Σ levels of the questions that cite the article

Conflict is read beside the questions, as a size and a theatre, and adds its points after
the composite; investability is read the same way and moves nothing. Both are voted
and carried forward like a level.

The constants are `instrument.SCORING`, which is inside `PROMPT_VERSION`.
"""

from __future__ import annotations

import datetime as dt
import json
import math
from collections import Counter
from collections.abc import Callable, Sequence
from typing import Any

from backend.llm import instrument
from backend.llm.validate import empty_addon
from backend.util.shapes import (
    ArticleWeight, CarryLogEntry, CarryRecord, ModelAnswer, QuestionAnswer, ScheduledEvent,
    ScorerCall, ScoringResult,
)

__all__ = [
    "combine", "news_scores", "ledger_scores", "composite_12m",
    "event_adjustment", "article_weights", "carry_forward", "merge_answers",
    "round_half_up", "run_scoring", "carry_forward_addons", "conflict_adjustment", "investability_badge",
]

S = instrument.SCORING
LEDGERS = instrument.LEDGER_FIELDS


def round_half_up(x: float) -> int:
    """Return `x` rounded to an integer, halves up (46.5 is 47).

    Built-in `round` is banker's rounding; integer scores use this, decimals use `round`.

    Args:
        x: The value.

    Returns:
        The nearest integer, .5 rounding up.
    """
    return int(math.floor(x + 0.5))


def _clamp(x: float, low: float, high: float) -> float:
    """Return `x` limited to `[low, high]`."""
    return max(low, min(high, x))


# --- The news half -----------------------------------------------------------

def news_scores(
    questions: dict[str, QuestionAnswer] | dict[str, dict[str, Any]],
    data_scores: dict[str, float | None] | None = None,
) -> dict[str, dict[str, Any]]:
    """Return, per ledger, the mean over every question of its item value.

    A null question is worth the ledger's data score, so silence means "what the
    data says"; with no data score either it is left out.

    Args:
        questions: Question id to its answer (only `level` is read).
        data_scores: Ledger to its data score, or None where none resolved.

    Returns:
        Per ledger: `score` (None when nothing at all counted), `levels`, `items`,
        `n_answered`, `n_from_data` and `n_questions`.
    """
    data_scores = data_scores or {}
    out: dict[str, dict[str, Any]] = {}
    for ledger in LEDGERS:
        qids = instrument.QUESTIONS_BY_LEDGER[ledger]
        levels = {qid: (questions.get(qid) or {}).get("level") for qid in qids}
        fill = data_scores.get(ledger)
        items = {}
        for qid, level in levels.items():
            if level is not None:
                items[qid] = S["news_scale"] * level
            elif fill is not None:
                items[qid] = fill
        out[ledger] = {
            "score": round(sum(items.values()) / len(items), 2) if items else None,
            "levels": levels,
            "items": items,
            "n_answered": sum(v is not None for v in levels.values()),
            "n_from_data": sum(1 for q in items if levels[q] is None),
            "n_questions": len(qids),
        }
    return out


# --- Combining the halves ----------------------------------------------------

def ledger_scores(
    data_scores: dict[str, float | None],
    news: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Return each ledger's `w_data × data + w_news × news`, or one half alone when the other is missing.

    Args:
        data_scores: Ledger to its data score, or None.
        news: `news_scores(...)`.

    Returns:
        Per ledger: `score` (2 decimals, or None), `data`, `news` and `mode`
        (`both`, `data_only`, `news_only` or `none`).
    """
    out: dict[str, dict[str, Any]] = {}
    w = S["ledger_weights"]
    for ledger in LEDGERS:
        d = data_scores.get(ledger)
        n = (news.get(ledger) or {}).get("score")
        if d is not None and n is not None:
            score, mode = w["data"] * d + w["news"] * n, "both"
        elif d is not None:
            score, mode = d, "data_only"
        elif n is not None:
            score, mode = n, "news_only"
        else:
            score, mode = None, "none"
        out[ledger] = {
            "score": round(score, 2) if score is not None else None,
            "data": d,
            "news": n,
            "mode": mode,
        }
    return out


def composite_12m(ledgers: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Return `round(Σ w × ledger)` over the ledgers with a positive weight.

    A ledger with no score drops out and the remaining weights are renormalised.

    Args:
        ledgers: `ledger_scores(...)`.

    Returns:
        `score_12m` (rounded half up), `raw`, `weights_used`, `renormalised` and
        `missing_ledgers`.

    Raises:
        ValueError: If no weighted ledger has a score: the country fails rather
            than receiving a number nothing supports.
    """
    weights = {k: v for k, v in S["composite_weights"].items() if v > 0}
    present = {k: ledgers[k]["score"] for k in weights if ledgers.get(k, {}).get("score") is not None}
    if not present:
        raise ValueError("no ledger has a score; the composite has nothing to read")
    total = sum(weights[k] for k in present)
    used = {k: round(weights[k] / total, 4) for k in present}
    raw = sum(used[k] * present[k] for k in present)
    return {
        "score_12m": round_half_up(raw),
        "raw": round(raw, 3),
        "weights_used": used,
        "renormalised": set(present) != set(weights),
        "missing_ledgers": sorted(set(weights) - set(present)),
    }


def event_adjustment(events: Sequence[ScheduledEvent] | Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Return the 3-month adjustment, `clamp(Σ ±event_step, −event_cap, +event_cap)`.

    Args:
        events: The validated scheduled events; an "unclear" direction counts 0.

    Returns:
        `delta` (clamped), `sum` (unclamped) and `per_event` (each event with its `step`).
    """
    per_event = []
    total = 0
    for ev in events:
        step = {"up": S["event_step"], "down": -S["event_step"]}.get(ev.get("direction"), 0)
        total += step
        per_event.append({**ev, "step": step})
    return {
        "delta": int(_clamp(total, -S["event_cap"], S["event_cap"])),
        "sum": total,
        "per_event": per_event,
    }


def article_weights(
    questions: dict[str, dict[str, Any]],
    article_ids: Sequence[str],
) -> list[ArticleWeight]:
    """Return every article sent, with the sum of the levels of the questions citing it.

    A carried level cites last week's ids with a date prefix, which never matches,
    so carried levels weigh nothing here.

    Args:
        questions: Question id to its (possibly carried) answer.
        article_ids: The ids sent, in order.

    Returns:
        One `{"id", "weight", "questions"}` per id, in order; an uncited article weighs 0.
    """
    weight: dict[str, int] = {aid: 0 for aid in article_ids}
    cited: dict[str, list[str]] = {aid: [] for aid in article_ids}
    for qid in instrument.QUESTION_IDS:
        q = questions.get(qid) or {}
        level = q.get("level")
        if level is None:
            continue
        for aid in q.get("evidence") or []:
            if aid in weight:
                weight[aid] += int(level)
                cited[aid].append(qid)
    return [{"id": aid, "weight": weight[aid], "questions": cited[aid]} for aid in article_ids]


def subscore_text(
    ledger: str,
    scored: dict[str, Any],
    news: dict[str, Any],
    indicators: dict[str, dict[str, Any]],
) -> str:
    """Return one ledger's line for `subscore_evidence`: the numbers behind the score.

    Args:
        ledger: The ledger's name.
        scored: Its `ledger_scores(...)` entry.
        news: Its `news_scores(...)` entry.
        indicators: `data_score`'s per-indicator record (all ledgers).

    Returns:
        The line.
    """
    codes = [c for c, p in indicators.items() if p.get("ledger") == ledger]
    data_part = (
        f"data {scored['data']:.0f} from {len(codes)} indicator(s): "
        + ", ".join(f"{c} {indicators[c]['value']:g} -> {indicators[c]['score']:.0f}" for c in codes)
        if scored.get("data") is not None else "no scored indicator resolved"
    )
    answered = {q: lv for q, lv in news["levels"].items() if lv is not None}
    news_part = (
        f"news {scored['news']:.0f} from {len(answered)} answered of {news['n_questions']} "
        f"({news.get('n_from_data', 0)} at the data level): "
        + ", ".join(f"{q}={lv}" for q, lv in answered.items())
        if scored.get("news") is not None else "every question null and no data"
    )
    score = f"{scored['score']:.0f}" if scored.get("score") is not None else "none"
    return f"{ledger} {score} ({scored['mode']}); {data_part}; {news_part}."


# --- Carry-forward -------------------------------------------------------------

def scorer_tag(row: dict[str, Any]) -> str | None:
    """Return the scorer that wrote a snapshot: its params stamp's tag, else the model id.

    Args:
        row: A stored snapshot row.

    Returns:
        The tag, or None when the row records neither.
    """
    params = row.get("scoring_params")
    if params:
        return str(params).split(";", 1)[0]
    return row.get("scoring_model")


def usable_history(
    history: Sequence[dict[str, Any]],
    *,
    run_date: dt.date,
    questions_version: str = instrument.QUESTIONS_VERSION,
) -> list[tuple[dt.date, dict[str, Any], str | None]]:
    """Return the snapshots a null may be carried from, newest first.

    Of the newest `carry_forward_runs` rows: those before `run_date`, no older
    than `carry_forward_max_days`, answered to the same questions.

    Args:
        history: Stored snapshot rows, newest first, each with `run_date` and `manifest`.
        run_date: This run's date.
        questions_version: The questions the rows must have been answered to.

    Returns:
        ``[(run_date, questions, scorer)]``; `scorer` names the model (and effort)
        that answered, so a level carried across a model switch says where it came from.
    """
    max_age = dt.timedelta(days=S["carry_forward_max_days"])
    usable = []
    for row in list(history)[: S["carry_forward_runs"]]:
        when = row.get("run_date")
        if isinstance(when, str):
            when = dt.date.fromisoformat(when)
        if when is None or when >= run_date or run_date - when > max_age:
            continue
        scoring = ((row.get("manifest") or {}).get("scoring")) or {}
        if scoring.get("questions_version") != questions_version:
            continue
        usable.append((when, scoring.get("questions") or {}, scorer_tag(row)))
    return usable


def carry_forward(
    questions: dict[str, dict[str, Any]],
    history: Sequence[dict[str, Any]],
    *,
    run_date: dt.date,
    questions_version: str = instrument.QUESTIONS_VERSION,
) -> tuple[dict[str, dict[str, Any]], list[CarryLogEntry]]:
    """Fill each null question from the newest level observed in a usable recent run.

    A quiet week is not a good week. Only a level observed that week, never one
    itself carried, is taken, so nothing is carried for longer than the window.

    Args:
        questions: Question id to this week's answer.
        history: `store.read_recent_snapshots(...)` rows, newest first, each
            with `run_date` and `manifest`.
        run_date: This run's date.
        questions_version: The questions the rows must have been answered to.

    Returns:
        ``(questions, log)``. Carried entries have ``carried: True``,
        ``carried_from``, ``carried_model`` and their evidence prefixed with the source date.
    """
    out = {qid: dict(q) for qid, q in questions.items()}
    log: list[CarryLogEntry] = []
    usable = usable_history(history, run_date=run_date, questions_version=questions_version)

    for qid in instrument.QUESTION_IDS:
        q = out.setdefault(qid, {"level": None, "evidence": [], "note": ""})
        q.setdefault("carried", False)
        q.setdefault("carried_from", None)
        if q.get("level") is not None:
            continue
        for when, past, scorer in usable:  # newest first
            prev = past.get(qid) or {}
            if prev.get("level") is None or prev.get("carried"):
                continue
            q["level"] = prev["level"]
            q["evidence"] = [f"{when.isoformat()}:{aid}" for aid in prev.get("evidence") or []]
            q["note"] = prev.get("note") or ""
            q["carried"] = True
            q["carried_from"] = when.isoformat()
            q["carried_model"] = scorer
            log.append({"question": qid, "level": prev["level"], "from": when.isoformat(),
                        "model": scorer})
            break
    return out, log


def addon_value(name: str, reading: dict[str, Any] | None) -> Any:
    """Return a reading's value (conflict's scale, investability's status), or None when it says nothing.

    Args:
        name: `conflict` or `investability`.
        reading: The reading, or None.

    Returns:
        The value under `instrument.ADDON_VALUE_FIELD[name]`.
    """
    return (reading or {}).get(instrument.ADDON_VALUE_FIELD[name])


def carry_forward_addons(
    addons: dict[str, dict[str, Any]],
    history: Sequence[dict[str, Any]],
    *,
    run_date: dt.date,
    addon_version: str = instrument.ADDON_VERSION,
) -> tuple[dict[str, dict[str, Any]], list[CarryLogEntry]]:
    """Fill a null conflict or investability reading from the newest one observed in a usable recent run.

    The same window as the questions, and the same rule: only a reading observed that
    week is taken, never one itself carried. A conflict or a ban does not end because one
    week's articles were about something else.

    Args:
        addons: `{"conflict": reading, "investability": reading}` for this week.
        history: `store.read_recent_snapshots(...)` rows, newest first.
        run_date: This run's date.
        addon_version: The wording and fields the rows must have been read under.

    Returns:
        ``(addons, log)``. A carried reading has ``carried: True``, ``carried_from``,
        ``carried_model`` and its evidence prefixed with the source date.
    """
    out = {name: dict(addons.get(name) or empty_addon(name)) for name in instrument.ADDONS}
    log: list[CarryLogEntry] = []
    max_age = dt.timedelta(days=S["carry_forward_max_days"])
    usable = []
    for row in list(history)[: S["carry_forward_runs"]]:
        when = row.get("run_date")
        if isinstance(when, str):
            when = dt.date.fromisoformat(when)
        if when is None or when >= run_date or run_date - when > max_age:
            continue
        scoring = ((row.get("manifest") or {}).get("scoring")) or {}
        if scoring.get("addon_version") != addon_version:
            continue
        usable.append((when, scoring, scorer_tag(row)))

    for name in instrument.ADDONS:
        reading = out[name]
        reading.setdefault("carried", False)
        reading.setdefault("carried_from", None)
        if addon_value(name, reading) is not None:
            continue
        for when, scoring, scorer in usable:  # newest first
            prev = scoring.get(name) or {}
            if addon_value(name, prev) is None or prev.get("carried"):
                continue
            for field in empty_addon(name):
                reading[field] = prev.get(field)
            reading["evidence"] = [f"{when.isoformat()}:{aid}" for aid in prev.get("evidence") or []]
            reading["quote"] = prev.get("quote") or ""
            reading["note"] = prev.get("note") or ""
            reading["carried"] = True
            reading["carried_from"] = when.isoformat()
            reading["carried_model"] = scorer
            log.append({"question": name, "level": addon_value(name, prev), "from": when.isoformat(),
                        "model": scorer})
            break
    return out, log


def conflict_adjustment(conflict: dict[str, Any] | None) -> int:
    """Return the points this week's conflict reading adds to `score_12m`.

    Args:
        conflict: The conflict reading after carry-forward, or None.

    Returns:
        `instrument.conflict_points` of its scale and theatre; 0 without a conflict.
    """
    return instrument.conflict_points((conflict or {}).get("scale"), (conflict or {}).get("theatre"))


def investability_badge(reading: dict[str, Any] | None) -> dict[str, Any] | None:
    """Return the badge stored beside the score when the news says foreign investors are barred.

    Observation only: the badge is a statement about access, not about risk, and alters no score.

    Args:
        reading: The investability reading after carry-forward, or None.

    Returns:
        ``{"label", "status", "source", "note", "quote", "evidence", "carried_from"}``,
        or None for any status but `instrument.INVESTABILITY_BADGE_STATUS`.
    """
    reading = reading or {}
    if reading.get("status") != instrument.INVESTABILITY_BADGE_STATUS:
        return None
    return {
        "label": instrument.INVESTABILITY_BADGE_LABEL,
        "status": reading["status"],
        "source": "news",
        "note": reading.get("note") or "",
        "quote": reading.get("quote") or "",
        "evidence": list(reading.get("evidence") or []),
        "carried_from": reading.get("carried_from"),
    }


# --- The vote on the two readings ----------------------------------------------

def _addon_rank(name: str, reading: dict[str, Any] | None) -> int | None:
    """Return a reading's value as an ordered number, so it can be voted like a level."""
    value = addon_value(name, reading)
    if value is None:
        return None
    return int(value) if name == "conflict" else instrument.INVESTABILITY_STATUSES.index(value)


def _addon_vote(answer: ModelAnswer | dict[str, Any], name: str) -> list[Any] | str | None:
    """Return what one call said, as the merge record keeps it: `[scale, theatre]` or the status."""
    reading = answer.get(name) or {}
    if name == "conflict":
        return None if reading.get("scale") is None else [reading["scale"], reading.get("theatre")]
    return reading.get("status")


def _merge_addons(answers: Sequence[ModelAnswer], *, need: int, final: bool,
                  ) -> tuple[dict[str, dict[str, Any]], dict[str, list[Any]], list[str]]:
    """Merge the conflict and investability readings of several calls by plurality.

    A reading is non-null once `need` calls gave it a value, at the most common one. A
    tie for most common is settled as the median (upper middle on an even count) when
    `final`, and otherwise listed as tied and left null. Conflict's theatre is the most
    common among the calls that read a conflict of any size, then among those at the winning
    size, and `abroad` if both tie.

    Returns:
        ``(readings, votes, tied)``.
    """
    readings: dict[str, dict[str, Any]] = {}
    votes: dict[str, list[Any]] = {}
    tied: list[str] = []
    for name in instrument.ADDONS:
        rows = [a.get(name) or {} for a in answers]
        ranks = [_addon_rank(name, r) for r in rows]
        votes[name] = [_addon_vote(a, name) for a in answers]
        answered = sorted(v for v in ranks if v is not None)
        rank: int | None = None
        if len(answered) >= need:
            tally = Counter(answered).most_common()
            top = tally[0][1]
            leaders = sorted(v for v, n in tally if n == top)
            if len(leaders) == 1:
                rank = leaders[0]
            elif final:
                rank = answered[len(answered) // 2]
            else:
                tied.append(name)
        reading = empty_addon(name)
        if rank is not None:
            winners = [r for r, v in zip(rows, ranks) if v == rank]
            reading["evidence"] = sorted({aid for r in winners for aid in r.get("evidence") or []})
            reading["quote"] = winners[0].get("quote") or ""
            reading["note"] = winners[0].get("note") or ""
            if name == "conflict":
                reading["scale"] = rank
                reading["facts"] = winners[0].get("facts")
                if rank:
                    # Every call that read a conflict votes on where it is, whatever size it gave it.
                    theatres = Counter(r.get("theatre") for r, v in zip(rows, ranks)
                                       if v and r.get("theatre") in instrument.CONFLICT_THEATRES).most_common()
                    best = [t for t, n in theatres if n == theatres[0][1]] if theatres else []
                    if len(best) != 1:
                        # A tie among all of them goes to the calls that gave the winning size.
                        theatres = Counter(r.get("theatre") for r in winners
                                           if r.get("theatre") in instrument.CONFLICT_THEATRES).most_common()
                        best = [t for t, n in theatres if n == theatres[0][1]] if theatres else []
                    reading["theatre"] = best[0] if len(best) == 1 else instrument.CONFLICT_THEATRES[0]
            else:
                reading["status"] = instrument.INVESTABILITY_STATUSES[rank]
        readings[name] = reading
    return readings, votes, tied


# --- Median of three ---------------------------------------------------------

def merge_answers(answers: Sequence[ModelAnswer]) -> ModelAnswer:
    """Return the per-question median of several validated answers (the unanimous case).

    A question is non-null when at least two calls answered it; on an even count the
    lower middle is taken. Events and flags go by majority; the summary is the first call's.

    Args:
        answers: The validated answers; empty ones are ignored.

    Returns:
        The merged answer, with a `merge` record (`extended: False`).

    Raises:
        ValueError: If no answer is left to merge.
    """
    answers = [a for a in answers if a]
    if not answers:
        raise ValueError("no answers to merge")
    k = len(answers)
    questions: dict[str, QuestionAnswer] = {}
    votes: dict[str, list[int | None]] = {}
    for qid in instrument.QUESTION_IDS:
        rows = [(a.get("questions") or {}).get(qid) or {} for a in answers]
        levels = [r.get("level") for r in rows]
        votes[qid] = levels
        answered = sorted(v for v in levels if v is not None)
        if len(answered) >= 2:
            level = answered[(len(answered) - 1) // 2]
            evidence, quote, note = _winning_evidence(rows, level)
        else:
            level, evidence, quote, note = None, [], "", ""
        questions[qid] = {"level": level, "evidence": evidence, "quote": quote, "note": note}

    addons, addon_votes, _ = _merge_addons(answers, need=2, final=True)
    return {
        "questions": questions,
        **addons,
        "scheduled_events": _majority_events(answers),
        "condition_flags": _majority_flags(answers),
        "bullet_summary": answers[0].get("bullet_summary") or "",
        "merge": {"k": k, "votes": votes, "addon_votes": addon_votes, "extended": False, "tied": []},
    }


def _winning_evidence(rows: Sequence[dict[str, Any]], level: int) -> tuple[list[str], str, str]:
    """Return the union of the article ids behind `level`, and the first such call's quote and note."""
    evidence = sorted({aid for r in rows if r.get("level") == level for aid in r.get("evidence") or []})
    first = next((r for r in rows if r.get("level") == level), {})
    return evidence, first.get("quote") or "", first.get("note") or ""


def _majority_events(answers: Sequence[ModelAnswer]) -> list[ScheduledEvent]:
    """Return the events listed by more than half the calls, at the earliest date given.

    Keyed on `(article_id, question, direction)` and counted per distinct call:
    one call listing a key under two dates is one vote.
    """
    k = len(answers)
    seen: dict[tuple, list[ScheduledEvent]] = {}
    callers: dict[tuple, set[int]] = {}
    for i, a in enumerate(answers):
        for ev in a.get("scheduled_events") or []:
            key = (ev.get("article_id"), ev.get("question"), ev.get("direction"))
            seen.setdefault(key, []).append(ev)
            callers.setdefault(key, set()).add(i)
    events = []
    for key, copies in seen.items():
        if len(callers[key]) * 2 > k:
            first = min(copies, key=lambda e: e.get("date") or "")
            events.append(dict(first))
    return events


def _majority_flags(answers: Sequence[ModelAnswer]) -> dict[str, bool]:
    """Return each condition flag as true when more calls raised it than did not."""
    flags = {}
    for name in instrument.CONDITION_FLAGS:
        c = Counter(bool((a.get("condition_flags") or {}).get(name)) for a in answers)
        flags[name] = c[True] > c[False]
    return flags


def is_unanimous(answers: Sequence[ModelAnswer]) -> bool:
    """Return whether every question has the same level (null included) in every call.

    Args:
        answers: The validated answers; empty ones are ignored.

    Returns:
        True when no question's levels differ and the conflict and investability readings agree.
    """
    answers = [a for a in answers if a]
    for qid in instrument.QUESTION_IDS:
        levels = {((a.get("questions") or {}).get(qid) or {}).get("level") for a in answers}
        if len(levels) > 1:
            return False
    for name in instrument.ADDONS:
        if len({json.dumps(_addon_vote(a, name)) for a in answers}) > 1:
            return False
    return True


def vote_merge(answers: Sequence[ModelAnswer], *, final: bool = False) -> ModelAnswer:
    """Merge a split vote by plurality.

    A question is non-null once `VOTE_MIN_ANSWERED` calls answered it, at its most
    common level. Events and flags keep their majority rules.

    Args:
        answers: The validated answers; empty ones are ignored.
        final: Settle a tie for most common as the median of the answered levels
            (upper middle on an even count) instead of listing it in ``merge["tied"]``
            with a null level for the caller to make one more call.

    Returns:
        The merged answer, with a `merge` record (`extended: True`).

    Raises:
        ValueError: If no answer is left to merge.
    """
    answers = [a for a in answers if a]
    if not answers:
        raise ValueError("no answers to merge")
    k = len(answers)
    need = instrument.VOTE_MIN_ANSWERED
    questions: dict[str, QuestionAnswer] = {}
    votes: dict[str, list[int | None]] = {}
    tied: list[str] = []
    for qid in instrument.QUESTION_IDS:
        rows = [(a.get("questions") or {}).get(qid) or {} for a in answers]
        levels = [r.get("level") for r in rows]
        votes[qid] = levels
        answered = sorted(v for v in levels if v is not None)
        level: int | None = None
        if len(answered) >= need:
            tally = Counter(answered).most_common()
            top = tally[0][1]
            leaders = sorted(lv for lv, n in tally if n == top)
            if len(leaders) == 1:
                level = leaders[0]
            elif final:
                level = answered[len(answered) // 2]
            else:
                tied.append(qid)
        if level is not None:
            evidence, quote, note = _winning_evidence(rows, level)
        else:
            evidence, quote, note = [], "", ""
        questions[qid] = {"level": level, "evidence": evidence, "quote": quote, "note": note}

    addons, addon_votes, addon_tied = _merge_addons(answers, need=need, final=final)
    return {
        "questions": questions,
        **addons,
        "scheduled_events": _majority_events(answers),
        "condition_flags": _majority_flags(answers),
        "bullet_summary": answers[0].get("bullet_summary") or "",
        "merge": {"k": k, "votes": votes, "addon_votes": addon_votes, "extended": True,
                  "tied": tied + addon_tied},
    }


# --- The vote rule -------------------------------------------------------------
# One function for production and every measurement, so a measurement cannot merge
# differently from the instrument the weekly run uses.
#
# Three calls; if every question is unanimous, the per-question median of three is
# the answer. Otherwise two more calls, all five merged by plurality (`vote_merge`);
# a tie for most common gets one more call and a recount, to seven at most, and a
# tie that survives is settled as the median, upper middle on an even count.

def run_scoring(
    call_fn: Callable[[int], ScorerCall],
    *,
    on_call: Callable[[int, ScorerCall], None] | None = None,
    min_calls: int = instrument.CALLS_PER_COUNTRY,
    vote_calls: int = instrument.VOTE_CALLS,
    max_calls: int = instrument.VOTE_MAX_CALLS,
) -> dict[str, Any]:
    """Make scorer calls until the vote rule stops, and merge them.

    Args:
        call_fn: Makes the i-th call and returns what `scorer.score_country` returns.
        on_call: Called with `(i, call)` after each successful call.
        min_calls: Calls made before looking at the votes.
        vote_calls: Calls in all once the vote is split.
        max_calls: The most calls a remaining tie can extend to.

    Returns:
        ``{"answer", "calls", "merge"}``: the merged answer (whose own
        ``"merge"`` block carries ``k``, the per-question ``votes``,
        ``extended``, ``unanimous`` and the questions still ``tied`` before the
        final recount), the raw call results in order, and a copy of the merge block.

    Raises:
        RuntimeError: If any call fails: no score is better than one scored on
            fewer readings than the rule says.
    """
    calls: list[ScorerCall] = []

    def make(i: int) -> None:
        """Make call `i` and keep it, or raise if it failed."""
        scored = call_fn(i)
        if not scored or scored.get("failed") or not scored.get("answer"):
            raise RuntimeError(f"scoring failed: {(scored or {}).get('failed')}")
        calls.append(scored)
        if on_call is not None:
            on_call(i, scored)

    for i in range(min_calls):
        make(i)
    answers = [c["answer"] for c in calls]
    if unanimous := is_unanimous(answers):
        merged = merge_answers(answers)
    else:
        while len(calls) < vote_calls:
            make(len(calls))
        answers = [c["answer"] for c in calls]
        merged = vote_merge(answers)
        while merged["merge"]["tied"] and len(calls) < max_calls:
            make(len(calls))
            answers = [c["answer"] for c in calls]
            merged = vote_merge(answers)
        if merged["merge"]["tied"]:
            still = merged["merge"]["tied"]
            merged = vote_merge(answers, final=True)
            merged["merge"]["tied"] = still
    merged["merge"]["unanimous"] = unanimous
    return {"answer": merged, "calls": calls, "merge": dict(merged["merge"])}


# --- The whole thing -----------------------------------------------------------

def combine(
    *,
    answer: ModelAnswer,
    data: dict[str, Any],
    article_ids: Sequence[str],
    run_date: dt.date,
    history: Sequence[dict[str, Any]] | None = None,
    validation: dict[str, Any] | None = None,
) -> ScoringResult:
    """Return every number stored for a week's score, from a validated answer and the data percentiles.

    Args:
        answer: `validate.validate(...)["answer"]`, or a merged answer.
        data: `data_score.ledger_data_scores(...)`.
        article_ids: The ids sent, for `article_weights`.
        run_date: For the carry-forward window.
        history: Recent snapshots for carry-forward, or None to skip it (the
            frozen payloads have no history).
        validation: `{"violations", "counts"}` from the validator, carried
            into the record.

    Returns:
        The `scoring` dict stored whole in `manifest["scoring"]`.

    Raises:
        ValueError: When no weighted ledger has a score.
    """
    questions = {qid: dict(q) for qid, q in (answer.get("questions") or {}).items()}
    for qid in instrument.QUESTION_IDS:
        questions.setdefault(qid, {"level": None, "evidence": [], "note": ""})
        questions[qid].setdefault("carried", False)
        questions[qid].setdefault("carried_from", None)

    questions, carry, carry_log = _carry(questions, history, run_date)
    addons = {name: dict(answer.get(name) or empty_addon(name)) for name in instrument.ADDONS}
    if history is not None:
        addons, addon_log = carry_forward_addons(addons, history, run_date=run_date)
        carry_log = carry_log + addon_log
        carry["carried"] = len(carry_log)
    else:
        for reading in addons.values():
            reading.setdefault("carried", False)
            reading.setdefault("carried_from", None)

    news = news_scores(questions, data.get("data_scores") or {})
    ledgers = ledger_scores(data.get("data_scores") or {}, news)
    composite = composite_12m(ledgers)
    # Conflict is added after the composite, so the ledgers still say what the questions and the data said.
    points = conflict_adjustment(addons["conflict"])
    score_12m = int(_clamp(composite["score_12m"] + points, 0, 100))
    conflict = {**addons["conflict"], "points": points, "score_before": composite["score_12m"],
           "name": instrument.CONFLICT_SCALE_NAMES[addons["conflict"]["scale"]] if addons["conflict"]["scale"] is not None else None}
    events = event_adjustment(answer.get("scheduled_events") or [])
    score_3m = int(_clamp(score_12m + events["delta"], 0, 100))
    weights = article_weights(questions, article_ids)

    return {
        "prompt_version": instrument.PROMPT_VERSION,
        "data_version": instrument.DATA_VERSION,
        "questions_version": instrument.QUESTIONS_VERSION,
        "addon_version": instrument.ADDON_VERSION,
        "constants": S,
        "indicators": data.get("indicators") or {},
        "unscored_indicators": data.get("unscored") or [],
        "data_scores": data.get("data_scores") or {},
        "n_indicators_by_ledger": data.get("n_by_ledger") or {},
        "questions": questions,
        "news_scores": news,
        "ledgers": ledgers,
        "composite": composite,
        "events": {
            "valid": answer.get("scheduled_events") or [],
            "delta": events["delta"],
            "sum": events["sum"],
            "per_event": events["per_event"],
            "score_3m": score_3m,
        },
        "conflict": conflict,
        "investability": addons["investability"],
        "score_12m": score_12m,
        "score_3m": score_3m,
        "ledger_ints": {
            k: (round_half_up(v["score"]) if v["score"] is not None else None)
            for k, v in ledgers.items()
        },
        "article_weights": weights,
        "subscore_text": {
            ledger: subscore_text(ledger, ledgers[ledger], news[ledger], data.get("indicators") or {})
            for ledger in LEDGERS
        },
        "condition_flags": answer.get("condition_flags") or {},
        "bullet_summary": answer.get("bullet_summary") or "",
        "validation": validation or {},
        "carry": carry,
        "carry_log": carry_log,
        "merge": answer.get("merge"),
    }


def _carry(
    questions: dict[str, dict[str, Any]],
    history: Sequence[dict[str, Any]] | None,
    run_date: dt.date,
) -> tuple[dict[str, dict[str, Any]], CarryRecord, list[CarryLogEntry]]:
    """Run carry-forward when there is history, and return the questions, its record and its log."""
    # A week-one row that carried nothing must be able to say it looked, rather than that it was skipped.
    carry_log: list[CarryLogEntry] = []
    carry = {"ran": history is not None, "history_rows": 0, "usable_rows": 0, "carried": 0}
    if history is not None:
        carry["history_rows"] = len(history)
        carry["usable_rows"] = len(usable_history(history, run_date=run_date))
        questions, carry_log = carry_forward(questions, history, run_date=run_date)
        carry["carried"] = len(carry_log)
    return questions, carry, carry_log

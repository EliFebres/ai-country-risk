"""The seven blocks the outlook payload is made of, each read from what the
database knew on the run date, and the date helpers they share. Called by
`outlook/assemble.py` once per country, after the scorer has written the week."""

from __future__ import annotations

import datetime as dt
import statistics
from typing import Any

from backend.data_upsert import store
from backend.llm import instrument
from backend.llm.forecast import grade as forecast_grade
from backend.llm.outlook import instrument as outlook_instrument
from backend.util import indicators as indicators_mod
from backend.util.dates import to_date
from backend.util.shapes import Manifest, ScoringResult
from backend.data_fetching import market_config


S = outlook_instrument.OUTLOOK_SCORING


# --- small helpers ----------------------------------------------------------


def _iso(value: Any) -> str | None:
    """The value as an ISO date string, or None when it is not a date."""
    d = to_date(value)
    return d.isoformat() if d else None


def _short_question(qid: str) -> str:
    """The question's first sentence, ending in a full stop."""
    text = instrument.QUESTION_TEXT.get(qid, "")
    head = text.split(". ", 1)[0]
    return head if head.endswith(".") else head + "."


def _weeks(a: dt.date, b: dt.date) -> float:
    """Weeks from `b` to `a`, to one decimal."""
    return round((a - b).days / 7, 1)


# --- the seven blocks -------------------------------------------------------


def _articles(iso2: str, manifest: Manifest) -> list[dict[str, Any]]:
    """The week's selected articles as the outlook sees them: no publisher."""
    selected = manifest.get("selected") or []
    by_url = store.read_articles([a.get("url") for a in selected if a.get("url")])
    out = []
    for a in selected:
        art = by_url.get(a.get("url")) or {}
        out.append({
            "id": a.get("id"),
            "title": art.get("title") or "",
            # No publisher: an outlet can name the country.
            "published": _iso(art.get("published_at") or art.get("page_published_at")),
            "themes": a.get("themes") or [],
            "body_status": a.get("body_status"),
        })
    return out


def _block_reading(snapshot: dict[str, Any], scoring: ScoringResult,
                   articles: list[dict[str, Any]]) -> dict[str, Any]:
    """Block 1: this week's score, ledgers and checklist answers, and its articles."""
    questions = scoring.get("questions") or {}
    checklist = {}
    for qid in instrument.QUESTION_IDS:
        q = questions.get(qid) or {}
        checklist[qid] = {
            "ledger": instrument.LEDGER_OF_QUESTION[qid],
            "asks": _short_question(qid),
            "level": q.get("level"),
            "evidence": q.get("evidence") or [],
            "quote": q.get("quote") or "",
            "note": q.get("note") or "",
            "carried_from_earlier_week": bool(q.get("carried")),
        }
    conflict = scoring.get("conflict") or {}
    return {
        "run_date": _iso(snapshot["run_date"]),
        "score_12m": snapshot["score_12m"],
        "score_3m": snapshot["score_3m"],
        # score_12m already includes these points; a conflict that ends or grows moves it by the difference.
        "conflict": {"size": conflict.get("name"), "theatre": conflict.get("theatre"),
                "points_in_score_12m": conflict.get("points", 0),
                "carried_from_earlier_week": bool(conflict.get("carried"))},
        "investability": (scoring.get("investability") or {}).get("status"),
        "ledgers": {
            "friction": snapshot.get("friction_score"),
            "order": snapshot.get("order_score"),
            "information": snapshot.get("information_score"),
            "edge": snapshot.get("edge_score"),
        },
        "condition_flags": snapshot.get("condition_flags") or {},
        "bullet_summary": snapshot.get("bullet_summary") or "",
        "evidence_coverage": snapshot.get("evidence_coverage"),
        "level_scale": "levels run 0 (calm) to 4 (most severe); null means this week's evidence did not answer the question",
        "checklist": checklist,
        "articles": articles,
    }


def combine_scorer_tag(row: dict[str, Any]) -> str | None:
    """Return the tag of the scorer that wrote a snapshot row (`combine.scorer_tag`).

    Args:
        row: A stored snapshot row, with its manifest.

    Returns:
        The scorer tag, or None when the row does not say.
    """
    from backend.llm import combine
    return combine.scorer_tag(row)


def _scorer_changes(series: list[dict[str, Any]], scorer_by_date: dict[str, str | None],
                    offset: float | None) -> list[dict[str, Any]]:
    """Where the scorer changed inside the series, said in words.

    So a step in the score at that date is not read as the country moving.
    """
    out, prev = [], None
    for p in series:
        tag = scorer_by_date.get(_iso(p["run_date"]))
        if tag is None:
            continue
        if prev is not None and tag != prev:
            out.append({
                "run_date": _iso(p["run_date"]), "from": prev, "to": tag,
                "note": ("the scorer model changed at this date; a step in score_12m between the week before "
                         "and this one is the instrument changing, not the country"
                         + (f" (re-scoring the earlier weeks on the new scorer moved score_12m by about "
                            f"{offset:+g} points for this country)" if offset is not None else "")),
            })
        prev = tag
    return out


def _rescore_offset(iso2: str | None) -> float | None:
    """The median score_12m step the stored re-score diagnostics measured for a country, or None."""
    if not iso2:
        return None
    rows = store.read_diagnostics(kind="rescore", country_iso2=iso2)
    deltas = [((r["payload"] or {}).get("diff") or {}).get("score_12m", {}).get("delta") for r in rows]
    deltas = sorted(d for d in deltas if d is not None)
    if not deltas:
        return None
    return deltas[len(deltas) // 2] if len(deltas) % 2 else (deltas[len(deltas) // 2 - 1] + deltas[len(deltas) // 2]) / 2


def _block_trend(series: list[dict[str, Any]], history: list[dict[str, Any]], run_date: dt.date,
                 iso2: str | None = None) -> dict[str, Any]:
    """Block 2: the score series with the 4- and 12-week changes already computed."""
    from backend.llm import combine
    ledgers = ("friction", "order", "information", "edge")
    scorer_by_date = {_iso(h["run_date"]): combine.scorer_tag(h) for h in history}
    points = [{
        "run_date": _iso(p["run_date"]),
        "weeks_ago": _weeks(run_date, p["run_date"]),
        "score_12m": p["score_12m"], "score_3m": p["score_3m"],
        **{led: p.get(f"{led}_score") for led in ledgers},
    } for p in series]
    changes = _scorer_changes(series, scorer_by_date, _rescore_offset(iso2)) if scorer_by_date else []
    change_dates = [c["run_date"] for c in changes]

    def change(days: int) -> dict[str, Any]:
        """The change from the last snapshot at least `days` before the run date to the latest."""
        target = run_date - dt.timedelta(days=days)
        cands = [p for p in series if p["run_date"] <= target]
        if not cands or not series:
            return {"available": False, "note": f"no snapshot {days} or more days before this one"}
        ref, cur = cands[-1], series[-1]
        spans = [d for d in change_dates if _iso(ref["run_date"]) < d <= _iso(cur["run_date"])]
        return {
            "available": True,
            **({"spans_scorer_change": spans} if spans else {}),
            "from_run_date": _iso(ref["run_date"]),
            "gap_days": (run_date - ref["run_date"]).days,
            "score_12m": cur["score_12m"] - ref["score_12m"],
            "score_3m": cur["score_3m"] - ref["score_3m"],
            "ledgers": {led: (None if cur.get(f"{led}_score") is None or ref.get(f"{led}_score") is None
                              else cur[f"{led}_score"] - ref[f"{led}_score"]) for led in ledgers},
        }

    levels: dict[str, list[dict[str, Any]]] = {qid: [] for qid in instrument.QUESTION_IDS}
    for h in sorted(history, key=lambda r: r["run_date"]):
        qs = ((h.get("manifest") or {}).get("scoring") or {}).get("questions") or {}
        for qid in instrument.QUESTION_IDS:
            q = qs.get(qid) or {}
            levels[qid].append({"run_date": _iso(h["run_date"]), "level": q.get("level"),
                                "carried": bool(q.get("carried"))})
    scores = [p["score_12m"] for p in series]
    return {
        "n_snapshots": len(series),
        "span_days": (series[-1]["run_date"] - series[0]["run_date"]).days if series else 0,
        "score_12m_min": min(scores) if scores else None,
        "score_12m_max": max(scores) if scores else None,
        "points": points,
        "change_4w": change(S["horizons_days"]["4w"]),
        "change_12w": change(S["horizons_days"]["12w"]),
        "question_levels_by_week": levels,
        **({"scorer_changes": changes} if changes else {}),
        "note": "computed by code over this country's stored snapshots; nothing here needs arithmetic",
    }


def _period_step(now: Any, before: Any) -> int | None:
    """Return how many periods `now` is past `before`: years for two years, months for two ``YYYY-MM`` months.

    Args:
        now: This week's period.
        before: The previous snapshot's period.

    Returns:
        The step, or None when the two are not of one kind (a switch between annual and monthly).
    """
    if isinstance(now, int) and isinstance(before, int):
        return now - before
    if isinstance(now, str) and isinstance(before, str) and len(now) == len(before) == 7:
        y1, m1 = (int(x) for x in now.split("-"))
        y0, m0 = (int(x) for x in before.split("-"))
        return (y1 - y0) * 12 + (m1 - m0)
    return None


def _block_data(manifest: Manifest, scoring: ScoringResult, prev_manifest: Manifest | None) -> dict[str, Any]:
    """Block 3: the data half, each indicator with its change against the previous snapshot."""
    indicators = scoring.get("indicators") or {}
    prev = ((prev_manifest or {}).get("scoring") or {}).get("indicators") or {}
    as_of = {i.get("code"): i for i in manifest.get("indicators") or []}
    entries = []
    for code, e in indicators.items():
        spec = indicators_mod.INDICATOR_REGISTRY.get(code) or {}
        p = prev.get(code)
        delta = None
        if p and p.get("value") is not None and e.get("value") is not None:
            delta = {
                "value": round(e["value"] - p["value"], 4),
                "period": _period_step(e.get("period"), p.get("period")),
                "risk_score": round((e.get("score") or 0) - (p.get("score") or 0), 2),
            }
        entries.append({
            "code": code,
            "label": spec.get("label") or spec.get("name") or code,
            "ledger": e.get("ledger"),
            "period": e.get("period"),
            "as_of": (as_of.get(code) or {}).get("as_of"),
            "value": e.get("value"),
            "unit": spec.get("unit"),
            "risk_score": e.get("score"),
            "change_vs_previous_snapshot": delta,
        })
    return {
        "data_scores_by_ledger": scoring.get("data_scores") or {},
        "n_indicators_by_ledger": scoring.get("n_indicators_by_ledger") or {},
        "indicators": entries,
        "unscored_codes": scoring.get("unscored_indicators") or [],
        "ledger_text": scoring.get("subscore_text") or {},
        "note": "the indicators that resolved this week, with the change against the previous snapshot where one exists",
    }


def _calendar_rows(iso2: str, run_date: dt.date) -> tuple[list[dict[str, Any]], str]:
    """The calendar rows knowable on the run date in the horizon, and a status phrase."""
    if iso2 not in market_config.FMP_CALENDAR_COUNTRIES:
        return [], "not available (country not in the FMP calendar allowlist)"
    window = dict(start=run_date, end=run_date + dt.timedelta(days=S["calendar_horizon_days"]),
                  created_before=run_date)
    rows = store.read_calendar_events(iso2, **window)
    if rows:
        return rows, "available"
    # Low rows reach this block only; `watch.ingest` and the frontend keep to High and Medium.
    if S["calendar_low_fallback"]:
        low = store.read_calendar_events(iso2, importance=("l",), **window)
        if low:
            return low, "low-impact rows only (no High or Medium row in the window)"
    return rows, "not available (no rows knowable on this date)"


def _block_dated(scoring: ScoringResult, open_items: list[dict[str, Any]],
                 calendar_rows: list[dict[str, Any]], calendar_status: str, run_date: dt.date) -> dict[str, Any]:
    """Block 4: this week's scheduled events, the open watch list and the calendar.

    Calendar items are resolved by the feed, never by the model, so they are
    listed compactly and are not in the set the model must answer for.
    """
    events = (scoring.get("events") or {}).get("valid") or []
    # The model reads back its own masked text: the published title carries real names.
    items = [{
        "item_id": i["item_id"], "kind": i["kind"], "title": i.get("title_masked") or i["title"],
        "due_date": _iso(i.get("due_date")), "window_end": _iso(i.get("window_end")),
        "question": i.get("question"), "expected_direction": i.get("expected_direction"),
        "importance": i.get("importance"), "first_seen": _iso(i["first_seen_run_date"]),
        "weeks_open": _weeks(run_date, i["first_seen_run_date"]), "seen_count": i.get("seen_count"),
    } for i in open_items if i["kind"] != "calendar"]
    calendar_items = [{"title": i.get("title_masked") or i["title"], "due_date": _iso(i.get("due_date"))}
                      for i in open_items if i["kind"] == "calendar"]
    cal = [{
        "event_id": c["event_id"], "date": _iso(c["event_time"]), "event": c["event"],
        "importance": c.get("importance"), "estimate": c.get("estimate"), "previous": c.get("previous"),
        **({"label": "Low impact"} if c.get("importance") == "l" else {}),
    } for c in calendar_rows]
    return {
        "scheduled_events_this_week": events,
        "open_watch_items": items,
        "open_watch_items_note": "resolve each of these: happened, did_not_happen or still_open",
        "open_calendar_items": calendar_items,
        "open_calendar_items_note": "resolved by the calendar feed, not by you; shown so you do not propose them again",
        "calendar_next_90_days": cal,
        "calendar_status": calendar_status,
    }


_PREV_FIELDS = ("run_date", "horizon_4w", "horizon_12w", "ledger_direction", "drivers", "base_case",
                "upside_risk", "downside_risk", "headed_text", "confidence", "key_uncertainties",
                "changes_since_last")


def _block_memory(iso2: str, run_date: dt.date) -> tuple[dict[str, Any], dt.date | None]:
    """Block 5: the previous outlook and its grades matured by the run date, and that outlook's date."""
    prev = store.read_latest_outlook(iso2, before=run_date)
    if not prev:
        return {"previous_outlook": None, "evaluations": [], "note": "first outlook"}, None
    view = {k: (_iso(prev[k]) if k == "run_date" else prev.get(k)) for k in _PREV_FIELDS}
    view["weeks_ago"] = _weeks(run_date, prev["run_date"])
    evals = []
    for d in store.read_diagnostics(kind=forecast_grade.EVAL_KIND, country_iso2=iso2, run_date=prev["run_date"]):
        p = d.get("payload") or {}
        realized_on = to_date(p.get("realized_run_date"))
        if d["variant"] in forecast_grade.PRODUCTION_VARIANTS and realized_on and realized_on <= run_date:
            evals.append({
                "horizon": d["variant"], "realized": p.get("realized"), "range_hit": p.get("range_hit"),
                "direction_hit": p.get("direction_hit"), "abs_error_to_midpoint": p.get("abs_error_to_midpoint"),
                "brier": p.get("brier"), "ledger_direction_hits": p.get("ledger_direction_hits"),
            })
    note = ("what the previous outlook predicted, and how it was graded" if evals
            else "what the previous outlook predicted; it has not matured yet")
    return {"previous_outlook": view, "evaluations": evals, "note": note}, prev["run_date"]


def _quantile(values: list[float], q: float) -> float:
    """The `q` quantile by linear interpolation, to two decimals; NaN when empty."""
    if not values:
        return float("nan")
    ordered = sorted(values)
    pos = (len(ordered) - 1) * q
    lo, hi = int(pos), min(int(pos) + 1, len(ordered) - 1)
    return round(ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo), 2)


def _block_base_rates(run_date: dt.date, noise: dict[str, Any]) -> dict[str, Any]:
    """Block 6: how far score_12m moves in 4 and 12 weeks across the roster, with the noise floor."""
    rows = store.read_roster_scores(until=run_date)
    by_country: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_country.setdefault(r["country_iso2"], []).append(r)
    changes: dict[str, list[int]] = {"4w": [], "12w": []}
    for series in by_country.values():
        series.sort(key=lambda r: r["run_date"])
        for i in range(len(series)):
            for j in range(i + 1, len(series)):
                gap = (series[j]["run_date"] - series[i]["run_date"]).days
                for h, (lo, hi) in S["base_rate_gap_days"].items():
                    if lo <= gap <= hi:
                        changes[h].append(series[j]["score_12m"] - series[i]["score_12m"])
    floor = noise.get("floor_in_use", noise.get("floor_12m"))

    def stats(vals: list[int], h: str) -> dict[str, Any]:
        """The summary of one horizon's observed changes."""
        lo, hi = S["base_rate_gap_days"][h]
        if not vals:
            return {"n_pairs": 0, "note": f"no two snapshots of one country {lo}-{hi} days apart on record yet"}
        abs_vals = [abs(v) for v in vals]
        return {
            "n_pairs": len(vals),
            "median_change": round(statistics.median(vals), 2),
            "iqr_change": [_quantile([float(v) for v in vals], 0.25), _quantile([float(v) for v in vals], 0.75)],
            "p90_abs_change": _quantile([float(v) for v in abs_vals], 0.9),
            "share_beyond_noise_floor": (round(sum(1 for v in abs_vals if v > floor) / len(vals), 3)
                                         if floor is not None else None),
        }

    return {
        "score_12m_change_4w": stats(changes["4w"], "4w"),
        "score_12m_change_12w": stats(changes["12w"], "12w"),
        "noise_floor": noise,
        "countries_on_record": len(by_country),
        "snapshots_on_record": len(rows),
        "note": "computed by code over every country and every week on record up to this date",
    }

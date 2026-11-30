"""The forecast ledger's report (`forecast-report`) and the calibration memo the outlook reads.

The report prints hit rates, Brier scores, calibration and systematic errors; `write_lessons`
runs at the end of every `etl` and stores the memo as an `llm_artifact` of kind `lessons`.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
from collections.abc import Callable, Sequence
from typing import Any

from backend.data_upsert import store
from backend.llm.forecast.grade import (
    EVAL_KIND, INSTRUMENT_SUFFIX, LATE_SUFFIX, PRODUCTION_VARIANTS, WATCH_EVAL_KIND, _rate,
    pending_across_switch, run, scorer_switches,
)
from backend.llm.forecast.noise import LEDGERS, S, noise_floor
from backend.util.dates import to_date
from backend.llm.outlook import instrument as outlook_instrument
from backend.util import roster, db, provenance
from backend.util.hashing import content_hash
from backend.util.shapes import OutlookRow

__all__ = [
    "systematic_errors", "report", "write_lessons", "run_report",
]

logger = logging.getLogger(__name__)


def _mean(values: Sequence[float | None]) -> float | None:
    """The mean of the values that are not None, to 3 places; None when there are none."""
    vals = [v for v in values if v is not None]
    return round(sum(vals) / len(vals), 3) if vals else None


# --- aggregates -------------------------------------------------------------

_CONF_BUCKETS = ((0.0, 0.5), (0.5, 0.7), (0.7, 0.85), (0.85, 1.01))


def _aggregate(evals: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Hit rates, Brier, log loss, errors and calibration by confidence over `evals`."""
    if not evals:
        return {"n": 0}
    out = {
        "n": len(evals),
        "range_hit_rate": _rate([e["range_hit"] for e in evals]),
        "direction_hit_rate": _rate([e["direction_hit"] for e in evals]),
        "direction_hit_within_noise_rate": _rate([e["direction_hit_within_noise"] for e in evals]),
        "mean_brier": _mean([e["brier"] for e in evals]),
        "mean_log_loss": _mean([e["log_loss"] for e in evals]),
        "mae": _mean([e["abs_error_to_midpoint"] for e in evals]),
        "mean_signed_error": _mean([e["signed_error"] for e in evals]),
        "mean_width": _mean([e["range_width"] for e in evals]),
        "mean_confidence": _mean([e.get("confidence") for e in evals]),
        "ledger_direction_hit_rate": {
            led: _rate([(e.get("ledger_direction_hits") or {}).get(led) for e in evals]) for led in LEDGERS
        },
        "calibration_by_confidence": [],
    }
    for lo, hi in _CONF_BUCKETS:
        bucket = [e for e in evals if e.get("confidence") is not None and lo <= e["confidence"] < hi]
        if bucket:
            out["calibration_by_confidence"].append({
                "bucket": f"{lo:.2f}-{min(hi, 1.0):.2f}", "n": len(bucket),
                "mean_confidence": _mean([e["confidence"] for e in bucket]),
                "range_hit_rate": _rate([e["range_hit"] for e in bucket]),
                "direction_hit_rate": _rate([e["direction_hit"] for e in bucket]),
            })
    return out


def _cut(evals: Sequence[dict[str, Any]],
         key: Callable[[dict[str, Any]], Any]) -> dict[str, dict[str, Any]]:
    """`_aggregate` per group of `evals`, grouped by `str(key(e))`, in sorted group order."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for e in evals:
        groups.setdefault(str(key(e)), []).append(e)
    return {k: _aggregate(v) for k, v in sorted(groups.items())}


def systematic_errors(evals: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Return where the instrument leans, computed from the grades rather than opined.

    Args:
        evals: Production grades, each an `outlook-eval` payload with its `country_iso2`.

    Returns:
        The mean signed error by driver ledger, the direction bias, hit rate by range
        width and the countries whose errors cluster; ``{"n": 0, "note"}`` when empty.
    """
    if not evals:
        return {"n": 0, "note": "insufficient: no production-matured evaluations"}
    by_driver: dict[str, list[float]] = {}
    for e in evals:
        for led in e.get("driver_ledgers") or ["(none)"]:
            by_driver.setdefault(led, []).append(e["signed_error"])
    ups = [e for e in evals if e["forecast"]["direction"] == "up"]
    downs = [e for e in evals if e["forecast"]["direction"] == "down"]
    flats = [e for e in evals if e["forecast"]["direction"] == "flat"]
    widths = ((0, 5), (5, 10), (10, 20), (20, 101))
    width_vs_hit = []
    for lo, hi in widths:
        bucket = [e for e in evals if lo <= e["range_width"] < hi]
        if bucket:
            width_vs_hit.append({"width": f"{lo}-{hi - 1 if hi <= 100 else 100}", "n": len(bucket),
                                 "range_hit_rate": _rate([e["range_hit"] for e in bucket])})
    overall_mae = _mean([e["abs_error_to_midpoint"] for e in evals]) or 0
    by_country = {}
    for iso2, group in _cut(evals, lambda e: e["country_iso2"]).items():
        by_country[iso2] = {"n": group["n"], "mean_signed_error": group["mean_signed_error"],
                            "range_hit_rate": group["range_hit_rate"],
                            "clustered": abs(group["mean_signed_error"] or 0) > overall_mae}
    return {
        "n": len(evals),
        "mean_signed_error_by_driver_ledger": {k: {"n": len(v), "mean_signed_error": _mean(v)}
                                                for k, v in sorted(by_driver.items())},
        "direction_bias": {
            "up_calls": len(ups),
            "up_realized_not_up": _rate([e["realized"]["change"] <= e["noise_floor"] for e in ups]) if ups else None,
            "down_calls": len(downs),
            "down_realized_not_down": _rate([e["realized"]["change"] >= -e["noise_floor"] for e in downs]) if downs else None,
            "flat_calls": len(flats),
            "flat_realized_moved": _rate([abs(e["realized"]["change"]) > e["noise_floor"] for e in flats]) if flats else None,
        },
        "range_width_vs_hit_rate": width_vs_hit,
        "mean_width": _mean([e["range_width"] for e in evals]),
        "overall_range_hit_rate": _rate([e["range_hit"] for e in evals]),
        "by_country": by_country,
        "countries_clustered": sorted(k for k, v in by_country.items() if v["clustered"]),
    }


# --- the report -------------------------------------------------------------


def _eval_rows(variant_filter: Callable[[str], bool]) -> list[dict[str, Any]]:
    """Every stored grade whose variant passes `variant_filter`, with its row's keys added."""
    rows = []
    for d in store.read_diagnostics(kind=EVAL_KIND):
        if variant_filter(d["variant"]):
            e = dict(d["payload"] or {})
            e["country_iso2"], e["variant"], e["run_date"] = d["country_iso2"], d["variant"], d["run_date"]
            rows.append(e)
    return rows


def _first_maturation(outlooks: Sequence[OutlookRow], graded: set[tuple[str, dt.date, str]],
                      horizon: str, today: dt.date) -> dict[str, Any] | None:
    """The earliest date a not-yet-graded production forecast can mature, and how many passed."""
    pending = []
    for o in outlooks:
        key = (o["country_iso2"], to_date(o["run_date"]), horizon)
        if key in graded:
            continue
        target = to_date(o["run_date"]) + dt.timedelta(days=S["horizons_days"][horizon])
        pending.append((target, o["country_iso2"]))
    if not pending:
        return None
    future = [(t, c) for t, c in pending if t >= today]
    passed = sum(1 for t, _ in pending if t < today)
    if not future:
        return {"date": None, "countries": [], "passed": passed}
    target = min(t for t, _ in future)
    return {"date": target.isoformat(), "countries": sorted({c for t, c in future if t == target}), "passed": passed}


def _fmt_rate(v: float | None) -> str:
    """A rate as a whole percentage, or `-`."""
    return "-" if v is None else f"{v:.0%}"


def _fmt_num(v: float | None, nd: int = 2) -> str:
    """A number to `nd` places, or `-`."""
    return "-" if v is None else f"{v:.{nd}f}"


def _table(title: str, cuts: dict[str, dict[str, Any]]) -> list[str]:
    """The printed table of one set of aggregates, one row per cut."""
    lines = [f"  {title}", f"  {'cut':<22} {'n':>3} {'range':>6} {'dir':>5} {'dir~':>5} {'brier':>6} {'mae':>6} {'width':>6} {'conf':>5}"]
    for name, a in cuts.items():
        if a["n"] == 0:
            lines.append(f"  {name:<22} {0:>3}")
            continue
        lines.append(f"  {name[:22]:<22} {a['n']:>3} {_fmt_rate(a['range_hit_rate']):>6} "
                     f"{_fmt_rate(a['direction_hit_rate']):>5} {_fmt_rate(a['direction_hit_within_noise_rate']):>5} "
                     f"{_fmt_num(a['mean_brier'], 3):>6} {_fmt_num(a['mae'], 1):>6} {_fmt_num(a['mean_width'], 1):>6} "
                     f"{_fmt_num(a['mean_confidence']):>5}")
    return lines


def report(run_date: dt.date | None = None, *, record: bool = True) -> dict[str, Any]:
    """Print the forecast ledger, record it in `run_ledger`, and return it.

    Printed in order: coverage, 4w, 12w, arms, the plumbing tables, the watch list,
    systematic errors.

    Args:
        run_date: The report's date, default today.
        record: Whether to write the `run_ledger` row of job type `forecast-report`.

    Returns:
        ``{"run_date", "coverage", "tables", "arms", "late", "instrument", "watch",
        "systematic_errors", "outlook_prompt_version"}``, as recorded.
    """
    today = run_date or dt.date.today()
    outlooks = store.read_all_outlooks()
    production = _eval_rows(lambda v: v in PRODUCTION_VARIANTS)
    late = _eval_rows(lambda v: v.endswith(LATE_SUFFIX) and "|" not in v)
    instrument = _eval_rows(lambda v: v.endswith(INSTRUMENT_SUFFIX) and "|" not in v)
    arms = _eval_rows(lambda v: "|" in v)
    noise = noise_floor()
    graded = {(e["country_iso2"], to_date(e["run_date"]), e["horizon"]) for e in production + late + instrument}
    switch = scorer_switches()
    pending_across = pending_across_switch(outlooks, graded)

    coverage = {
        "outlooks": len(outlooks),
        "countries": len({o["country_iso2"] for o in outlooks}),
        "run_dates": sorted({to_date(o["run_date"]).isoformat() for o in outlooks}),
        "matured": {h: sum(1 for e in production if e["horizon"] == h) for h in PRODUCTION_VARIANTS},
        "late": {h: sum(1 for e in late if e["horizon"] == h) for h in PRODUCTION_VARIANTS},
        "instrument": {h: sum(1 for e in instrument if e["horizon"] == h) for h in PRODUCTION_VARIANTS},
        "scorer_switches": switch,
        "pending_across_switch": pending_across,
        "first_maturation": {h: _first_maturation(outlooks, graded, h, today) for h in PRODUCTION_VARIANTS},
        "noise_floor": noise.get("floor_in_use"),
        "noise_floor_measured": noise.get("floor_12m"),
        "noise_floor_reason": noise.get("floor_reason"),
        "noise_source": noise.get("source"),
    }
    tables = _horizon_tables(production)
    arm_table = _arm_table(production, arms)
    arm_late = [e for e in arms if e["variant"].endswith(LATE_SUFFIX)]
    watch_rows = _latest_watch_rows()
    errors = systematic_errors(production)

    lines = ["", f"=== Forecast ledger - {today} ===", ""]
    lines += _coverage_lines(coverage, switch, pending_across, noise)
    lines += _horizon_lines(tables)
    lines += _arm_lines(arm_table)
    lines += _plumbing_lines(late, instrument, arm_late)
    lines += _watch_lines(watch_rows)
    lines += _error_lines(errors)
    for line in lines:
        print(line)

    out = {"run_date": today.isoformat(), "coverage": coverage, "tables": tables, "arms": arm_table,
           "late": late, "instrument": instrument, "watch": watch_rows, "systematic_errors": errors,
           "outlook_prompt_version": outlook_instrument.OUTLOOK_PROMPT_VERSION}
    if record:
        try:
            store.write_ledger(job_type="forecast-report", run_date=today, status="ok",
                               git_sha=provenance.git_sha(), detail=json.loads(json.dumps(out, default=str)))
        except Exception as exc:
            logger.warning(f"[forecast-report] could not record the report: {exc}")
    return out


def _horizon_tables(production: Sequence[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Per horizon: the overall aggregate and the cuts by country, prompt and lessons version."""
    tables = {}
    for h in PRODUCTION_VARIANTS:
        evals = [e for e in production if e["horizon"] == h]
        tables[h] = {
            "overall": _aggregate(evals),
            "by_country": _cut(evals, lambda e: e["country_iso2"]),
            "by_prompt_version": _cut(evals, lambda e: (e.get("outlook_prompt_version") or "?")[:12]),
            "by_lessons_version": _cut(evals, lambda e: (e.get("lessons_version") or "none")[:12]),
        }
    return tables


def _arm_table(production: Sequence[dict[str, Any]],
               arms: Sequence[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Per horizon: production's aggregate, then each prompt arm's, in order of first appearance."""
    arm_table = {}
    for h in PRODUCTION_VARIANTS:
        arm_table[h] = {"production": _aggregate([e for e in production if e["horizon"] == h])}
        for e in arms:
            name = e["variant"].split("|")[0]
            if e["variant"].endswith(h):
                arm_table[h].setdefault(name, [])
        for name in [k for k in arm_table[h] if k != "production"]:
            arm_table[h][name] = _aggregate([e for e in arms if e["variant"] == f"{name}|{h}"])
    return arm_table


def _latest_watch_rows() -> list[dict[str, Any]]:
    """Each roster country's newest `watch-eval` payload, with its `iso2` first."""
    watch_rows = []
    for entry in roster.COUNTRY_ROSTER:
        rows = store.read_diagnostics(kind=WATCH_EVAL_KIND, country_iso2=entry["iso2"])
        if rows:
            watch_rows.append({"iso2": entry["iso2"], **(rows[-1]["payload"] or {})})
    return watch_rows


def _coverage_lines(coverage: dict[str, Any], switch: list[dict[str, Any]],
                    pending_across: dict[str, Any], noise: dict[str, Any]) -> list[str]:
    """The ledger's coverage block: outlooks, maturation per horizon, scorer switches, the floor."""
    lines = []
    lines.append(f"coverage: {coverage['outlooks']} outlooks over {coverage['countries']} countries and "
                 f"{len(coverage['run_dates'])} run dates ({', '.join(coverage['run_dates'])})")
    for h in PRODUCTION_VARIANTS:
        fm = coverage["first_maturation"][h]
        nxt = ("none pending" if not fm else
               (f"first possible {fm['date']} ({', '.join(fm['countries'])})" if fm["date"] else "no future target")
               + (f"; {fm['passed']} target(s) already passed without a qualifying snapshot" if fm["passed"] else ""))
        lines.append(f"  {h}: {coverage['matured'][h]} production-matured, {coverage['late'][h]} late (plumbing), "
                     f"{coverage['instrument'][h]} across the scorer switch; {nxt}")
    for sw in switch:
        lines.append(f"  scorer switch on {sw['date']}: {sw['from']} -> {sw['to']} ({', '.join(sw['countries'])})")
    if switch:
        lines.append(f"  {pending_across['count']} pending forecast horizon(s) were made on an earlier scorer "
                     f"and will grade as {INSTRUMENT_SUFFIX}")
    lines.append(f"  noise floor: {noise.get('phrase')}")
    return lines


def _horizon_lines(tables: dict[str, dict[str, Any]]) -> list[str]:
    """Each horizon's tables: overall, by country, by prompt and lessons version, calibration."""
    lines = []
    for h in PRODUCTION_VARIANTS:
        label = "short term (4 weeks)" if h == "4w" else "long term (12 weeks)"
        lines.append("")
        if tables[h]["overall"]["n"] == 0:
            lines.append(f"  {label}: no production-matured forecasts yet")
            continue
        lines += _table(f"{label}: overall", {"all": tables[h]["overall"]})
        lines += _table("  by country", tables[h]["by_country"])
        lines += _table("  by outlook_prompt_version", tables[h]["by_prompt_version"])
        lines += _table("  by lessons_version", tables[h]["by_lessons_version"])
        for b in tables[h]["overall"]["calibration_by_confidence"]:
            lines.append(f"    confidence {b['bucket']}: n {b['n']}, mean conf {b['mean_confidence']}, "
                         f"range hit {_fmt_rate(b['range_hit_rate'])}, direction hit {_fmt_rate(b['direction_hit_rate'])}")
    return lines


def _arm_lines(arm_table: dict[str, dict[str, Any]]) -> list[str]:
    """The prompt arms side by side with production, per horizon."""
    lines = []
    lines.append("")
    if any(len(v) > 1 for v in arm_table.values()):
        for h in PRODUCTION_VARIANTS:
            lines += _table(f"arms side by side, {h} (production-matured only)", arm_table[h])
    else:
        lines.append("  arms: no matured arm evaluations yet")
    return lines


def _plumbing_lines(late: Sequence[dict[str, Any]], instrument: Sequence[dict[str, Any]],
                    arm_late: Sequence[dict[str, Any]]) -> list[str]:
    """The excluded grades, one line each: late realizations, then those across a scorer switch."""
    lines = []
    lines.append("")
    lines.append(f"  PLUMBING CHECK: realizations 8 to {S['late_tolerance_days']} days late. Excluded from the "
                 f"memo, the API track record and the export; they prove the eval path, not the instrument.")
    if not late and not arm_late:
        lines.append("    none")
    for e in sorted(late, key=lambda e: (e["horizon"], e["country_iso2"])):
        f = e["forecast"]
        lines.append(f"    {e['country_iso2']} {e['origin_run_date']} {e['horizon']}: forecast {f['direction']} "
                     f"{f['score_low']}-{f['score_high']} | realized {e['realized']['score_12m']} "
                     f"({e['realized']['change']:+d}) on {e['realized_run_date']}, {e['days_late']} days late | "
                     f"range {'hit' if e['range_hit'] else 'miss'}, direction {'hit' if e['direction_hit'] else 'miss'}, "
                     f"brier {e['brier']:.3f}")
    lines.append("")
    lines.append(f"  PLUMBING CHECK: forecast and realization scored by different scorers ({INSTRUMENT_SUFFIX}). "
                 f"Excluded like the late rows; the offset is the step 6 re-score of the forecast's own week.")
    if not instrument:
        lines.append("    none")
    for e in sorted(instrument, key=lambda e: (e["horizon"], e["country_iso2"])):
        f, off = e["forecast"], e.get("instrument_offset") or {}
        lines.append(f"    {e['country_iso2']} {e['origin_run_date']} {e['horizon']}: forecast {f['direction']} "
                     f"{f['score_low']}-{f['score_high']} | realized {e['realized']['score_12m']} "
                     f"({e['realized']['change']:+d}) on {e['realized_run_date']} | "
                     f"{e.get('origin_scorer')} -> {e.get('realized_scorer')} | measured offset "
                     f"{off.get('score_12m') if off.get('score_12m') is not None else 'not measured'}")
    for e in sorted(arm_late, key=lambda e: (e["variant"], e["country_iso2"])):
        f = e["forecast"]
        lines.append(f"    arm {e['variant']} {e['country_iso2']} {e['origin_run_date']}: forecast {f['direction']} "
                     f"{f['score_low']}-{f['score_high']} | realized {e['realized']['score_12m']} "
                     f"({e['realized']['change']:+d}), {e['days_late']} days late | "
                     f"range {'hit' if e['range_hit'] else 'miss'}, brier {e['brier']:.3f}")
    return lines


def _watch_lines(watch_rows: Sequence[dict[str, Any]]) -> list[str]:
    """The watch list's table: each country's latest week."""
    lines = []
    lines.append("")
    lines.append(f"  watch list (latest week per country)")
    lines.append(f"  {'':<4} {'open':>4} {'wk +':>4} {'wk -':>4} {'wk exp':>6} {'wk sup':>6} {'prec12w':>7} {'lead':>5} {'shown':>5}")
    for w in watch_rows:
        r = w.get("resolved_this_week") or {}
        lines.append(f"  {w['iso2']:<4} {w.get('open', 0):>4} {r.get('happened', 0):>4} {r.get('did_not_happen', 0):>4} "
                     f"{r.get('expired', 0):>6} {r.get('superseded', 0):>6} {_fmt_rate(w.get('precision_12w')):>7} "
                     f"{_fmt_num(w.get('median_lead_days'), 0):>5} {_fmt_rate(w.get('happened_shown_share')):>5}")
    if not watch_rows:
        lines.append("    no watch-eval rows yet")
    return lines


def _error_lines(errors: dict[str, Any]) -> list[str]:
    """The systematic-errors block, closed by an empty line."""
    lines = []
    lines.append("")
    lines.append("  systematic errors (production-matured only)")
    if errors.get("n", 0) == 0:
        lines.append(f"    {errors.get('note')}")
    else:
        for led, v in errors["mean_signed_error_by_driver_ledger"].items():
            lines.append(f"    driver {led}: n {v['n']}, mean signed error {v['mean_signed_error']:+.2f}")
        db_ = errors["direction_bias"]
        lines.append(f"    direction bias: up calls {db_['up_calls']} realized not-up {_fmt_rate(db_['up_realized_not_up'])}; "
                     f"down calls {db_['down_calls']} realized not-down {_fmt_rate(db_['down_realized_not_down'])}; "
                     f"flat calls {db_['flat_calls']} moved {_fmt_rate(db_['flat_realized_moved'])}")
        for b in errors["range_width_vs_hit_rate"]:
            lines.append(f"    width {b['width']}: n {b['n']}, range hit {_fmt_rate(b['range_hit_rate'])}")
        lines.append(f"    clustered by country: {', '.join(errors['countries_clustered']) or 'none'}")
    lines.append("")
    return lines


# --- the calibration memo ---------------------------------------------------


def _memo_text(errors: dict[str, Any], aggregates: dict[str, dict[str, Any]]) -> str:
    """The memo's sentences from the numbers, cut at a sentence end to fit `max_chars["memo"]`."""
    parts: list[str] = []
    n = errors["n"]
    parts.append(f"Over {n} matured production outlooks:")
    for h, a in aggregates.items():
        if a.get("n"):
            parts.append(f"{h}: ranges hit {a['range_hit_rate']:.0%} of {a['n']} at a mean width of "
                         f"{a['mean_width']:.1f} points; direction calls hit {a['direction_hit_rate']:.0%}; "
                         f"mean error to midpoint {a['mae']:.1f}; mean Brier {a['mean_brier']:.3f}.")
    db_ = errors["direction_bias"]
    if db_["up_calls"]:
        parts.append(f"Of {db_['up_calls']} up calls, {db_['up_realized_not_up']:.0%} realized flat or down.")
    if db_["down_calls"]:
        parts.append(f"Of {db_['down_calls']} down calls, {db_['down_realized_not_down']:.0%} realized flat or up.")
    if db_["flat_calls"]:
        parts.append(f"Of {db_['flat_calls']} flat calls, {db_['flat_realized_moved']:.0%} moved beyond the noise floor.")
    for led, v in errors["mean_signed_error_by_driver_ledger"].items():
        if v["n"] >= 2 and v["mean_signed_error"] is not None and abs(v["mean_signed_error"]) >= 2:
            lean = "under" if v["mean_signed_error"] > 0 else "over"
            parts.append(f"With {led} as a driver ({v['n']}), midpoints {lean}-predicted the realized score by "
                         f"{abs(v['mean_signed_error']):.1f} points on average.")
    for b in errors["range_width_vs_hit_rate"]:
        parts.append(f"Ranges of width {b['width']} hit {b['range_hit_rate']:.0%} of {b['n']}.")
    if errors["countries_clustered"]:
        parts.append(f"Errors cluster in {', '.join(errors['countries_clustered'])}.")
    text = " ".join(parts)
    limit = S["max_chars"]["memo"]
    if len(text) > limit:
        cut = text[:limit].rfind(". ")
        text = text[: cut + 1] if cut > limit // 2 else text[:limit]
    return text


def write_lessons(run_date: dt.date | None = None) -> dict[str, Any] | None:
    """Turn the systematic errors into the calibration memo and store it, keyed by its hash.

    Production grades only: late and cross-scorer rows never teach the instrument. The
    hash, and so the outlook's `lessons_version`, changes only when a new grade matures.

    Args:
        run_date: The date stamped on a newly written memo, default today.

    Returns:
        ``{"hash", "text", "changed"}``, or None when nothing has matured (the outlook
        then keeps reading "no evaluated history yet").
    """
    production = _eval_rows(lambda v: v in PRODUCTION_VARIANTS)
    if not production:
        logger.info("[lessons] no production-matured evaluations; the memo is not written")
        return None
    errors = systematic_errors(production)
    aggregates = {h: _aggregate([e for e in production if e["horizon"] == h]) for h in PRODUCTION_VARIANTS}
    text = _memo_text(errors, aggregates)
    digest = content_hash(text)
    latest = store.read_latest_artifact(kind="lessons")
    if latest and latest["content_sha256"] == digest:
        logger.info(f"[lessons] memo unchanged ({digest[:12]})")
        return {"hash": digest, "text": text, "changed": False}
    store.write_artifacts(
        [(digest, {"text": text, "n_evaluations": len(production),
                   "run_date": (run_date or dt.date.today()).isoformat(),
                   "outlook_prompt_version": outlook_instrument.OUTLOOK_PROMPT_VERSION})],
        kind="lessons", version=outlook_instrument.OUTLOOK_PROMPT_VERSION, model="code",
    )
    logger.info(f"[lessons] memo written ({digest[:12]}, {len(text)} chars, {len(production)} evaluations)")
    return {"hash": digest, "text": text, "changed": True}


# --- entry points -----------------------------------------------------------


def run_report() -> dict[str, Any]:
    """Run `main.py forecast-report`: grade what has matured, then print the ledger.

    Returns:
        What `report()` returns.
    """
    db.announce()
    run()
    return report()

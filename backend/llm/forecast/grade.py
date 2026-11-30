"""Grade every stored outlook whose 4- or 12-week horizon has matured, and the watch list.

Runs at the end of every `etl` and inside `forecast-report`. It reads the record, never
the run, and writes each grade to `snapshot_diagnostic` (a measurement of the instrument).
"""

from __future__ import annotations

import datetime as dt
import logging
import math
import statistics
from collections.abc import Sequence
from typing import Any

from backend.data_upsert import store
from backend.llm.forecast.noise import LEDGERS, S, noise_floor
from backend.util.dates import to_date
from backend.llm.outlook import instrument as outlook_instrument
from backend.llm.outlook.validate import band_of
from backend.util import roster
from backend.util.shapes import OutlookRow

__all__ = [
    "EVAL_KIND", "ARM_KIND", "WATCH_EVAL_KIND", "PRODUCTION_VARIANTS",
    "matured", "evaluate_one", "run", "watch_eval",
]

logger = logging.getLogger(__name__)

#: A forecast's grade. Variant `4w`/`12w` is production; `<arm>|4w` a prompt arm, graded alike.
EVAL_KIND = "outlook-eval"
#: A diagnostic prompt arm's forecast, graded beside production and promoted by nobody.
ARM_KIND = "outlook-arm"
#: The watch list's week, per country.
WATCH_EVAL_KIND = "watch-eval"
PRODUCTION_VARIANTS = tuple(S["horizons_days"])            # ("4w", "12w")
#: A realization 8 to 45 days late: it proves the plumbing, and a 43-day move is not a
#: 4-week outcome, so the memo, the API track record and the export leave it out.
LATE_SUFFIX = "-late"
#: Forecast and realization scored by different scorers: the change includes the switch,
#: so it is excluded like `-late` (readers match the bare horizon exactly).
INSTRUMENT_SUFFIX = "-instrument"
#: Where the measured offset at a scorer switch is stored.
RESCORE_KIND = "rescore"


def _rate(flags: Sequence[Any]) -> float | None:
    """The share of true flags, ignoring None, to 3 places; None when nothing counts."""
    vals = [bool(f) for f in flags if f is not None]
    return round(sum(vals) / len(vals), 3) if vals else None


# --- maturity and grading ---------------------------------------------------


def matured(iso2: str, run_date: dt.date, horizon: str) -> dict[str, Any] | None:
    """Return the snapshot a forecast is graded against, or None when none qualifies.

    Args:
        iso2: The country.
        run_date: The week the forecast was made.
        horizon: `4w` or `12w`.

    Returns:
        ``{"variant", "snapshot", "days_late", "target"}``, with the bare horizon as the
        variant when the first snapshot on or after the target is at most
        `maturity_tolerance_days` late and the `-late` variant up to `late_tolerance_days`;
        None beyond that or when no snapshot exists yet.

    Raises:
        ValueError: If `horizon` is not one of the outlook's horizons.
    """
    if horizon not in S["horizons_days"]:
        raise ValueError(f"horizon must be one of {list(S['horizons_days'])}, got {horizon!r}")
    target = run_date + dt.timedelta(days=S["horizons_days"][horizon])
    snap = store.first_snapshot_on_or_after(iso2, target)
    if not snap:
        return None
    late = (snap["run_date"] - target).days
    if late <= S["maturity_tolerance_days"]:
        return {"variant": horizon, "snapshot": snap, "days_late": late, "target": target}
    if late <= S["late_tolerance_days"]:
        return {"variant": horizon + LATE_SUFFIX, "snapshot": snap, "days_late": late, "target": target}
    return None


def _direction(change: float | None, floor: float | None) -> str | None:
    """`flat` when the change is within the floor, else `up` or `down`; None without a change."""
    if change is None:
        return None
    if abs(change) <= (floor or 0):
        return "flat"
    return "up" if change > 0 else "down"


def evaluate_one(
    outlook: OutlookRow, horizon: str, realized: dict[str, Any], origin: dict[str, Any], *,
    noise: dict[str, Any], days_late: int, arm: str | None = None,
) -> dict[str, Any]:
    """Grade one horizon of one forecast against the realized snapshot.

    Args:
        outlook: The forecast (a stored outlook row, or an arm's payload with its keys).
        horizon: `4w` or `12w`.
        realized: The snapshot the forecast matured on (`matured(...)["snapshot"]`).
        origin: The snapshot of the forecast's own week.
        noise: What `noise_floor()` returns; the floor in use decides `flat`.
        days_late: How many days after the target the realization arrived.
        arm: The prompt arm's name, or None for production.

    Returns:
        The grade as stored in `outlook-eval`, computed as:
          change        = realized.score_12m - origin.score_12m
          realized dir  = flat if |change| <= floor else up/down
          range_hit     = low <= realized <= high
          direction_hit = forecast direction == realized direction
          within_noise  = direction_hit or |change| <= floor
          abs_error     = |realized - (low + high) / 2|
          brier         = sum over bands of (p_band - 1[realized band])^2
          log_loss      = -ln(max(p[realized band], 1e-3))

    Raises:
        ValueError: If `horizon` is not one of the outlook's horizons.
    """
    if horizon not in S["horizons_days"]:
        raise ValueError(f"horizon must be one of {list(S['horizons_days'])}, got {horizon!r}")
    h = outlook[f"horizon_{horizon}"]
    floor = noise.get("floor_in_use", noise.get("floor_12m")) or 0
    floors = noise.get("floor_by_ledger_in_use", noise.get("floor_by_ledger")) or {}
    score = realized["score_12m"]
    change = score - origin["score_12m"]
    realized_dir = _direction(change, floor)
    lo, hi = h["score_low"], h["score_high"]
    mid = (lo + hi) / 2
    band = band_of(score)
    p = h.get("p_band") or {}
    brier = sum((float(p.get(b, 0.0)) - (1.0 if b == band else 0.0)) ** 2 for b in S["bands"])
    log_loss = -math.log(max(float(p.get(band, 0.0)), 1e-3))
    ledger_dirs, ledger_hits = {}, {}
    for led in LEDGERS:
        r, o = realized.get(f"{led}_score"), origin.get(f"{led}_score")
        d = _direction(None if r is None or o is None else r - o, floors.get(led) if floors.get(led) is not None else floor)
        ledger_dirs[led] = d
        ledger_hits[led] = None if d is None else ((outlook.get("ledger_direction") or {}).get(led) == d)
    return {
        "horizon": horizon,
        "arm": arm,
        "origin_run_date": to_date(outlook["run_date"]).isoformat(),
        "origin_score_12m": origin["score_12m"],
        "target_date": (to_date(outlook["run_date"]) + dt.timedelta(days=S["horizons_days"][horizon])).isoformat(),
        "realized_run_date": realized["run_date"].isoformat(),
        "days_late": days_late,
        "forecast": {"direction": h["direction"], "score_low": lo, "score_high": hi, "p_band": p},
        "realized": {"score_12m": score, "change": change, "band": band, "ledger_directions": ledger_dirs,
                     "ledgers": {led: realized.get(f"{led}_score") for led in LEDGERS}},
        "range_hit": lo <= score <= hi,
        "range_width": hi - lo,
        "direction_hit": h["direction"] == realized_dir,
        "direction_hit_within_noise": h["direction"] == realized_dir or abs(change) <= floor,
        "abs_error_to_midpoint": round(abs(score - mid), 2),
        "signed_error": round(score - mid, 2),
        "brier": round(brier, 4),
        "log_loss": round(log_loss, 4),
        "confidence": outlook.get("confidence"),
        "ledger_direction_hits": ledger_hits,
        "driver_ledgers": sorted({d.get("ledger") for d in (outlook.get("drivers") or []) if d.get("ledger")}),
        "noise_floor": floor,
        "outlook_prompt_version": outlook.get("outlook_prompt_version"),
        "outlook_model": outlook.get("outlook_model"),
        "lessons_version": outlook.get("lessons_version"),
    }


def _origin(iso2: str, run_date: dt.date) -> dict[str, Any] | None:
    """The snapshot of the forecast's own week, or None if that week has none."""
    row = store.first_snapshot_on_or_after(iso2, run_date)
    return row if row and row["run_date"] == run_date else None


def _scorer(row: dict[str, Any]) -> str | None:
    """The scorer tag (model and effort) a snapshot row was scored by."""
    from backend.llm import combine
    return combine.scorer_tag(row)


def same_instrument(origin: dict[str, Any], realized: dict[str, Any]) -> bool:
    """True when two snapshots were scored by one scorer model, `prompt_version` and `data_version`.

    A grade across any of them measures the instrument's step, not the country's, and is tagged `-instrument`.

    Args:
        origin: The forecast week's snapshot row, with its stamps.
        realized: The realization's snapshot row, with its stamps.

    Returns:
        Whether all three stamps agree.
    """
    return (_scorer(origin) == _scorer(realized)
            and origin.get("prompt_version") == realized.get("prompt_version")
            and origin.get("data_version") == realized.get("data_version"))


def instrument_offset(iso2: str, run_date: dt.date) -> dict[str, Any] | None:
    """Return the measured step at a scorer switch for one stored week.

    Args:
        iso2: The country.
        run_date: The stored week that was re-scored.

    Returns:
        ``{"model", "variant", "score_12m"}`` from the newest `rescore` row, where
        `score_12m` is the re-score minus the stored score; None if not measured.
    """
    rows = store.read_diagnostics(kind=RESCORE_KIND, country_iso2=iso2, run_date=run_date)
    if not rows:
        return None
    p = rows[-1]["payload"] or {}
    d = p.get("diff") or {}
    return {"model": rows[-1]["model"], "variant": rows[-1]["variant"],
            "score_12m": (d.get("score_12m") or {}).get("delta")}


def _evaluate_rows(rows: Sequence[OutlookRow], *, noise: dict[str, Any], arm: str | None) -> dict[str, int]:
    """Grade and store every matured horizon of `rows`; return the counts by outcome."""
    counts = {"evaluated": 0, "late": 0, "instrument": 0, "pending": 0}
    for o in rows:
        iso2, run_date = o["country_iso2"], to_date(o["run_date"])
        origin = _origin(iso2, run_date)
        if not origin:
            continue
        for horizon in PRODUCTION_VARIANTS:
            m = matured(iso2, run_date, horizon)
            if not m:
                counts["pending"] += 1
                continue
            payload = evaluate_one(o, horizon, m["snapshot"], origin, noise=noise,
                                   days_late=m["days_late"], arm=arm)
            graded_variant = m["variant"]
            origin_scorer, realized_scorer = _scorer(origin), _scorer(m["snapshot"])
            payload["origin_scorer"], payload["realized_scorer"] = origin_scorer, realized_scorer
            payload["origin_prompt_version"] = origin.get("prompt_version")
            payload["realized_prompt_version"] = m["snapshot"].get("prompt_version")
            payload["origin_data_version"] = origin.get("data_version")
            payload["realized_data_version"] = m["snapshot"].get("data_version")
            if not same_instrument(origin, m["snapshot"]):
                graded_variant += INSTRUMENT_SUFFIX
                payload["instrument_offset"] = instrument_offset(iso2, run_date)
            variant = graded_variant if arm is None else f"{arm}|{graded_variant}"
            store.write_diagnostic(country_iso2=iso2, run_date=run_date, kind=EVAL_KIND,
                                   model=o.get("outlook_model") or "?", variant=variant, payload=payload)
            counts["evaluated"] += 1
            if graded_variant.endswith(INSTRUMENT_SUFFIX):
                counts["instrument"] += 1
            elif graded_variant.endswith(LATE_SUFFIX):
                counts["late"] += 1
    return counts


def run(run_date: dt.date | None = None) -> dict[str, Any]:
    """Grade every matured forecast, production and arms, then the watch list for `run_date`.

    Idempotent: the first matured snapshot is deterministic, so re-grading rewrites the same row.

    Args:
        run_date: The week whose watch-eval rows are written; None writes none.

    Returns:
        ``{"production", "arms", "watch_evals", "noise_floor"}``: the counts graded,
        late, across the scorer switch and pending, overall and per arm.
    """
    noise = noise_floor()
    production = _evaluate_rows(store.read_all_outlooks(), noise=noise, arm=None)
    arms: dict[str, dict[str, int]] = {}
    for d in store.read_diagnostics(kind=ARM_KIND):
        row = dict(d["payload"] or {})
        row["country_iso2"], row["run_date"] = d["country_iso2"], d["run_date"]
        c = _evaluate_rows([row], noise=noise, arm=d["variant"])
        slot = arms.setdefault(d["variant"], {"evaluated": 0, "late": 0, "instrument": 0, "pending": 0})
        for k, v in c.items():
            slot[k] += v
    watch_rows = 0
    if run_date:
        for entry in roster.COUNTRY_ROSTER:
            if store.read_watch_items(entry["iso2"]):
                watch_eval(entry["iso2"], run_date)
                watch_rows += 1
    out = {"production": production, "arms": arms, "watch_evals": watch_rows, "noise_floor": noise.get("floor_12m")}
    logger.info(f"[forecast-eval] production: {production['evaluated']} graded ({production['late']} late, "
                f"{production['instrument']} across the scorer switch), "
                f"{production['pending']} pending; arms: "
                + (", ".join(f"{k} {v['evaluated']} graded" for k, v in arms.items()) or "none")
                + f"; watch-eval rows {watch_rows}")
    return out


# --- the watch list's grade -------------------------------------------------


def watch_eval(iso2: str, run_date: dt.date) -> dict[str, Any]:
    """Grade and store one country's watch-list week as a `watch-eval` row.

    Args:
        iso2: The country.
        run_date: The week graded; the trailing window is the 84 days up to it.

    Returns:
        The stored payload: what resolved this week, the trailing-12-week counts and
        `precision_12w`, the median lead time, and the share of hits that had been shown.
    """
    items = store.read_watch_items(iso2)
    this_week = [i for i in items if i.get("resolved_run_date") == run_date]
    since = run_date - dt.timedelta(days=84)
    trailing = [i for i in items if i.get("resolved_run_date") and since < i["resolved_run_date"] <= run_date]
    terminal = ("happened", "did_not_happen", "expired", "superseded")

    def by_status(rows: Sequence[dict[str, Any]]) -> dict[str, int]:
        """How many of `rows` ended in each terminal status."""
        return {s: sum(1 for i in rows if i["status"] == s) for s in terminal}

    t = by_status(trailing)
    denom = t["happened"] + t["did_not_happen"] + t["expired"]
    happened = [i for i in trailing if i["status"] == "happened"]
    leads = [(i["resolved_run_date"] - i["first_seen_run_date"]).days for i in happened]
    payload = {
        "run_date": run_date.isoformat(),
        "resolved_this_week": by_status(this_week),
        "trailing_12w": t,
        "precision_12w": round(t["happened"] / denom, 3) if denom else None,
        "median_lead_days": statistics.median(leads) if leads else None,
        "happened_shown_share": _rate([i.get("ever_shown") for i in happened]) if happened else None,
        "open": sum(1 for i in items if i["status"] == "open"),
        "by_kind_open": {k: sum(1 for i in items if i["status"] == "open" and i["kind"] == k)
                         for k in outlook_instrument.WATCH_KINDS},
        "total": len(items),
    }
    store.write_diagnostic(country_iso2=iso2, run_date=run_date, kind=WATCH_EVAL_KIND, model="code", payload=payload)
    return payload


def _scorer_by_week() -> dict[str, dict[dt.date, str | None]]:
    """Every stored week's scorer tag, per country."""
    out: dict[str, dict[dt.date, str | None]] = {}
    for entry in roster.COUNTRY_ROSTER:
        for row in store.read_recent_snapshots(entry["iso2"], limit=1000):
            out.setdefault(entry["iso2"], {})[to_date(row["run_date"])] = _scorer(row)
    return out


def scorer_switches() -> list[dict[str, Any]]:
    """Return the dates the scorer changed, read from the stored weeks' stamps.

    Returns:
        ``[{"date", "from", "to", "countries"}]``, one per distinct change, by date.
    """
    found: dict[tuple[str, str | None, str | None], set[str]] = {}
    for iso2, weeks in _scorer_by_week().items():
        prev = None
        for when in sorted(weeks):
            tag = weeks[when]
            if prev is not None and tag != prev:
                found.setdefault((when.isoformat(), prev, tag), set()).add(iso2)
            prev = tag
    return [{"date": d, "from": a, "to": b, "countries": sorted(c)} for (d, a, b), c in sorted(found.items())]


def pending_across_switch(outlooks: Sequence[OutlookRow],
                          graded: set[tuple[str, dt.date, str]]) -> dict[str, Any]:
    """Return the pending horizons whose forecast week had another scorer than the latest week.

    They will grade as `-instrument`.

    Args:
        outlooks: The stored outlooks.
        graded: ``(iso2, run_date, horizon)`` of every horizon already graded.

    Returns:
        ``{"count", "items"}``, each item naming the forecast, the horizon and both scorers.
    """
    weeks = _scorer_by_week()
    items = []
    for o in outlooks:
        iso2, when = o["country_iso2"], to_date(o["run_date"])
        mine = weeks.get(iso2, {})
        if not mine:
            continue
        latest = mine[max(mine)]
        for h in PRODUCTION_VARIANTS:
            if (iso2, when, h) in graded:
                continue
            if mine.get(when) != latest:
                items.append({"iso2": iso2, "run_date": when.isoformat(), "horizon": h,
                              "origin_scorer": mine.get(when), "current_scorer": latest})
    return {"count": len(items), "items": items}

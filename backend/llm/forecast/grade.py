"""
The forecast ledger: what the outlook said, what happened, and what that says
about the instrument.

Runs at the end of every `etl` and standalone as `main.py forecast-report`.
Like the quality report it reads the record, never the run, so it works on a
week that finished hours ago and cannot be fooled by a variable the run was
holding.

**An evaluation is a measurement of the instrument, not a fact about the
country**, so it goes in `snapshot_diagnostic`:

- `kind='outlook-eval'`, `variant='4w'|'12w'`: a production forecast graded
  against the first snapshot on or after its horizon, at most seven days late.
- `variant='4w-late'|'12w-late'`: the same grade when the realization arrived
  eight to forty-five days late. Written so the plumbing can be exercised on a
  record with a skipped week in it, printed in its own table with the lag on
  every row, and excluded from the calibration memo, the API's track record
  and the training export. A 43-day move is not a 4-week outcome, and nothing
  downstream may learn as if it were.
- `variant='<arm>|4w'` and so on: the diagnostic prompt variants, graded the
  same way, printed side by side with production, promoted by nobody.
- `kind='watch-eval'`: the watch list's own week, per country.
- `kind='repeat'`: the scoring instrument's repeat runs, the noise floor every
  direction call is judged against.

**The calibration memo** (`write_lessons`) is computed, not opined: plain
sentences with numbers from the systematic-errors block, under 1,200
characters, stored as an `llm_artifact` of kind `lessons` keyed by its own
hash. The outlook reads the newest one. The memo changes only when a new
evaluation has matured, so most weeks the hash, and the row's
`lessons_version`, stays put.
"""

from __future__ import annotations

import datetime as dt
import math
import statistics
from typing import Any, Dict, List, Optional, Sequence

from backend.data_upsert import store
from backend.llm.forecast.noise import LEDGERS, S, noise_floor
from backend.util.dates import to_date
from backend.llm.outlook import instrument as outlook_instrument
from backend.llm.outlook.validate import band_of
from backend.util import roster

__all__ = [
    "EVAL_KIND", "ARM_KIND", "WATCH_EVAL_KIND", "PRODUCTION_VARIANTS",
    "matured", "evaluate_one", "run", "watch_eval",
]


EVAL_KIND = "outlook-eval"
ARM_KIND = "outlook-arm"
WATCH_EVAL_KIND = "watch-eval"
PRODUCTION_VARIANTS = tuple(S["horizons_days"])            # ("4w", "12w")
LATE_SUFFIX = "-late"
#: A grade whose forecast and realization were scored by different scorers
#: (model and effort): the change it measures includes the switch, not only
#: the country. Excluded everywhere a `-late` row is (every reader matches
#: the bare horizon exactly), listed with the measured offset from the step 6
#: re-score (`snapshot_diagnostic` kind `rescore`).
INSTRUMENT_SUFFIX = "-instrument"
RESCORE_KIND = "rescore"


def _rate(flags: Sequence[Any]) -> Optional[float]:
    vals = [bool(f) for f in flags if f is not None]
    return round(sum(vals) / len(vals), 3) if vals else None


# --- maturity and grading ---------------------------------------------------


def matured(iso2: str, run_date: dt.date, horizon: str) -> Optional[Dict[str, Any]]:
    """The snapshot a forecast is graded against, or None when none qualifies.

    Returns ``{"variant", "snapshot", "days_late", "target"}``: the bare
    horizon when the realization is at most `maturity_tolerance_days` late, the
    `-late` variant up to `late_tolerance_days`, None beyond that or when no
    snapshot exists yet.
    """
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


def _direction(change: Optional[float], floor: Optional[float]) -> Optional[str]:
    if change is None:
        return None
    if abs(change) <= (floor or 0):
        return "flat"
    return "up" if change > 0 else "down"


def evaluate_one(
    outlook: Dict[str, Any], horizon: str, realized: Dict[str, Any], origin: Dict[str, Any], *,
    noise: Dict[str, Any], days_late: int, arm: Optional[str] = None,
) -> Dict[str, Any]:
    """Grade one horizon of one forecast against the realized snapshot.

    All formulas, so the doc can quote them:
      change        = realized.score_12m - origin.score_12m
      realized dir  = flat if |change| <= floor else up/down
      range_hit     = low <= realized <= high
      direction_hit = forecast direction == realized direction
      within_noise  = direction_hit or |change| <= floor
      abs_error     = |realized - (low + high) / 2|
      brier         = sum over bands of (p_band - 1[realized band])^2
      log_loss      = -ln(max(p[realized band], 1e-3))
    """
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


def _origin(iso2: str, run_date: dt.date) -> Optional[Dict[str, Any]]:
    row = store.first_snapshot_on_or_after(iso2, run_date)
    return row if row and row["run_date"] == run_date else None


def _scorer(row: Dict[str, Any]) -> Optional[str]:
    from backend.llm import combine
    return combine.scorer_tag(row)


def instrument_offset(iso2: str, run_date: dt.date) -> Optional[Dict[str, Any]]:
    """The measured step at the switch for one stored week: the re-score's
    `score_12m` minus the stored one (step 6, Part 2f), or None if not measured."""
    rows = store.read_diagnostics(kind=RESCORE_KIND, country_iso2=iso2, run_date=run_date)
    if not rows:
        return None
    p = rows[-1]["payload"] or {}
    d = p.get("diff") or {}
    return {"model": rows[-1]["model"], "variant": rows[-1]["variant"],
            "score_12m": (d.get("score_12m") or {}).get("delta")}


def _evaluate_rows(rows: Sequence[Dict[str, Any]], *, noise: Dict[str, Any], arm: Optional[str]) -> Dict[str, int]:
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
            if origin_scorer != realized_scorer:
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


def run(run_date: Optional[dt.date] = None) -> Dict[str, Any]:
    """Grade every forecast whose horizon has matured, production and arms,
    then write each country's watch-eval for `run_date`. Idempotent: the first
    matured snapshot is deterministic, so re-grading rewrites the same row."""
    noise = noise_floor()
    production = _evaluate_rows(store.read_all_outlooks(), noise=noise, arm=None)
    arms: Dict[str, Dict[str, int]] = {}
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
    print(f"[forecast-eval] production: {production['evaluated']} graded ({production['late']} late, "
          f"{production['instrument']} across the scorer switch), "
          f"{production['pending']} pending; arms: "
          + (", ".join(f"{k} {v['evaluated']} graded" for k, v in arms.items()) or "none")
          + f"; watch-eval rows {watch_rows}")
    return out


# --- the watch list's grade -------------------------------------------------


def watch_eval(iso2: str, run_date: dt.date) -> Dict[str, Any]:
    """One country's watch-list week: what resolved, the trailing precision,
    the lead time, and whether what happened had been shown."""
    items = store.read_watch_items(iso2)
    this_week = [i for i in items if i.get("resolved_run_date") == run_date]
    since = run_date - dt.timedelta(days=84)
    trailing = [i for i in items if i.get("resolved_run_date") and since < i["resolved_run_date"] <= run_date]
    terminal = ("happened", "did_not_happen", "expired", "superseded")

    def by_status(rows: Sequence[Dict[str, Any]]) -> Dict[str, int]:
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


def _scorer_by_week() -> Dict[str, Dict[dt.date, Optional[str]]]:
    """Every stored week's scorer tag, per country."""
    out: Dict[str, Dict[dt.date, Optional[str]]] = {}
    for entry in roster.COUNTRY_ROSTER:
        for row in store.read_recent_snapshots(entry["iso2"], limit=1000):
            out.setdefault(entry["iso2"], {})[to_date(row["run_date"])] = _scorer(row)
    return out


def scorer_switches() -> List[Dict[str, Any]]:
    """The dates the scorer changed, from the stamps: ``[{date, from, to, countries}]``."""
    found: Dict[tuple, set] = {}
    for iso2, weeks in _scorer_by_week().items():
        prev = None
        for when in sorted(weeks):
            tag = weeks[when]
            if prev is not None and tag != prev:
                found.setdefault((when.isoformat(), prev, tag), set()).add(iso2)
            prev = tag
    return [{"date": d, "from": a, "to": b, "countries": sorted(c)} for (d, a, b), c in sorted(found.items())]


def pending_across_switch(outlooks: Sequence[Dict[str, Any]], graded: set) -> Dict[str, Any]:
    """Pending production horizons whose forecast week was scored by another
    scorer than the country's latest week: they will grade as `-instrument`."""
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

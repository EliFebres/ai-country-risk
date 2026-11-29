"""
The scoring instrument's noise floor: the repeat runs every direction call is
judged against, loaded from the stored measurements as `repeat` rows and read
back as one floor.
"""

from __future__ import annotations

import datetime as dt
import json
import pathlib
import statistics
from typing import Any, Dict, List, Optional

from backend.data_upsert import store
from backend.llm.outlook import instrument as outlook_instrument
from backend.util import paths

__all__ = [
    "REPEAT_KIND", "load_step5e_repeats", "noise_floor",
]


S = outlook_instrument.OUTLOOK_SCORING
REPEAT_KIND = "repeat"
LEDGERS = ("friction", "order", "information", "edge")
#: Where the step 5e repeat rows came from (a label: those merges were gpt-4o's).
REPEAT_SOURCE_MODEL = "gpt-4o-2024-08-06"
MERGES_DIR = paths.BACKEND_DIR / "benchmark" / "fixtures" / "step5e" / "merges"
#: The gpt-6-luna noise floor's source: step 6's five production-mode merges
#: per country on the same six frozen payloads (Part 2a), stored beside the
#: gpt-4o rows as `repeat` rows with model gpt-6-luna. `noise_floor()` reads
#: the rows of the scorer in force.
LUNA_REPEAT_MODEL = "gpt-6-luna"
LUNA_MERGES_DIR = paths.BACKEND_DIR / "benchmark" / "fixtures" / "step6" / "scorer_low" / "merges"


def _d(value: Any) -> Optional[dt.date]:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if isinstance(value, str) and len(value) >= 10:
        try:
            return dt.date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


# --- the noise floor --------------------------------------------------------


def load_step5e_repeats(merges_dir: pathlib.Path = MERGES_DIR, arm: str = "new_masked", *,
                        model: str = REPEAT_SOURCE_MODEL, variant: Optional[str] = None,
                        payloads_dir: Optional[pathlib.Path] = None) -> int:
    """Write a measurement's masked merges as `repeat` rows, one per country.

    The measurement session left them in files; the ledger needs them as rows
    so the floor is a query. Idempotent. Returns how many repeat rows exist
    afterwards. The defaults are step 5e's gpt-4o merges; step 6 passes its
    gpt-6-luna merges with `model`, `variant` and the step 5e `payloads_dir`
    (the payloads are the same frozen six).
    """
    payloads_dir = payloads_dir or merges_dir.parent
    for path in sorted(merges_dir.glob(f"{arm}_*.jsonl")):
        iso2 = path.stem.split("_")[-1].upper()
        lines = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
        scorings = [l.get("scoring") or {} for l in lines if l.get("scoring")]
        if not scorings:
            continue
        s12 = [s["score_12m"] for s in scorings]
        s3 = [s["score_3m"] for s in scorings]
        ledgers = {led: [(s.get("ledger_ints") or {}).get(led) for s in scorings] for led in LEDGERS}
        payload_path = payloads_dir / f"payload_{iso2}.json"
        as_of = None
        if payload_path.exists():
            try:
                frozen = json.loads(payload_path.read_text(encoding="utf-8"))
                as_of = _d((frozen.get("payload") or frozen).get("as_of")) or _d(frozen.get("as_of"))
            except (OSError, ValueError):
                as_of = None
        run_date = as_of or dt.date(2026, 11, 8)
        store.write_diagnostic(
            country_iso2=iso2, run_date=run_date, kind=REPEAT_KIND, model=model,
            variant=variant or f"step5e-{arm}",
            payload={
                "source": str(path.relative_to(paths.PROJECT_ROOT)).replace("\\", "/"),
                "n": len(scorings),
                "score_12m": s12, "score_3m": s3, "ledgers": ledgers,
                "spread_12m": max(s12) - min(s12),
                "sd_12m": round(statistics.pstdev(s12), 3) if len(s12) > 1 else 0.0,
                "prompt_version": lines[0].get("prompt_version"),
            },
        )
    return len(store.read_diagnostics(kind=REPEAT_KIND))


def noise_floor(model: Optional[str] = None) -> Dict[str, Any]:
    """The scoring instrument's repeat spread, from `repeat` rows.

    Floor = the median over repeat rows of (max - min) of `score_12m` across
    that row's runs; per ledger likewise. Reported as measured: the masked
    merges of step 5e were near-deterministic, so the floor is small, and a
    small floor is a fact about the scorer, not a parameter to tune.

    The rows are the scorer in force's (`model`, default the production
    scorer's); a scorer with no repeat rows yet falls back to every row, and
    the source says so.
    """
    from backend.llm import client
    model = model or client.spec_for("scorer").model
    every = store.read_diagnostics(kind=REPEAT_KIND)
    rows = [r for r in every if r["model"] == model] or every
    lo = S["noise_floor_min"]
    if not rows:
        return {"floor_12m": None, "floor_by_ledger": {}, "n_rows": 0,
                "floor_in_use": lo, "floor_by_ledger_in_use": {led: lo for led in LEDGERS},
                "floor_min": lo, "floor_reason": f"not yet measured; the minimum of {lo} point(s) is used",
                "source": "no repeat rows in snapshot_diagnostic", "phrase": "not yet measured"}
    spreads = []
    by_ledger: Dict[str, List[float]] = {led: [] for led in LEDGERS}
    for r in rows:
        p = r["payload"] or {}
        s12 = p.get("score_12m") or []
        if len(s12) >= 2:
            spreads.append(max(s12) - min(s12))
        for led in LEDGERS:
            vals = [v for v in (p.get("ledgers") or {}).get(led, []) if v is not None]
            if len(vals) >= 2:
                by_ledger[led].append(max(vals) - min(vals))
    floor = round(statistics.median(spreads), 2) if spreads else None
    floors = {led: (round(statistics.median(v), 2) if v else None) for led, v in by_ledger.items()}
    worst = max(spreads) if spreads else None
    in_use = max(floor if floor is not None else 0, lo)
    in_use_by_ledger = {led: max(v if v is not None else (floor or 0), lo) for led, v in floors.items()}
    reason = (f"measured {floor:g}, floored at {lo:g}: scores are integers, so a floor under {lo:g} "
              f"makes 'flat' reachable only by an exact repeat (step 7a)"
              if floor is not None and floor < lo else "as measured")
    return {
        # As measured, stored and reported as such; the ledger grades on
        # `floor_in_use` = max(measured, OUTLOOK_SCORING["noise_floor_min"]).
        "floor_12m": floor,
        "floor_by_ledger": floors,
        "floor_in_use": in_use,
        "floor_by_ledger_in_use": in_use_by_ledger,
        "floor_min": lo,
        "floor_reason": reason,
        "worst_spread_12m": worst,
        "n_rows": len(rows),
        "runs_per_row": sorted({(r["payload"] or {}).get("n") for r in rows}),
        "model": rows[0]["model"] if len({r["model"] for r in rows}) == 1 else "mixed",
        "source": f"{len(rows)} repeat rows ({', '.join(sorted({r['variant'] for r in rows}))}; "
                  f"{', '.join(sorted({r['model'] for r in rows}))})",
        "phrase": (f"a median absolute spread of {floor:g} points on score_12m across {len(rows)} "
                   f"countries run {max((r['payload'] or {}).get('n', 0) for r in rows)} times each "
                   f"(worst spread {worst:g})"
                   + (f"; direction is called beyond {in_use:g} point(s), the minimum floor" if in_use != floor else "")
                   if floor is not None else "not yet measured"),
    }

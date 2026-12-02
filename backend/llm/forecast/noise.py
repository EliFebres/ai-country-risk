"""The scoring instrument's noise floor, the base of the forecast ledger.

Repeat runs of the scorer are stored as `repeat` rows; `noise_floor` reads them
back as the floor every direction call in `grade` is judged against. A stored week
gets one by `seed_production_repeats`, run by hand:

    python -m backend.llm.forecast.noise repeat --date YYYY-MM-DD [--countries US,PT] [--cap 0.5]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import pathlib
import statistics
from collections.abc import Sequence
from typing import Any

from backend.data_upsert import store
from backend.llm.outlook import instrument as outlook_instrument
from backend.util import paths
from backend.util.dates import to_date

__all__ = [
    "REPEAT_KIND", "load_step5e_repeats", "noise_floor", "seed_production_repeats",
]

logger = logging.getLogger(__name__)
#: The variant of the repeat rows made on production's own stored weeks.
PRODUCTION_REPEAT_VARIANT = "production-repeat"


S = outlook_instrument.OUTLOOK_SCORING
REPEAT_KIND = "repeat"
LEDGERS = ("friction", "order", "information", "edge")
#: The model label on the gpt-4o repeat rows (a label only: nothing is called).
REPEAT_SOURCE_MODEL = "gpt-4o-2024-08-06"
MERGES_DIR = paths.BACKEND_DIR / "benchmark" / "fixtures" / "step5e" / "merges"
#: The gpt-6-luna repeat rows: five production-mode merges per country on the
#: same six frozen payloads. `noise_floor()` reads the rows of the scorer in force.
LUNA_REPEAT_MODEL = "gpt-6-luna"
LUNA_MERGES_DIR = paths.BACKEND_DIR / "benchmark" / "fixtures" / "step6" / "scorer_low" / "merges"


# --- the noise floor --------------------------------------------------------


def load_step5e_repeats(merges_dir: pathlib.Path = MERGES_DIR, arm: str = "new_masked", *,
                        model: str = REPEAT_SOURCE_MODEL, variant: str | None = None,
                        payloads_dir: pathlib.Path | None = None) -> int:
    """Write a measurement's masked merges as `repeat` rows, one per country.

    The merges live in files; the ledger needs them as rows so the floor is a
    query. Idempotent: rewriting a country's row replaces it.

    Args:
        merges_dir: The folder of `<arm>_<iso2>.jsonl` merge files.
        arm: The file prefix of the arm to load.
        model: The model the rows are stored under.
        variant: The rows' variant, default `step5e-<arm>`.
        payloads_dir: Where `payload_<ISO2>.json` gives each row's date, default the
            parent of `merges_dir`.

    Returns:
        How many repeat rows exist afterwards, of every model.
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
                as_of = to_date((frozen.get("payload") or frozen).get("as_of")) or to_date(frozen.get("as_of"))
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


def _repeat_payload(stored: dict[str, Any], again: dict[str, Any], *, source: str) -> dict[str, Any]:
    """The `repeat` row for a stored week and one more merge on the same payload."""
    runs = [stored, again]
    s12 = [r["score_12m"] for r in runs]
    return {
        "source": source,
        "n": len(runs),
        "score_12m": s12,
        "score_3m": [r["score_3m"] for r in runs],
        "ledgers": {led: [(r.get("ledger_ints") or {}).get(led) for r in runs] for led in LEDGERS},
        "spread_12m": max(s12) - min(s12),
        "sd_12m": round(statistics.pstdev(s12), 3),
        "prompt_version": again.get("prompt_version"),
        "data_version": again.get("data_version"),
    }


def seed_production_repeats(countries: Sequence[str], run_date: dt.date, *, cap_usd: float = 0.5,
                            variant: str = PRODUCTION_REPEAT_VARIANT) -> list[dict[str, Any]]:
    """Make one more production-mode merge on each country's stored payload for `run_date`, as a `repeat` row.

    The payload is the exact bytes the week sent (`reconstruct.rebuild_payload`), the merge is the
    production vote with the production scorer, and the combine reads the week's own data half and
    history, so the two merges differ only by the scorer's own noise.

    Args:
        countries: ISO-2 codes with a snapshot on `run_date`.
        run_date: The stored week.
        cap_usd: Stop before a call that would pass this much metered spend.
        variant: The rows' variant.

    Returns:
        One ``{"iso2", "stored_12m", "repeat_12m", "spread_12m"}`` per country written.
    """
    from backend.llm import client, combine, instrument, reconstruct, scorer
    from backend.util import usage

    spec = client.spec_for("scorer")
    meter = usage.Meter()
    out = []
    for iso2 in countries:
        snapshot = store.read_snapshot(iso2, run_date)
        stored = ((snapshot or {}).get("manifest") or {}).get("scoring") or {}
        if not stored.get("questions"):
            raise ValueError(f"{iso2} has no scored snapshot on {run_date}")
        built = reconstruct.rebuild_payload(iso2, run_date, snapshot=snapshot)
        if not built.get("payload") or built["source"] != "stored":
            raise ValueError(f"{iso2} {run_date}: the payload is not the stored bytes ({built.get('source')})")
        calls: list[dict[str, Any]] = []

        def call(i: int) -> Any:
            """One production scorer call on the stored payload, metered against the cap."""
            meter.check(cap_usd)
            got = scorer.score_country(iso2=iso2, payload=built["payload"], article_ids=built["article_ids"],
                                       spec=spec, meter=meter, run_date=run_date,
                                       country_label=built["country_label"], masked=built["mode"] == "masked")
            calls.append(got)
            return got

        result = combine.run_scoring(call)
        data = {"data_scores": stored.get("data_scores") or {}, "indicators": stored.get("indicators") or {},
                "unscored": stored.get("unscored_indicators") or [],
                "n_by_ledger": stored.get("n_indicators_by_ledger") or {}}
        history = store.read_recent_snapshots(iso2, before=run_date, limit=instrument.SCORING["carry_forward_runs"])
        again = combine.combine(answer=result["answer"], data=data, article_ids=built["article_ids"],
                                run_date=run_date, history=history,
                                validation={"violations": [v for c in calls for v in c["violations"]],
                                            "counts": {}})
        payload = _repeat_payload(stored, again, source=f"risk_snapshot {run_date} and one more merge")
        payload["merge"] = result["merge"]
        store.write_diagnostic(country_iso2=iso2, run_date=run_date, kind=REPEAT_KIND, model=spec.model,
                               variant=variant, payload=payload)
        logger.info(f"[repeat] {iso2} {run_date}: stored {stored['score_12m']}, again {again['score_12m']}, "
                    f"spread {payload['spread_12m']}")
        out.append({"iso2": iso2, "stored_12m": stored["score_12m"], "repeat_12m": again["score_12m"],
                    "spread_12m": payload["spread_12m"]})
    logger.info(meter.summary())
    return out


def noise_floor(model: str | None = None) -> dict[str, Any]:
    """Return the scoring instrument's repeat spread, from the `repeat` rows.

    floor = median over rows of (max - min) of the row's `score_12m` runs; per ledger
    likewise. Reported as measured: a small floor is a fact about the scorer, not a knob.

    Args:
        model: Whose rows to read, default the production scorer's; a model with no
            repeat rows falls back to every row, and `source` says so.

    Returns:
        The measured floors, the floors in use (never under `noise_floor_min`), the
        reason, the source and a one-line `phrase` for the report.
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
    by_ledger: dict[str, list[float]] = {led: [] for led in LEDGERS}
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
        # Stored as measured; the ledger grades on `floor_in_use` = max(measured, noise_floor_min).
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


def main(argv: Sequence[str] | None = None) -> None:
    """Parse the command line and run `seed_production_repeats` on a stored week.

    Args:
        argv: The arguments after the module name; `sys.argv[1:]` when None.
    """
    from backend.util import db, env, log, roster

    log.configure()
    env.load()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("repeat", help="one more production merge per country on a stored week, as repeat rows")
    r.add_argument("--date", required=True, help="the stored week, YYYY-MM-DD")
    r.add_argument("--countries", default="", help="comma-separated ISO-2 codes, default the test set")
    r.add_argument("--cap", type=float, default=0.5, help="spend cap in USD")
    args = ap.parse_args(argv)
    db.announce()
    countries = [c.strip().upper() for c in args.countries.split(",") if c.strip()] or list(roster.TEST_SET)
    for row in seed_production_repeats(countries, dt.date.fromisoformat(args.date), cap_usd=args.cap):
        print(row)
    print(noise_floor()["phrase"])


if __name__ == "__main__":
    main()

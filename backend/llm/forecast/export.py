"""
The training export: one JSONL line per production-matured outlook and
horizon. Also the forecast ledger's own entry point.

    python -m backend.llm.forecast.export            # grade, then print the ledger
    python -m backend.llm.forecast.export --export   # the training set as it stands today
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
from typing import Optional

from backend.data_upsert import store
from backend.llm.forecast.grade import PRODUCTION_VARIANTS
from backend.util.dates import to_date
from backend.llm.forecast.report import _eval_rows, run_report
from backend.util import db, paths

__all__ = [
    "export", "run_export",
]


EXPORT_DIR = paths.DATA_DIR / "exports"


# --- the training export ----------------------------------------------------


def export(run_date: Optional[dt.date] = None, out_dir: pathlib.Path = EXPORT_DIR) -> pathlib.Path:
    """One JSONL line per production-matured outlook and horizon: the masked
    payload that was sent, the structured forecast, the realized outcome and
    the evaluation. Deletes nothing. Late rows are not in it."""
    today = run_date or dt.date.today()
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"outlook-{today.isoformat()}.jsonl"
    production = _eval_rows(lambda v: v in PRODUCTION_VARIANTS)
    n = 0
    with open(path, "w", encoding="utf-8") as fh:
        for e in production:
            o = store.read_outlook(e["country_iso2"], to_date(e["run_date"]))
            if not o:
                continue
            manifest = o.get("manifest") or {}
            line = {
                "iso2": e["country_iso2"], "run_date": to_date(o["run_date"]).isoformat(), "horizon": e["horizon"],
                "payload": manifest.get("payload"),
                "forecast": {k: o.get(k) for k in ("horizon_4w", "horizon_12w", "ledger_direction", "drivers",
                                                   "base_case", "upside_risk", "downside_risk", "headed_text",
                                                   "confidence", "key_uncertainties", "changes_since_last")},
                "realized": e["realized"],
                "evaluation": {k: e[k] for k in ("range_hit", "range_width", "direction_hit",
                                                  "direction_hit_within_noise", "abs_error_to_midpoint",
                                                  "brier", "log_loss", "ledger_direction_hits", "days_late")},
                "stamps": {k: o.get(k) for k in ("outlook_prompt_version", "outlook_model", "lessons_version",
                                                 "git_sha", "payload_fingerprint")},
            }
            fh.write(json.dumps(line, ensure_ascii=False, default=str) + "\n")
            n += 1
    print(f"[forecast-export] wrote {n} line(s) to {path}")
    return path


def run_export() -> pathlib.Path:
    """`main.py forecast-export`: the training set as it stands today."""
    db.announce()
    return export()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--export", action="store_true")
    args = ap.parse_args()
    run_export() if args.export else run_report()


if __name__ == "__main__":
    main()

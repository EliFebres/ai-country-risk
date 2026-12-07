"""The weekly canary: one frozen payload re-scored with the production scorer and held
against its stored reference, because the model has no dated snapshot and could change
under its id. Run near the end of the weekly run; a drift warns and never stops the run.

After a model switch, re-freeze the reference from the new model's `benchmark` report
(backend/benchmark/README.md), so the canary measures drift and not the migration.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import statistics as st
from pathlib import Path
from typing import Any

from backend.data_upsert import store
from backend.llm import combine, instrument, client, scorer
from backend.util import paths, usage
from backend.util.shapes import ScorerCall

__all__ = ["REFERENCES", "run_canary", "KIND"]

logger = logging.getLogger(__name__)

KIND = "canary"
#: Copies of the measurement files, in their measurement folders' layout.
_MEASUREMENTS = paths.PROJECT_ROOT / "backend" / "benchmark" / "fixtures"

#: Per production spec tag: the frozen payload, its reference merges, and the
#: tolerance in composite points. The tolerance is the worst `score_12m` SD
#: measured over five masked merges per country, rounded up (docs/scorer-checklist.md
#: for gpt-4o, docs/gpt-6-luna-evaluation.md for gpt-6-luna).
REFERENCES: dict[str, dict[str, Any]] = {
    "gpt-4o-2024-08-06": {
        "payload": _MEASUREMENTS / "step5e" / "payload_KW.json",
        "reference": _MEASUREMENTS / "step5e" / "reference_KW.json",
        "tolerance": 1,
    },
    "gpt-6-luna@none": {
        "payload": _MEASUREMENTS / "step5e" / "payload_KW.json",
        "reference": _MEASUREMENTS / "gpt6luna" / "none" / "reference_KW.json",
        "tolerance": 1,
    },
    # Production: frozen under the current prompt (the conflict and investability readings,
    # 2026-12-07) from the benchmark's five merges.
    "gpt-6-luna@low": {
        "payload": _MEASUREMENTS / "step5e" / "payload_KW.json",
        "reference": _MEASUREMENTS / "conflict" / "scorer_low" / "reference_KW.json",
        "tolerance": 1,
    },
}


def _load(path: Path) -> dict[str, Any]:
    """Return the JSON file at `path`."""
    return json.loads(path.read_text(encoding="utf-8"))


def run_canary(spec: client.ModelSpec, meter: usage.Meter, run_date: dt.date,
               *, write: bool = True) -> dict[str, Any]:
    """Re-score the reference payload under `spec` and compare with its record.

    Args:
        spec: The production scorer. Its tag picks the reference.
        meter: The run's meter; the canary's calls ride on it.
        run_date: The week the row is written under.
        write: False keeps the result off the database (a dry run).

    Returns:
        ``{"status": ok | warn | no_reference | reference_prompt_mismatch |
        failed, "line": str, ...}``. `line` is what the run summary prints.

    Raises:
        RuntimeError: If the frozen payload no longer hashes to its recorded sha256.
    """
    entry = REFERENCES.get(spec.tag())
    if entry is None:
        return {"status": "no_reference", "line": f"[run] canary: no reference for {spec.tag()}; add one to canary.REFERENCES"}
    frozen, reference = _load(entry["payload"]), _load(entry["reference"])
    sent = scorer.sent_bytes(frozen["payload"])
    got_sha = scorer.sent_sha256(sent)
    if got_sha != frozen["payload_sha256"]:
        raise RuntimeError(f"the frozen payload has changed: {entry['payload']} hashes to {got_sha}, "
                           f"its record says {frozen['payload_sha256']}")
    iso2 = frozen["iso2"]
    row: dict[str, Any] = {
        "spec": spec.params(), "tag": spec.tag(), "iso2": iso2, "payload_sha256": frozen["payload_sha256"],
        "reference_file": str(entry["reference"].relative_to(paths.PROJECT_ROOT)),
        "reference_prompt_version": reference["prompt_version"], "prompt_version": instrument.PROMPT_VERSION,
        "reference_score_12m": reference["all_merges_score_12m"], "tolerance": entry["tolerance"],
    }
    if reference["prompt_version"] != instrument.PROMPT_VERSION:
        row["status"] = "reference_prompt_mismatch"
        row["line"] = (f"[run] canary {iso2}: reference was frozen under prompt "
                       f"{reference['prompt_version'][:12]}, the tree is {instrument.PROMPT_VERSION[:12]}; re-freeze it")
        _record(row, iso2, run_date, spec, meter, write)
        return row

    ids = [a["id"] for a in frozen["payload"]["articles"]]
    as_of = dt.date.fromisoformat(frozen["run_date"])
    spend_before, calls_before = meter.spend_usd, meter.calls
    calls = []

    def call(i: int) -> ScorerCall:
        """Make scorer call `i` on the frozen payload and keep its record for the row."""
        got = scorer.score_country(
            iso2=iso2, payload=frozen["payload"], article_ids=ids, spec=spec, meter=meter,
            run_date=as_of, country_label=instrument.MASKED_COUNTRY_LABEL, masked=True,
        )
        calls.append({"i": i, "failed": got["failed"], "answer": got["answer"], "violations": got["violations"],
                      "counts": got["counts"], "meta": got["meta"]})
        return got

    try:
        result = combine.run_scoring(call)
        scoring = combine.combine(answer=result["answer"], data=frozen["data"], article_ids=ids,
                                  run_date=as_of, history=None)
    except Exception as exc:
        row.update(status="failed", error=str(exc)[:300], calls=calls,
                   line=f"[run] canary {iso2}: FAILED {str(exc)[:100]}")
        _record(row, iso2, run_date, spec, meter, write)
        return row

    ref_median = st.median(reference["all_merges_score_12m"])
    diff = scoring["score_12m"] - ref_median
    ref_levels = {q: reference["answer"]["questions"][q]["level"] for q in instrument.QUESTION_IDS}
    now_levels = {q: scoring["questions"][q]["level"] for q in instrument.QUESTION_IDS}
    row.update({
        "status": "warn" if abs(diff) > entry["tolerance"] else "ok",
        "score_12m": scoring["score_12m"], "score_3m": scoring["score_3m"], "ledger_ints": scoring["ledger_ints"],
        "reference_median": ref_median, "diff": diff, "k": result["merge"]["k"], "extended": result["merge"]["extended"],
        "questions_differing": [q for q in instrument.QUESTION_IDS if now_levels[q] != ref_levels[q]],
        "levels": now_levels, "reference_levels": ref_levels, "calls": calls,
        "response_models": sorted({str(c["meta"].get("response_model")) for c in calls}),
        "fingerprints": sorted({str(c["meta"].get("system_fingerprint")) for c in calls}),
        "spend_usd": round(meter.spend_usd - spend_before, 4), "calls_made": meter.calls - calls_before,
    })
    row["line"] = (f"[run] canary {iso2}: 12m {scoring['score_12m']} vs reference {ref_median:g} "
                   f"(diff {diff:+g}, tolerance {entry['tolerance']}, {len(row['questions_differing'])} q differ, "
                   f"k={result['merge']['k']}) {'WARN: the model may have changed under its id' if row['status'] == 'warn' else 'ok'}")
    _record(row, iso2, run_date, spec, meter, write)
    return row


def _record(row: dict[str, Any], iso2: str, run_date: dt.date, spec: client.ModelSpec,
            meter: usage.Meter, write: bool) -> None:
    """Log the row's line and, unless a dry run, write it as a diagnostic and a ledger row."""
    logger.info(row["line"])
    if not write:
        return
    try:
        store.write_diagnostic(country_iso2=iso2, run_date=run_date, kind=KIND, model=spec.model,
                               variant=spec.tag(), payload={k: v for k, v in row.items() if k != "line"})
        store.write_ledger(job_type=KIND, run_date=run_date, status=row["status"], country_iso2=iso2,
                           finished_at=dt.datetime.now(dt.timezone.utc), spend_usd=row.get("spend_usd", 0.0),
                           detail={"diff": row.get("diff"), "tolerance": row.get("tolerance")})
    except Exception as exc:
        logger.warning(f"[run] canary {iso2}: not recorded: {exc}")

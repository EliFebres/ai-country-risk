"""
The weekly canary: one frozen payload re-scored with the production scorer and
held against its stored reference.

The scoring model has no dated snapshot (gpt-6-luna publishes none, and the
API reports no system fingerprint for it), so the same id can change
underneath the series without a stamp moving. Each weekly run therefore
re-scores one payload whose answer is already on record, with the production
settings, and compares the merged `score_12m` with the reference merges. A
difference beyond the instrument's measured repeat spread is a warning in the
run summary and a row in `snapshot_diagnostic` (kind `canary`); it never stops
the run, because a drifted model is a fact to record, not a reason to skip the
week.

The reference belongs to the instrument: after a model switch, re-freeze it
from the new model's `benchmark` report (backend/benchmark/README.md) so the
canary measures drift of the live model and not the migration delta.
"""

from __future__ import annotations

import datetime as dt
import json
import statistics as st
from pathlib import Path
from typing import Any, Dict, Optional

from backend.data_upsert import store
from backend.llm import combine, constants as ai_constants, langchain_llm
from backend.llm import scoring as scoring_rule
from backend.util import paths, usage

__all__ = ["REFERENCES", "run_canary", "KIND"]

KIND = "canary"
#: Copies of the measurement files, in their measurement folders' layout.
_MEASUREMENTS = paths.PROJECT_ROOT / "backend" / "benchmark" / "fixtures"

#: Per production spec tag: the frozen payload, its reference merges, and the
#: tolerance in composite points. The tolerance is the worst `score_12m` SD
#: measured over five masked merges per country, rounded up: 0.71 for gpt-4o
#: (docs/scorer-checklist.md step 5e) and the gpt-6-luna value from
#: docs/gpt-6-luna-evaluation.md.
REFERENCES: Dict[str, Dict[str, Any]] = {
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
    # Production from 2026-11-28: re-frozen under the promoted prompt
    # (f51cb7e7) from step 6's five merges (KW 40 on all five).
    "gpt-6-luna@low": {
        "payload": _MEASUREMENTS / "step5e" / "payload_KW.json",
        "reference": _MEASUREMENTS / "step6" / "scorer_low" / "reference_KW.json",
        "tolerance": 1,
    },
}


def _load(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def run_canary(spec: langchain_llm.ModelSpec, meter: usage.Meter, run_date: dt.date,
               *, write: bool = True) -> Dict[str, Any]:
    """Re-score the reference payload under `spec` and compare with its record.

    Args:
        spec: The production scorer. Its tag picks the reference.
        meter: The run's meter; the canary's calls ride on it.
        run_date: The week the row is written under.
        write: False keeps the result off the database (a dry run).

    Returns:
        ``{"status": ok | warn | no_reference | reference_prompt_mismatch |
        failed, "line": str, ...}``. `line` is what the run summary prints.
    """
    entry = REFERENCES.get(spec.tag())
    if entry is None:
        return {"status": "no_reference", "line": f"[run] canary: no reference for {spec.tag()}; add one to canary.REFERENCES"}
    frozen, reference = _load(entry["payload"]), _load(entry["reference"])
    sent = langchain_llm.sent_bytes(frozen["payload"])
    assert langchain_llm.sent_sha256(sent) == frozen["payload_sha256"], "the frozen payload has changed"
    iso2 = frozen["iso2"]
    row: Dict[str, Any] = {
        "spec": spec.params(), "tag": spec.tag(), "iso2": iso2, "payload_sha256": frozen["payload_sha256"],
        "reference_file": str(entry["reference"].relative_to(paths.PROJECT_ROOT)),
        "reference_prompt_version": reference["prompt_version"], "prompt_version": ai_constants.PROMPT_VERSION,
        "reference_score_12m": reference["all_merges_score_12m"], "tolerance": entry["tolerance"],
    }
    if reference["prompt_version"] != ai_constants.PROMPT_VERSION:
        row["status"] = "reference_prompt_mismatch"
        row["line"] = (f"[run] canary {iso2}: reference was frozen under prompt "
                       f"{reference['prompt_version'][:12]}, the tree is {ai_constants.PROMPT_VERSION[:12]}; re-freeze it")
        _record(row, iso2, run_date, spec, meter, write)
        return row

    ids = [a["id"] for a in frozen["payload"]["articles"]]
    as_of = dt.date.fromisoformat(frozen["run_date"])
    spend_before, calls_before = meter.spend_usd, meter.calls
    calls = []

    def call(i: int) -> Dict[str, Any]:
        got = langchain_llm.score_country(
            iso2=iso2, payload=frozen["payload"], article_ids=ids, spec=spec, meter=meter,
            run_date=as_of, country_label=ai_constants.MASKED_COUNTRY_LABEL, masked=True,
        )
        calls.append({"i": i, "failed": got["failed"], "answer": got["answer"], "violations": got["violations"],
                      "counts": got["counts"], "meta": got["meta"]})
        return got

    try:
        result = scoring_rule.run_scoring(call)
        scoring = combine.combine(answer=result["answer"], data=frozen["data"], article_ids=ids,
                                  run_date=as_of, history=None)
    except Exception as exc:
        row.update(status="failed", error=str(exc)[:300], calls=calls,
                   line=f"[run] canary {iso2}: FAILED {str(exc)[:100]}")
        _record(row, iso2, run_date, spec, meter, write)
        return row

    ref_median = st.median(reference["all_merges_score_12m"])
    diff = scoring["score_12m"] - ref_median
    ref_levels = {q: reference["answer"]["questions"][q]["level"] for q in ai_constants.QUESTION_IDS}
    now_levels = {q: scoring["questions"][q]["level"] for q in ai_constants.QUESTION_IDS}
    row.update({
        "status": "warn" if abs(diff) > entry["tolerance"] else "ok",
        "score_12m": scoring["score_12m"], "score_3m": scoring["score_3m"], "ledger_ints": scoring["ledger_ints"],
        "reference_median": ref_median, "diff": diff, "k": result["merge"]["k"], "extended": result["merge"]["extended"],
        "questions_differing": [q for q in ai_constants.QUESTION_IDS if now_levels[q] != ref_levels[q]],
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


def _record(row: Dict[str, Any], iso2: str, run_date: dt.date, spec: langchain_llm.ModelSpec,
            meter: usage.Meter, write: bool) -> None:
    print(row["line"])
    if not write:
        return
    try:
        store.write_diagnostic(country_iso2=iso2, run_date=run_date, kind=KIND, model=spec.model,
                               variant=spec.tag(), payload={k: v for k, v in row.items() if k != "line"})
        store.write_ledger(job_type=KIND, run_date=run_date, status=row["status"], country_iso2=iso2,
                           finished_at=dt.datetime.now(dt.timezone.utc), spend_usd=row.get("spend_usd", 0.0),
                           detail={"diff": row.get("diff"), "tolerance": row.get("tolerance")})
    except Exception as exc:
        print(f"[run] canary {iso2}: not recorded: {exc}")

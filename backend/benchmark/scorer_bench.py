"""The scorer half of the benchmark: five production-mode merges per country (the
vote in `combine.run_scoring`, the masked label) on the six frozen masked payloads,
compared with the production scorer's stored references (gpt-6-luna@low).
"""

from __future__ import annotations

import datetime as dt
import json
import statistics as st
from collections import Counter
from pathlib import Path
from typing import Any

from backend.llm import combine, client, scorer
from backend.llm import instrument
from backend.util import usage
from backend.util.shapes import ModelAnswer, ScorerCall

FIXTURES = Path(__file__).resolve().parent / "fixtures"
#: The six frozen masked payloads.
PAYLOADS = FIXTURES / "step5e"
#: The production scorer's references, one merge per country with every merge's score_12m.
REFERENCES = FIXTURES / "conflict" / "scorer_low"

COUNTRIES = ("US", "PT", "KW", "HK", "TW", "RU")
MERGES = 5
WORST_SD_MAX = 1.0
QUOTE_RATE_MAX = 0.15


def load_payload(iso2: str) -> dict[str, Any]:
    """Load a frozen payload file, refused if its payload's bytes do not match its fingerprint.

    Args:
        iso2: One of ``COUNTRIES``.

    Returns:
        The file: ``payload``, ``payload_sha256``, ``run_date``, ``data``, ``country`` and the rest.

    Raises:
        RuntimeError: If the payload's sent bytes do not hash to ``payload_sha256``.
    """
    frozen = json.loads((PAYLOADS / f"payload_{iso2}.json").read_text(encoding="utf-8"))
    sent = scorer.sent_bytes(frozen["payload"])
    if scorer.sent_sha256(sent) != frozen["payload_sha256"]:
        raise RuntimeError(f"payload_{iso2}.json no longer matches its payload_sha256")
    return frozen


def load_reference(iso2: str) -> dict[str, Any]:
    """Load the production scorer's reference for one country.

    Args:
        iso2: One of ``COUNTRIES``.

    Returns:
        The ``reference_<iso2>.json`` file, with ``answer`` and ``all_merges_score_12m``.
    """
    return json.loads((REFERENCES / f"reference_{iso2}.json").read_text(encoding="utf-8"))


def _levels(answer: ModelAnswer) -> dict[str, int | None]:
    """Each question's level in an answer."""
    return {q: answer["questions"][q]["level"] for q in instrument.QUESTION_IDS}


def score_country(iso2: str, spec: client.ModelSpec, meter: usage.Meter, cap_usd: float) -> dict[str, Any]:
    """Run ``MERGES`` production-mode merges of one country's frozen payload.

    A merge whose calls fail is recorded as failed (production would leave the
    country unscored) and the next begins.

    Args:
        iso2: One of ``COUNTRIES``.
        spec: The candidate scorer spec.
        meter: The benchmark's meter.
        cap_usd: The spend cap, checked after every call.

    Returns:
        ``{"frozen", "merges", "calls", "cost_usd"}``: the payload file, each merge, each call, and the spend.

    Raises:
        usage.BudgetExhausted: If the spend goes over ``cap_usd``.
    """
    frozen = load_payload(iso2)
    payload = frozen["payload"]
    ids = [a["id"] for a in payload["articles"]]
    run_date = dt.date.fromisoformat(frozen["run_date"])
    spend_before = meter.spend_usd
    calls: list[dict[str, Any]] = []
    merges: list[dict[str, Any]] = []
    for m in range(MERGES):
        def call(i: int) -> ScorerCall:
            """One scorer call of this merge, recorded, with the cap checked after it."""
            got = scorer.score_country(
                iso2=iso2, payload=payload, article_ids=ids, spec=spec, meter=meter, run_date=run_date,
                country_label=instrument.MASKED_COUNTRY_LABEL, masked=True)
            calls.append({"merge": m, "i": i, "failed": got["failed"], "raw": got["raw"],
                          "counts": got["counts"], "meta": got["meta"]})
            meter.check(cap_usd)
            return got

        try:
            result = combine.run_scoring(call)
        except usage.BudgetExhausted:
            raise
        except RuntimeError as exc:
            merges.append({"merge": m, "failed": str(exc)[:300]})
            continue
        scoring = combine.combine(answer=result["answer"], data=frozen["data"], article_ids=ids,
                                  run_date=run_date, history=None)
        merges.append({"merge": m, "failed": None, "k": result["merge"]["k"],
                       "extended": result["merge"]["extended"], "tied": result["merge"].get("tied", []),
                       "votes": result["merge"]["votes"], "levels": _levels(result["answer"]),
                       "score_12m": scoring["score_12m"], "score_3m": scoring["score_3m"],
                       "ledger_ints": scoring["ledger_ints"], "answer": result["answer"], "scoring": scoring})
    return {"frozen": frozen, "merges": merges, "calls": calls,
            "cost_usd": round(meter.spend_usd - spend_before, 4)}


def compare_country(iso2: str, run: dict[str, Any], spec: client.ModelSpec) -> dict[str, Any]:
    """Compare one country's merges with its reference: score spread, per-question agreement, quote rule.

    Args:
        iso2: One of ``COUNTRIES``.
        run: What `score_country` returned.
        spec: The candidate scorer spec, stamped on the new reference.

    Returns:
        The comparison, with ``reference`` (the first good merge as a reference file) when any merge succeeded.
    """
    ref = load_reference(iso2)
    ref_levels = _levels(ref["answer"])
    ok = [m for m in run["merges"] if not m["failed"]]
    s12 = [m["score_12m"] for m in ok]
    questions = {}
    for q in instrument.QUESTION_IDS:
        levels = [m["levels"][q] for m in ok]
        modal = Counter(levels).most_common(1)[0][0] if levels else None
        questions[q] = {"reference": ref_levels[q], "modal": modal, "levels": levels,
                        "agrees": bool(levels) and modal == ref_levels[q],
                        "merges_agreeing": sum(1 for v in levels if v == ref_levels[q])}
    nonnull = sum(1 for c in run["calls"] for q in instrument.QUESTION_IDS
                  if ((c["raw"] or {}).get(q) or {}).get("level") is not None)
    quote_nulled = sum((c["counts"] or {}).get("levels_nulled_quote_not_found", 0) for c in run["calls"])
    ref_median = st.median(ref["all_merges_score_12m"])
    median = st.median(s12) if s12 else None
    out = {
        "merges": len(ok), "failed_merges": len(run["merges"]) - len(ok),
        "calls": len(run["calls"]), "failed_calls": sum(1 for c in run["calls"] if c["failed"]),
        "k": [m["k"] for m in ok], "score_12m": s12, "median_12m": median,
        "sd_12m": (round(st.stdev(s12), 3) if len(s12) > 1 else 0.0) if s12 else None,
        "reference_score_12m": ref["all_merges_score_12m"], "reference_median_12m": ref_median,
        "delta_12m": None if median is None else median - ref_median,
        "questions_agreeing": sum(1 for v in questions.values() if v["agrees"]),
        "questions_differing": sorted(q for q, v in questions.items() if not v["agrees"]),
        "questions": questions,
        "nonnull_raw_levels": nonnull, "quote_nulled": quote_nulled,
        "cost_usd": run["cost_usd"],
        "response_models": sorted({str((c["meta"] or {}).get("response_model")) for c in run["calls"]}),
    }
    if ok:
        out["reference"] = _reference(iso2, run, ok, spec)
    return out


def _reference(iso2: str, run: dict[str, Any], ok: list[dict[str, Any]], spec: client.ModelSpec) -> dict[str, Any]:
    """The first merge in the shape of a `reference_<iso2>.json`, so the
    canary can be re-frozen for this model from the report (see README)."""
    frozen, first = run["frozen"], ok[0]
    return {
        "iso2": iso2, "country": frozen["country"], "run_date": frozen["run_date"],
        "payload_file": f"backend/benchmark/fixtures/step5e/payload_{iso2}.json",
        "payload_sha256": frozen["payload_sha256"], "prompt_version": instrument.PRODUCTION.prompt_version,
        "instrument": instrument.PRODUCTION.name, "questions_version": instrument.QUESTIONS_VERSION,
        "scoring_model": spec.model, "params": spec.params(), "seed": spec.seed, "mode": "masked",
        "merge_rule": "3 unanimous, else plurality over 5, ties to 7 (combine.run_scoring)",
        "k": first["k"], "extended": first["extended"], "votes": first["votes"],
        "answer": first["answer"], "scoring": first["scoring"],
        "all_merges_score_12m": [m["score_12m"] for m in ok],
    }


def summarise(per_country: dict[str, dict[str, Any]], baseline: dict[str, Any]) -> dict[str, Any]:
    """Return the measures a switch is decided on, beside the production scorer's own numbers.

    Args:
        per_country: `compare_country` per ISO code.
        baseline: The baseline file's scorer half.

    Returns:
        Worst SD, face validity, quote rule, failures, agreement, deltas, cost, and ``pass`` for all of them.
    """
    sds = [v["sd_12m"] for v in per_country.values() if v["merges"] > 1]
    worst = max(sds) if sds else None
    scored = [c for c, v in per_country.items() if v["median_12m"] is not None]
    order = sorted(scored, key=lambda c: -per_country[c]["median_12m"])
    face = bool(order) and order[0] == "RU" and "PT" in order[-2:] and len(order) == len(per_country)
    nonnull = sum(v["nonnull_raw_levels"] for v in per_country.values())
    nulled = sum(v["quote_nulled"] for v in per_country.values())
    rate = round(nulled / nonnull, 3) if nonnull else None
    failed = sum(v["failed_calls"] for v in per_country.values())
    out = {
        "worst_sd": worst, "worst_sd_pass": worst is not None and worst <= WORST_SD_MAX,
        "face_validity": {"order": [[c, per_country[c]["median_12m"]] for c in order], "pass": face},
        "quote_rule": {"nonnull_raw_levels": nonnull, "quote_nulled": nulled, "rate": rate,
                       "pass": rate is not None and rate <= QUOTE_RATE_MAX},
        "failed_calls": failed, "calls": sum(v["calls"] for v in per_country.values()),
        "failed_merges": sum(v["failed_merges"] for v in per_country.values()),
        "questions_agreeing": {c: v["questions_agreeing"] for c, v in per_country.items()},
        "delta_12m": {c: v["delta_12m"] for c, v in per_country.items()},
        "cost_usd": round(sum(v["cost_usd"] for v in per_country.values()), 4),
        "baseline": baseline,
    }
    out["pass"] = (out["worst_sd_pass"] and face and out["quote_rule"]["pass"]
                   and failed == 0 and out["failed_merges"] == 0)
    return out


def run(spec: client.ModelSpec, meter: usage.Meter, cap_usd: float, baseline: dict[str, Any]) -> dict[str, Any]:
    """Run and compare every country, printing one line each, and summarise.

    Args:
        spec: The candidate scorer spec.
        meter: The benchmark's meter.
        cap_usd: The spend cap.
        baseline: The baseline file's scorer half.

    Returns:
        ``per_country`` and the `summarise` measures.

    Raises:
        usage.BudgetExhausted: If the spend goes over ``cap_usd``.
    """
    per_country = {}
    for iso2 in COUNTRIES:
        per_country[iso2] = compare_country(iso2, score_country(iso2, spec, meter, cap_usd), spec)
        v = per_country[iso2]
        print(f"[benchmark] scorer {iso2}: 12m {v['score_12m']} (reference median {v['reference_median_12m']:g}), "
              f"{v['questions_agreeing']}/{len(instrument.QUESTION_IDS)} questions agree, "
              f"{v['failed_calls']} failed call(s), ${v['cost_usd']:.4f}")
    return {"per_country": per_country, **summarise(per_country, baseline)}

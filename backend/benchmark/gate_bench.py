"""The gate half of the benchmark: `gate.classify` in the production input mode on the
60 hand-labelled articles (`fixtures/gate_articles.json`, truth re-read from the sheets
in `fixtures/labels/`), and on the 46 the prompt's worked examples (`gate.EXAMPLE_IDS`) leave out.
"""

from __future__ import annotations

import csv
import datetime as dt
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from backend.llm import client
from backend.llm import gate as gate_mod
from backend.util import roster, usage

FIXTURES = Path(__file__).resolve().parent / "fixtures"
ARTICLES = FIXTURES / "gate_articles.json"
LABELS = FIXTURES / "labels"
#: (The label sheet, the sealed key it was drawn with): v2 (b01-b30) and v3 (h01-h30).
SETS = (("blind-labels.csv", "blind-labels-key.json"), ("blind-labels-v3.csv", "blind-labels-v3-key.json"))

#: Tokens per gate call, for the projection: the prompt with its fourteen worked
#: examples is most of it, the article at most 1,500 characters.
EST_INPUT_TOKENS = 4200
EST_OUTPUT_TOKENS = 130


def binary(label: str) -> str:
    """Return a sheet label as the gate's binary label: the v2 sheet's `structural` and `incident` are both `relevant`.

    Args:
        label: The sheet's label.

    Returns:
        ``"irrelevant"`` or ``"relevant"``.
    """
    return "irrelevant" if label == "irrelevant" else "relevant"


def load_rows() -> list[dict[str, Any]]:
    """Load the 60 articles with their binary truth, checked against the sheets and sealed keys.

    Returns:
        The exported rows (``id``, ``iso2``, ``item``, ``truth``, ``content_sha256``).

    Raises:
        RuntimeError: If the export and the sheets name different articles, or an
            article's hash or truth differs from what was labelled.
    """
    rows = json.loads(ARTICLES.read_text(encoding="utf-8"))["rows"]
    truth: dict[str, str] = {}
    sealed: dict[str, str] = {}
    for sheet, key in SETS:
        with open(LABELS / sheet, encoding="utf-8-sig", newline="") as fh:
            truth.update({r["id"].strip(): binary(r["your_label"].strip()) for r in csv.DictReader(fh)})
        sealed.update({r["id"]: r["content_sha256"]
                       for r in json.loads((LABELS / key).read_text(encoding="utf-8"))["rows"]})
    if sorted(r["id"] for r in rows) != sorted(truth):
        raise RuntimeError("gate_articles.json and the label sheets name different articles")
    for r in rows:
        if r["content_sha256"] != sealed[r["id"]] or r["truth"] != truth[r["id"]]:
            raise RuntimeError(f"{r['id']}: the exported article is not the one Eli labelled")
    return rows


def classify_all(rows: Sequence[dict[str, Any]], spec: client.ModelSpec, meter: usage.Meter,
                 cap_usd: float, run_date: dt.date) -> dict[str, dict[str, Any]]:
    """Classify each article with one fresh call: `use_cache=False` neither reads nor writes the cache.

    Args:
        rows: From `load_rows`.
        spec: The candidate gate spec.
        meter: The benchmark's meter.
        cap_usd: The spend cap, checked after every article.
        run_date: The run date the gate is told.

    Returns:
        The gate's verdict per article id; ``{}`` for a failed call.

    Raises:
        usage.BudgetExhausted: If the spend goes over ``cap_usd``.
    """
    mode = gate_mod.DEFAULT_INPUT_MODE
    verdicts: dict[str, dict[str, Any]] = {}
    for r in rows:
        iso2 = r["iso2"]
        got = gate_mod.classify([r["item"]], roster.COUNTRY_NAME_BY_ISO2.get(iso2, iso2), iso2,
                                 spec=spec, input_mode=mode, run_date=run_date, meter=meter, use_cache=False)
        verdicts[r["id"]] = got.get(gate_mod.relevance_key(r["item"], iso2, mode)) or {}
        meter.check(cap_usd)
    return verdicts


def score(rows: Sequence[dict[str, Any]], verdicts: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Return agreement, and recall and precision on `relevant`.

    A failed call counts as `irrelevant`, which is what the pipeline does with it.

    Args:
        rows: The articles scored, with ``truth``.
        verdicts: From `classify_all`.

    Returns:
        ``n``, ``agree``, ``recall_relevant``, ``precision_relevant`` (None when undefined), the counts and failed calls.
    """
    agree = tp = fp = fn = 0
    for r in rows:
        said = (verdicts.get(r["id"]) or {}).get("label", "irrelevant")
        agree += said == r["truth"]
        tp += said == "relevant" and r["truth"] == "relevant"
        fp += said == "relevant" and r["truth"] == "irrelevant"
        fn += said == "irrelevant" and r["truth"] == "relevant"
    return {
        "n": len(rows), "agree": agree,
        "recall_relevant": tp / (tp + fn) if tp + fn else None,
        "precision_relevant": tp / (tp + fp) if tp + fp else None,
        "tp": tp, "fp": fp, "fn": fn,
        "failed_calls": sum(1 for r in rows if not verdicts.get(r["id"])),
    }


def summarise(rows: Sequence[dict[str, Any]], verdicts: dict[str, dict[str, Any]],
              baseline: dict[str, Any]) -> dict[str, Any]:
    """Score all 60 and the 46 non-examples, and judge them against the baseline.

    Args:
        rows: From `load_rows`.
        verdicts: From `classify_all`.
        baseline: The baseline file's gate half.

    Returns:
        Both scores, ``no_worse_than_baseline``, the verdicts as codes by id, and the disagreeing ids.
    """
    held = [r for r in rows if r["id"] not in gate_mod.EXAMPLE_IDS]
    every, rest = score(rows, verdicts), score(held, verdicts)
    base_all, base_rest = baseline["all"], baseline["not_examples"]
    no_worse = (every["agree"] >= base_all["agree"] and rest["agree"] >= base_rest["agree"]
                and (rest["recall_relevant"] or 0.0) >= base_rest["recall_relevant"] - 1e-9)
    return {
        "all": every, "not_examples": rest, "no_worse_than_baseline": no_worse, "baseline": baseline,
        "input_mode": gate_mod.DEFAULT_INPUT_MODE, "prompt_version": gate_mod.RELEVANCE_PROMPT_VERSION,
        # Codes and labels only: no title is ever printed or stored beside a label.
        "verdicts": {i: {k: v.get(k) for k in ("label", "exclusion", "test", "input_mode")}
                     for i, v in sorted(verdicts.items())},
        "disagreements": sorted(r["id"] for r in rows
                                if (verdicts.get(r["id"]) or {}).get("label", "irrelevant") != r["truth"]),
    }


def run(spec: client.ModelSpec, meter: usage.Meter, cap_usd: float, run_date: dt.date,
        baseline: dict[str, Any]) -> dict[str, Any]:
    """Classify the 60 articles, summarise, and print one line each for all 60 and the 46.

    Args:
        spec: The candidate gate spec.
        meter: The benchmark's meter.
        cap_usd: The spend cap.
        run_date: The run date the gate is told.
        baseline: The baseline file's gate half.

    Returns:
        The `summarise` result with ``cost_usd``.

    Raises:
        usage.BudgetExhausted: If the spend goes over ``cap_usd``.
    """
    rows = load_rows()
    spend_before = meter.spend_usd
    out = summarise(rows, classify_all(rows, spec, meter, cap_usd, run_date), baseline)
    out["cost_usd"] = round(meter.spend_usd - spend_before, 4)
    for name in ("all", "not_examples"):
        s = out[name]
        print(f"[benchmark] gate {name}: agree {s['agree']}/{s['n']}, recall {s['tp']}/{s['tp'] + s['fn']}, "
              f"failed {s['failed_calls']}")
    return out

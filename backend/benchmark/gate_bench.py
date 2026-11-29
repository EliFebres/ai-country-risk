"""The gate half of the benchmark.

`relevance.classify` in the production input mode on Eli's 60 labelled articles,
scored against his labels: agreement on all 60, and agreement and recall on the
46 the prompt's worked examples do not include (`relevance.EXAMPLE_IDS`; the
gate was shown the other 14's answers). What `gate_eval` did, at git tag
`v2-research-archive`.

The articles come from `fixtures/gate_articles.json`, exported once from the dev
database; the labels from the sheets in `fixtures/labels/`, so the truth is
re-read from what Eli wrote, not from the export.
"""

from __future__ import annotations

import csv
import datetime as dt
import json
from pathlib import Path
from typing import Any, Dict, List, Sequence

from backend.llm import langchain_llm, relevance
from backend.util import constants, usage

FIXTURES = Path(__file__).resolve().parent / "fixtures"
ARTICLES = FIXTURES / "gate_articles.json"
LABELS = FIXTURES / "labels"
#: (Eli's sheet, the sealed key it was drawn with): v2 (b01-b30) and v3 (h01-h30).
SETS = (("blind-labels.csv", "blind-labels-key.json"), ("blind-labels-v3.csv", "blind-labels-v3-key.json"))

#: Tokens per gate call, for the projection: the prompt with its fourteen worked
#: examples is most of it, the article at most 1,500 characters.
EST_INPUT_TOKENS = 4200
EST_OUTPUT_TOKENS = 130


def binary(label: str) -> str:
    """The v2 sheet's `structural` and `incident` are both `relevant`."""
    return "irrelevant" if label == "irrelevant" else "relevant"


def load_rows() -> List[Dict[str, Any]]:
    """The 60 articles with Eli's binary label, checked against the sheets and keys."""
    rows = json.loads(ARTICLES.read_text(encoding="utf-8"))["rows"]
    truth: Dict[str, str] = {}
    sealed: Dict[str, str] = {}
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


def classify_all(rows: Sequence[Dict[str, Any]], spec: langchain_llm.ModelSpec, meter: usage.Meter,
                 cap_usd: float, run_date: dt.date) -> Dict[str, Dict[str, Any]]:
    """One fresh call per article: `use_cache=False` neither reads nor writes the cache."""
    mode = relevance.DEFAULT_INPUT_MODE
    verdicts: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        iso2 = r["iso2"]
        got = relevance.classify([r["item"]], constants.COUNTRY_NAME_BY_ISO2.get(iso2, iso2), iso2,
                                 spec=spec, input_mode=mode, run_date=run_date, meter=meter, use_cache=False)
        verdicts[r["id"]] = got.get(relevance.relevance_key(r["item"], iso2, mode)) or {}
        meter.check(cap_usd)
    return verdicts


def score(rows: Sequence[Dict[str, Any]], verdicts: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """Agreement, and recall and precision on `relevant`. A failed call counts
    as `irrelevant`, which is what the pipeline does with it."""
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


def summarise(rows: Sequence[Dict[str, Any]], verdicts: Dict[str, Dict[str, Any]],
              baseline: Dict[str, Any]) -> Dict[str, Any]:
    held = [r for r in rows if r["id"] not in relevance.EXAMPLE_IDS]
    every, rest = score(rows, verdicts), score(held, verdicts)
    base_all, base_rest = baseline["all"], baseline["not_examples"]
    no_worse = (every["agree"] >= base_all["agree"] and rest["agree"] >= base_rest["agree"]
                and (rest["recall_relevant"] or 0.0) >= base_rest["recall_relevant"] - 1e-9)
    return {
        "all": every, "not_examples": rest, "no_worse_than_baseline": no_worse, "baseline": baseline,
        "input_mode": relevance.DEFAULT_INPUT_MODE, "prompt_version": relevance.RELEVANCE_PROMPT_VERSION,
        # Codes and labels only: no title is ever printed or stored beside a label.
        "verdicts": {i: {k: v.get(k) for k in ("label", "exclusion", "test", "input_mode")}
                     for i, v in sorted(verdicts.items())},
        "disagreements": sorted(r["id"] for r in rows
                                if (verdicts.get(r["id"]) or {}).get("label", "irrelevant") != r["truth"]),
    }


def run(spec: langchain_llm.ModelSpec, meter: usage.Meter, cap_usd: float, run_date: dt.date,
        baseline: Dict[str, Any]) -> Dict[str, Any]:
    rows = load_rows()
    spend_before = meter.spend_usd
    out = summarise(rows, classify_all(rows, spec, meter, cap_usd, run_date), baseline)
    out["cost_usd"] = round(meter.spend_usd - spend_before, 4)
    for name in ("all", "not_examples"):
        s = out[name]
        print(f"[benchmark] gate {name}: agree {s['agree']}/{s['n']}, recall {s['tp']}/{s['tp'] + s['fn']}, "
              f"failed {s['failed_calls']}")
    return out

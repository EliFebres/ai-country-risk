"""The relevance gate, from the side of selection, which reads its label.

The model answers codes (an exclusion and a test); the label is computed in
code. The stored step 6 run over Eli's 60 labelled articles pins what that
computation produced, so a change to the rule that moves agreement fails here.
"""

import csv

import pytest

import support
from backend.benchmark import gate_bench
from backend.llm import gate as gate_mod

GATE = support.FIXTURES / "step6" / "gate.json"
CELL = "gpt-6-luna@none:body"


@pytest.mark.parametrize("exclusion, test, label", [
    ("none", "T1", "relevant"),
    ("none", "T5", "relevant"),
    ("none", "none", "irrelevant"),        # nothing passed
    ("none", None, "irrelevant"),
    ("E1", "T1", "irrelevant"),            # an exclusion beats any test
    ("E8", "T3", "irrelevant"),
    (None, "T1", "irrelevant"),            # no exclusion code is not "none"
])
def test_an_article_is_relevant_only_when_nothing_excludes_it_and_a_test_passes(exclusion, test, label):
    assert gate_mod.label_of({"exclusion": exclusion, "test": test}) == label


def _eli_truth():
    """Eli's own labels, from the committed sheets, collapsed the way the gate is scored."""
    truth = {}
    for name in ("blind-labels.csv", "blind-labels-v3.csv"):
        with open(gate_bench.LABELS / name, encoding="utf-8-sig", newline="") as fh:
            for r in csv.DictReader(fh):
                truth[r["id"].strip()] = gate_bench.binary(r["your_label"].strip())
    return truth


def test_gate_labels_reproduce_eli_agreement():
    """The latest Luna gate run (step 6): 51 of 60, 38 of 46 outside the prompt's examples."""
    run = support.load_json(GATE)
    cell = run["cells"][CELL]
    truth = _eli_truth()

    # The rows the run scored are Eli's labels, unchanged.
    assert len(run["rows"]) == 60
    assert {r["id"]: r["truth"] for r in run["rows"]} == {i: truth[i] for i in (r["id"] for r in run["rows"])}

    # The label is the code's, recomputed from the model's stored codes.
    verdicts = {}
    for rid, v in cell["verdicts"].items():
        if v:
            assert gate_mod.label_of(v) == v["label"], rid
            verdicts[rid] = {**v, "label": gate_mod.label_of(v)}

    everything = gate_bench.score(run["rows"], verdicts)
    assert (everything["n"], everything["agree"]) == (60, 51)
    assert (everything["tp"], everything["fp"], everything["fn"]) == (38, 6, 3)
    assert everything == {**cell["score"]["all"], "failed_calls": everything["failed_calls"]}

    outside = [r for r in run["rows"] if r["id"] not in set(run["example_ids"])]
    rest = gate_bench.score(outside, verdicts)
    assert (rest["n"], rest["agree"]) == (46, 38)


@pytest.mark.parametrize("article, asked, read", [
    ({"title": "t", "text": "A body."}, "body", "body"),
    ({"title": "t", "text": "   "}, "body", "snippet"),                         # no body
    ({"title": "t", "text": "Cookies", "body_quality": "not_article"}, "body", "snippet"),
    ({"title": "t", "text": "A body."}, "snippet", "snippet"),
])
def test_the_gate_reads_the_body_when_there_is_one_and_the_snippet_otherwise(article, asked, read):
    assert gate_mod.effective_input_mode(article, asked) == read
    text = gate_mod.article_input_text({**article, "snippet": "THE SNIPPET", "source": "Outlet"}, asked)
    assert ("THE SNIPPET" in text) is (read == "snippet")


def test_body_mode_reads_the_first_1500_characters_of_the_body():
    article = {"title": "Head", "source": "Outlet", "text": "x" * 1500 + "TAIL"}
    text = gate_mod.article_input_text(article, "body")
    assert text.endswith("x" * 1500) and "TAIL" not in text
    assert gate_mod.DEFAULT_INPUT_MODE == "body"
    with pytest.raises(ValueError):
        gate_mod.effective_input_mode(article, "headline")

def test_the_exposure_cards_file_sits_beside_the_gate_and_loads_every_roster_country():
    """`gate.py` finds the cards beside itself at import; a move that leaves the
    JSON behind must fail here, not as an empty spillover test."""
    from pathlib import Path

    from backend.util import constants

    assert gate_mod.EXPOSURE_CARDS_PATH == Path(gate_mod.__file__).with_name("exposure_cards.json")
    assert gate_mod.EXPOSURE_CARDS_PATH.is_file()
    assert gate_mod.EXPOSURE_CARDS, "exposure_cards.json loaded no cards"
    missing = [c["iso2"] for c in constants.COUNTRY_ROSTER if not gate_mod.EXPOSURE_CARDS.get(c["iso2"])]
    assert not missing, missing

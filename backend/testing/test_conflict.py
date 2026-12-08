"""Conflict and investability: the two readings the scorer makes beside the sixteen questions.

Conflict adds points to `score_12m` by its size and by where it is fought; investability is a
badge that moves nothing. Both are held to a question's evidence rules, voted across the
calls and carried forward through a quiet week.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest

from backend.llm import combine, instrument, validate
from backend.news_fetching import retrieval

RUN = dt.date(2026, 12, 14)
TEXTS = {"a1": "Heavy fighting continued across the eastern front as both armies mobilised reserves.\n"
               "Foreign investors remain barred from selling local shares under the capital rules."}
DATA = {"data_scores": {"friction": 40.0, "order": 40.0, "information": 40.0, "edge": 40.0}}


#: The facts that put a conflict at each size, as the model would report them.
FACTS_FOR_SCALE: dict[Any, dict[str, Any]] = {
    None: {"party": None, "deaths": 0, "attacks": 0, "outage_days": 0, "outage_reach": None, "war": False},
    0: {"party": False, "deaths": 0, "attacks": 0, "outage_days": 0, "outage_reach": None, "war": False},
    1: {"party": True, "deaths": 1, "attacks": 1, "outage_days": 0, "outage_reach": None, "war": False},
    2: {"party": True, "deaths": 25, "attacks": 1, "outage_days": 0, "outage_reach": None, "war": False},
    3: {"party": True, "deaths": 25, "attacks": 1, "outage_days": 0, "outage_reach": None, "war": True},
}


def _conflict(scale: Any = None, theatre: Any = None, *, evidence: Any = ("a1",),
         quote: str = "Heavy fighting continued across the eastern front", **facts: Any) -> dict[str, Any]:
    """A raw conflict reading as the model writes it: the facts that give `scale`, with any of them overridden."""
    return {"evidence": list(evidence), "quote": quote, "note": "fighting", **FACTS_FOR_SCALE[scale], **facts,
            "theatre": theatre}


def _investability(status: Any = None, *, evidence: Any = ("a1",),
                   quote: str = "Foreign investors remain barred from selling local shares") -> dict[str, Any]:
    """A raw investability reading as the model writes it."""
    return {"evidence": list(evidence), "quote": quote, "note": "barred", "status": status}


def _raw(conflict: dict[str, Any] | None = None, investability: dict[str, Any] | None = None) -> dict[str, Any]:
    """A raw model answer with every question null and the two readings given."""
    return {
        **{qid: {"evidence": [], "quote": "", "note": "", "level": None} for qid in instrument.QUESTION_IDS},
        "conflict": conflict or _conflict(evidence=(), quote=""),
        "investability": investability or _investability(evidence=(), quote=""),
        "scheduled_events": [],
        "condition_flags": {f: False for f in instrument.CONDITION_FLAGS},
        "bullet_summary": "A summary.",
    }


def _checked(conflict: dict[str, Any] | None = None, investability: dict[str, Any] | None = None,
             **kw: Any) -> validate.ValidationResult:
    """The raw answer after validation against article a1."""
    return validate.validate(_raw(conflict, investability), article_ids=["a1"], run_date=RUN, texts=TEXTS, **kw)


def _answer(scale: Any = None, theatre: Any = None, status: Any = None) -> dict[str, Any]:
    """A validated answer carrying the given readings."""
    return _checked(_conflict(scale, theatre) if scale is not None else None,
                    _investability(status) if status is not None else None)["answer"]


def _scoring(answer: dict[str, Any], history: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """`combine.combine` on flat data scores of 40, so the composite is 40."""
    return combine.combine(answer=answer, data=DATA, article_ids=["a1"], run_date=RUN, history=history)


def _week(scoring: dict[str, Any], days_ago: int) -> dict[str, Any]:
    """A stored snapshot row holding `scoring`, as carry-forward reads it."""
    return {"run_date": RUN - dt.timedelta(days=days_ago), "scoring_model": "model-a",
            "manifest": {"scoring": scoring}}


# --- The point table -------------------------------------------------------------


@pytest.mark.parametrize("scale, theatre, points", [
    (1, "abroad", 5), (2, "abroad", 10), (3, "abroad", 15),
    (1, "home", 10), (2, "home", 20), (3, "home", 30),
    (0, None, 0), (None, None, 0), (3, None, 0), (0, "home", 0),
])
def test_a_conflict_adds_its_points_by_size_and_theatre(scale: Any, theatre: Any, points: int) -> None:
    assert instrument.conflict_points(scale, theatre) == points


def test_a_conflict_at_home_always_adds_more_than_the_same_conflict_abroad() -> None:
    for scale in (1, 2, 3):
        assert instrument.conflict_points(scale, "home") > instrument.conflict_points(scale, "abroad")
    assert instrument.conflict_points(3, "home") >= 20 and instrument.conflict_points(3, "abroad") < instrument.conflict_points(3, "home")


def test_the_points_are_added_after_the_composite_and_leave_the_ledgers_alone() -> None:
    peace, conflict = _scoring(_answer()), _scoring(_answer(3, "home"))
    assert peace["score_12m"] == 40 and peace["conflict"]["points"] == 0
    assert conflict["score_12m"] == 70 and conflict["conflict"]["points"] == 30 and conflict["conflict"]["score_before"] == 40
    assert conflict["conflict"]["name"] == "major" and conflict["conflict"]["theatre"] == "home"
    assert conflict["composite"] == peace["composite"] and conflict["ledger_ints"] == peace["ledger_ints"]
    assert conflict["score_3m"] == 70


def test_the_score_stops_at_100() -> None:
    answer = _answer(3, "home")
    scoring = combine.combine(answer=answer, data={"data_scores": {k: 90.0 for k in instrument.LEDGER_FIELDS}},
                              article_ids=["a1"], run_date=RUN, history=None)
    assert scoring["conflict"]["score_before"] == 90 and scoring["score_12m"] == 100 and scoring["score_3m"] == 100


def test_the_constants_and_the_version_cover_the_readings() -> None:
    assert instrument.SCORING["conflict_points"] == {"abroad": {"1": 5, "2": 10, "3": 15},
                                                "home": {"1": 10, "2": 20, "3": 30}}
    props = instrument.SCHEMA_TEMPLATE["schema"]["properties"]
    assert {"conflict", "investability"} <= set(props) and {"conflict", "investability"} <= set(
        instrument.SCHEMA_TEMPLATE["schema"]["required"])
    # The readings come after the questions and before the events: the model answers in schema order.
    keys = list(props)
    assert keys.index("E1") < keys.index("conflict") < keys.index("investability") < keys.index("scheduled_events")
    assert instrument.ADDON_PROMPT_BLOCK in instrument.CHECKLIST_PROMPT
    # The instrument that predates the readings asks for neither.
    assert "CONFLICT AND INVESTABILITY" not in instrument.CHECKLIST_PROMPT_PREVIOUS
    assert "conflict" not in instrument.PREVIOUS.schema()["schema"]["properties"]


# --- Validation ------------------------------------------------------------------


def test_a_reading_with_evidence_and_a_copied_quote_is_kept() -> None:
    got = _checked(_conflict(2, "home"), _investability("barred"))
    assert got.ok
    assert got["answer"]["conflict"]["scale"] == 2 and got["answer"]["conflict"]["theatre"] == "home"
    assert got["answer"]["investability"]["status"] == "barred"


@pytest.mark.parametrize("conflict, problem", [
    (_conflict(3, "home", evidence=()), "no evidence"),
    (_conflict(3, "home", evidence=("a9",)), "no evidence"),
    (_conflict(3, "home", quote="A full scale conflict is under way everywhere"), "quote not found"),
])
def test_a_conflict_without_support_is_nulled_and_counted(conflict: dict[str, Any], problem: str) -> None:
    got = _checked(conflict)
    assert got["answer"]["conflict"]["scale"] is None and got["answer"]["conflict"]["theatre"] is None
    assert got.counts["addons_nulled"] == 1
    assert [v["problem"] for v in got.violations if v["field"] == "conflict.scale"] == [problem]


def test_a_conflict_read_only_from_a_headline_is_nulled() -> None:
    got = _checked(_conflict(3, "home"), title_only=["a1"])
    assert got["answer"]["conflict"]["scale"] is None and got.counts["addons_nulled"] == 1


def test_a_conflict_with_a_size_and_no_theatre_is_read_as_abroad() -> None:
    """The size is evidence of a conflict; without a theatre it adds the smaller number."""
    got = _checked(_conflict(3, None))
    assert got["answer"]["conflict"] == {**got["answer"]["conflict"], "scale": 3, "theatre": "abroad"}
    assert [v["field"] for v in got.violations] == ["conflict.theatre"]


def test_no_conflict_has_no_theatre() -> None:
    got = _checked(_conflict(0, "home"))
    assert got["answer"]["conflict"]["scale"] == 0 and got["answer"]["conflict"]["theatre"] is None


def test_an_unknown_value_is_nulled() -> None:
    got = _checked(_conflict(3, "home", party="yes"), _investability("closed"))
    assert got["answer"]["conflict"]["scale"] is None and got["answer"]["investability"]["status"] is None
    assert {v["problem"] for v in got.violations} == {"not true, false or null", "unknown status"}


def test_an_answer_without_the_readings_is_a_violation_only_when_they_were_asked() -> None:
    raw = _raw()
    del raw["conflict"], raw["investability"]
    asked = validate.validate(raw, article_ids=["a1"], run_date=RUN, texts=TEXTS)
    assert {v["field"] for v in asked.violations} == {"conflict", "investability"}
    old = validate.validate(raw, article_ids=["a1"], run_date=RUN, texts=TEXTS, addons=False)
    assert old.ok and old["answer"]["conflict"]["scale"] is None and old["answer"]["investability"]["status"] is None


# --- The vote --------------------------------------------------------------------


def test_three_calls_that_agree_are_unanimous_and_one_that_differs_is_not() -> None:
    same = [_answer(3, "abroad", "barred") for _ in range(3)]
    assert combine.is_unanimous(same)
    assert not combine.is_unanimous([*same[:2], _answer(2, "abroad", "barred")])
    assert not combine.is_unanimous([*same[:2], _answer(3, "home", "barred")])
    assert not combine.is_unanimous([*same[:2], _answer(3, "abroad", "restricted")])
    merged = combine.merge_answers(same)
    assert merged["conflict"]["scale"] == 3 and merged["conflict"]["theatre"] == "abroad"
    assert merged["investability"]["status"] == "barred"
    assert merged["merge"]["addon_votes"] == {"conflict": [[3, "abroad"]] * 3, "investability": ["barred"] * 3}


def test_a_split_vote_takes_the_most_common_reading() -> None:
    calls = [_answer(3, "home"), _answer(3, "home"), _answer(3, "abroad"), _answer(2, "home"), _answer()]
    merged = combine.vote_merge(calls)
    assert merged["conflict"]["scale"] == 3 and merged["conflict"]["theatre"] == "home"
    assert merged["merge"]["tied"] == []


def test_a_reading_too_few_calls_gave_stays_null() -> None:
    merged = combine.vote_merge([_answer(3, "home"), _answer(3, "home"), _answer(), _answer(), _answer()])
    assert merged["conflict"]["scale"] is None and merged["conflict"]["theatre"] is None
    assert combine.conflict_adjustment(merged["conflict"]) == 0


def test_a_tie_asks_for_another_call_and_is_settled_as_the_median_at_the_end() -> None:
    calls = [_answer(1, "abroad"), _answer(1, "abroad"), _answer(3, "home"), _answer(3, "home")]
    open_tie = combine.vote_merge(calls)
    assert open_tie["merge"]["tied"] == ["conflict"] and open_tie["conflict"]["scale"] is None
    settled = combine.vote_merge(calls, final=True)
    assert settled["conflict"]["scale"] == 3 and settled["conflict"]["theatre"] == "home"


def test_a_tied_theatre_is_read_as_abroad() -> None:
    calls = [_answer(2, "home"), _answer(2, "home"), _answer(2, "abroad"), _answer(2, "abroad")]
    assert combine.vote_merge(calls)["conflict"] == {**combine.vote_merge(calls)["conflict"], "scale": 2, "theatre": "abroad"}


def test_the_vote_extends_until_the_readings_settle() -> None:
    """Three calls that agree on every question but not on the conflict get the two extra calls."""
    script = [_answer(3, "home"), _answer(3, "home"), _answer(2, "home"), _answer(3, "home"), _answer(3, "home")]
    result = combine.run_scoring(lambda i: {"answer": script[i], "failed": None})
    assert result["merge"]["k"] == 5 and result["merge"]["extended"] and not result["merge"]["unanimous"]
    assert result["answer"]["conflict"]["scale"] == 3


# --- Carry-forward ----------------------------------------------------------------


def test_a_quiet_week_keeps_last_weeks_conflict_and_badge() -> None:
    last = _scoring(_answer(3, "abroad", "barred"))
    now = _scoring(_answer(), history=[_week(last, 7)])
    assert now["conflict"]["scale"] == 3 and now["conflict"]["carried"] and now["conflict"]["carried_from"] == "2026-12-07"
    assert now["conflict"]["points"] == 15 and now["score_12m"] == 55
    assert now["conflict"]["evidence"] == ["2026-12-07:a1"]
    assert now["investability"]["status"] == "barred" and now["investability"]["carried"]
    assert combine.investability_badge(now["investability"])["carried_from"] == "2026-12-07"
    assert {e["question"] for e in now["carry_log"]} == {"conflict", "investability"}


def test_a_reading_this_week_is_not_overwritten_by_an_older_one() -> None:
    last = _scoring(_answer(3, "home", "barred"))
    now = _scoring(_answer(0, None, "open"), history=[_week(last, 7)])
    assert now["conflict"]["scale"] == 0 and not now["conflict"]["carried"] and now["score_12m"] == 40
    assert now["investability"]["status"] == "open" and combine.investability_badge(now["investability"]) is None


def test_only_an_observed_reading_is_carried_never_a_carried_one() -> None:
    """Nothing is carried for longer than the window: a reading carried last week is not a source."""
    observed = _scoring(_answer(3, "home"))
    carried = _scoring(_answer(), history=[_week(observed, 7)])
    assert carried["conflict"]["carried"]
    now = _scoring(_answer(), history=[_week(carried, 7)])
    assert now["conflict"]["scale"] is None and now["conflict"]["points"] == 0


def test_a_reading_is_not_carried_past_the_window_or_across_a_reworded_section() -> None:
    last = _scoring(_answer(3, "home"))
    too_old = _scoring(_answer(), history=[_week(last, instrument.SCORING["carry_forward_max_days"] + 1)])
    assert too_old["conflict"]["scale"] is None
    reworded = _scoring(_answer(), history=[_week({**last, "addon_version": "another"}, 7)])
    assert reworded["conflict"]["scale"] is None
    before_the_readings = {k: v for k, v in last.items() if k not in ("conflict", "investability", "addon_version")}
    assert _scoring(_answer(), history=[_week(before_the_readings, 7)])["conflict"]["scale"] is None


# --- The badge and the searches ---------------------------------------------------


@pytest.mark.parametrize("status, shown", [(None, False), ("open", False), ("restricted", False), ("barred", True)])
def test_the_badge_is_shown_only_when_investors_are_barred(status: Any, shown: bool) -> None:
    badge = combine.investability_badge(_scoring(_answer(status=status))["investability"])
    assert (badge is not None) is shown
    if badge:
        assert badge["label"] == "UNINVESTABLE" and badge["source"] == "news" and badge["evidence"] == ["a1"]


def test_conflict_and_investability_each_have_a_search() -> None:
    queries = retrieval.build_queries("Atlantis")
    assert set(queries) == set(retrieval.THEMES) and len(retrieval.THEMES) == 8
    assert "conflict" in queries["conflict"] and "invasion" in queries["conflict"] and '"Atlantis"' in queries["conflict"]
    assert "sanctions" in queries["investability"] and '"foreign investors"' in queries["investability"]


# --- The cutoffs -----------------------------------------------------------------


def _facts(**given: Any) -> dict[str, Any]:
    return {"party": True, "deaths": 0, "attacks": 0, "outage_days": 0, "outage_reach": None, "war": False, **given}


@pytest.mark.parametrize("facts, scale", [
    (_facts(party=None, deaths=500, war=True), None),      # the articles say nothing: no size whatever else is written
    (_facts(party=False, deaths=500), 0),                  # not a party: none
    (_facts(), None),                                      # a party, nothing reaches a cutoff: no reading, so one may be carried
    (_facts(attacks=2), None),                             # two damaging attacks with no deaths are below medium and are not minor
    (_facts(outage_days=2, outage_reach="nation"), None),
    (_facts(deaths=1), 1), (_facts(deaths=24), 1),
    (_facts(outage_days=3, outage_reach="site"), 1),
    (_facts(outage_days=90, outage_reach="site"), 1),      # one plant out for months is still one plant
    (_facts(outage_days=6, outage_reach="region"), 1),
    (_facts(deaths=25), 2), (_facts(deaths=82), 2),
    (_facts(attacks=3), 2),
    (_facts(outage_days=7, outage_reach="region"), 2),
    (_facts(outage_days=13, outage_reach="nation"), 2),
    (_facts(deaths=83), 3),
    (_facts(war=True), 3),
    (_facts(outage_days=14, outage_reach="nation"), 3),
])
def test_the_size_comes_from_the_reported_facts_by_fixed_cutoffs(facts: dict[str, Any], scale: Any) -> None:
    assert instrument.conflict_scale(facts) == scale


def test_the_validated_reading_keeps_the_facts_beside_the_size() -> None:
    reading = _checked(_conflict(1, "home", outage_days=4, outage_reach="site"))["answer"]["conflict"]
    assert reading["scale"] == 1 and reading["theatre"] == "home"
    assert reading["facts"] == {"party": True, "deaths": 1, "attacks": 1, "outage_days": 4, "outage_reach": "site", "war": False}


def test_a_malformed_count_is_read_as_zero_and_recorded() -> None:
    result = _checked(_conflict(2, "home", deaths="many", attacks=-1))
    assert result["answer"]["conflict"]["scale"] is None
    assert {v["field"] for v in result["violations"]} >= {"conflict.deaths", "conflict.attacks"}


def test_a_party_claim_without_a_found_quote_is_dropped_even_below_the_cutoffs() -> None:
    result = _checked(_conflict(1, "home", deaths=0, quote="words that are in no article at all"))
    assert result["answer"]["conflict"]["facts"]["party"] is None
    assert any(v["field"] == "conflict.scale" and v["problem"] == "quote not found" for v in result["violations"])

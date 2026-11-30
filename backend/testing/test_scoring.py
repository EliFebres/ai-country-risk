"""The scoring rule (`combine.combine`, shared by the run, the replay and every measurement), from a score's reader.

The worked Kuwait example, Rule A, the ledger blend, the composite weights, edge staying out, the `score_3m` events.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from typing import Any

import pytest

import support
from backend.llm import combine, data_score
from backend.llm import instrument

RUN = dt.date(2026, 9, 27)


def _combine(answer: dict[str, Any], data_scores: dict[str, float | None],
             ids: Iterable[str] = ("a1",)) -> dict[str, Any]:
    """Return `combine` on `answer` with the given ledger data scores and no indicators."""
    return combine.combine(
        answer=answer,
        data={"data_scores": data_scores, "indicators": {}, "n_by_ledger": {}},
        article_ids=list(ids), run_date=RUN,
    )


# --- The worked example ------------------------------------------------------

KW_CALLS = (0, 1, 3, 7, 13, 14)  # the six of fifteen step 5d calls that scored 38


def test_kuwait_worked_example_scores_38() -> None:
    """Kuwait's stored step 5d call: indicator -> scale -> ledger data mean; level -> 25 × level (null -> data score)
    -> news mean; half data, half news; 0.4 friction + 0.4 order + 0.2 information, edge 0; round half up."""
    table = support.load_json(support.FIXTURES / "freeze" / "step5d" / "data_table.json")["countries"]["KW"]
    calls = {r["i"]: r for r in support.load_jsonl(support.FIXTURES / "freeze" / "step5d" / "calls" / "full_KW.jsonl")}

    # 1. The data half: each scored indicator on its fixed scale, then the mean.
    data = data_score.ledger_data_scores(table["ledgers"])
    per_indicator = {code: v["score"] for code, v in data["indicators"].items()}
    assert per_indicator == {
        "FP.CPI.TOTL.ZG": 0.0,        # |2.362 - 2| = 0.362 on a 1 -> 25 scale: clamped to 0
        "GOV_WGI_RQ.EST": 41.05,
        "GOV_WGI_CC.EST": 42.92,
        "GOV_WGI_PV.EST": 30.15,
        "GOV_WGI_RL.EST": 44.23,
        "GOV_WGI_GE.EST": 43.6,
        "IQ.SPI.OVRL": 53.25,
        "RSF.PRESS.SCORE": 74.27,
        "GOV_WGI_VA.EST": 69.12,
        "BX.KLT.DINV.WD.GD.ZS": 94.74,
        "SE.XPD.TOTL.GD.ZS": 0.0,
    }
    # Present in the payload, never scored: shape-of-economy series.
    assert sorted(data["unscored"]) == ["NY.GDP.PCAP.KD.ZG", "OWID.VDEM.CORRUPTION", "SL.UEM.TOTL.ZS"]
    assert data["data_scores"] == {"friction": 27.99, "order": 39.33, "information": 65.55, "edge": 47.37}
    assert data["data_scores"]["friction"] == round((0.0 + 41.05 + 42.92) / 3, 2)
    assert data["data_scores"]["order"] == round((30.15 + 44.23 + 43.6) / 3, 2)
    assert data["data_scores"]["information"] == round((53.25 + 74.27 + 69.12) / 3, 2)

    for i in KW_CALLS:
        scoring = combine.combine(
            answer=calls[i]["answer"], data=data,
            article_ids=[a["id"] for a in calls[i]["scoring"]["article_weights"]],
            run_date=dt.date.fromisoformat(table["run_date"]),
        )
        news = scoring["news_scores"]

        # 2. The news half: 25 × level, and a null takes the ledger's data score.
        assert news["friction"]["items"] == {"F1": 0, "F2": 27.99, "F3": 25, "F4": 50, "F5": 25, "F6": 0}
        assert news["order"]["items"] == {"O1": 0, "O2": 39.33, "O3": 25, "O4": 39.33, "O5": 75, "O6": 39.33}
        assert news["information"]["items"] == {"I1": 65.55, "I2": 65.55, "I3": 65.55}
        assert news["edge"]["items"] == {"E1": 25}
        assert {k: v["score"] for k, v in news.items()} == {
            "friction": 21.33, "order": 36.33, "information": 65.55, "edge": 25.0}

        # 3. Each ledger: half data, half news.
        assert {k: v["score"] for k, v in scoring["ledgers"].items()} == {
            "friction": 24.66, "order": 37.83, "information": 65.55, "edge": 36.19}

        # 4. The composite: edge is computed and stored, and weighs nothing.
        assert scoring["composite"]["weights_used"] == {"friction": 0.4, "order": 0.4, "information": 0.2}
        assert scoring["composite"]["raw"] == pytest.approx(0.4 * 24.66 + 0.4 * 37.83 + 0.2 * 65.55, abs=1e-3)
        assert scoring["composite"]["raw"] == 38.106
        assert scoring["score_12m"] == 38 == calls[i]["scoring"]["score_12m"]
        assert scoring["score_3m"] == 38  # no scheduled event


# --- Rule A ----------------------------------------------------------------

@pytest.mark.parametrize("levels, data, expected, from_data", [
    # every question null: the ledger's news half is its data score
    ({}, 40.0, 40.0, 6),
    # one answered (2 -> 50), five null at 40 -> (50 + 5×40) / 6
    ({"F1": 2}, 40.0, round((50 + 5 * 40) / 6, 2), 5),
    # no data score: nulls are left out, the answered ones alone count
    ({"F1": 2, "F2": 4}, None, 75.0, 0),
    # no data and nothing answered: no news score at all
    ({}, None, None, 0),
])
def test_null_question_takes_ledger_data_score(levels: Any, data: Any, expected: Any, from_data: Any) -> None:
    answer = support.blank_answer(**levels)
    news = combine.news_scores(answer["questions"], {"friction": data})["friction"]
    assert news["score"] == expected
    assert news["n_from_data"] == from_data


@pytest.mark.parametrize("data, news, expected, mode", [
    (40.0, 60.0, 50.0, "both"),
    (40.0, None, 40.0, "data_only"),
    (None, 60.0, 60.0, "news_only"),
    (None, None, None, "none"),
])
def test_a_ledger_is_half_data_half_news_or_the_half_that_exists(data: Any, news: Any, expected: Any, mode: str) -> None:
    assert instrument.SCORING["ledger_weights"] == {"data": 0.5, "news": 0.5}
    got = combine.ledger_scores({"order": data}, {"order": {"score": news}})["order"]
    assert (got["score"], got["mode"]) == (expected, mode)


@pytest.mark.parametrize("ledgers, score_12m, renormalised", [
    ({"friction": 50, "order": 50, "information": 50}, 50, False),
    ({"friction": 100, "order": 0, "information": 0}, 40, False),
    ({"friction": 0, "order": 0, "information": 100}, 20, False),
    # information missing: friction and order share its weight, .5/.5
    ({"friction": 30, "order": 60, "information": None}, 45, True),
    # half up, not banker's: 0.4×46.25 + 0.4×46.25 + 0.2×47.5 = 46.5 -> 47
    ({"friction": 46.25, "order": 46.25, "information": 47.5}, 47, False),
])
def test_the_composite_is_weighted_40_40_20_and_renormalises_over_present_ledgers(ledgers: Any, score_12m: int, renormalised: bool) -> None:
    for edge in (0.0, 100.0, None):
        rows = {k: {"score": v} for k, v in ledgers.items()}
        rows["edge"] = {"score": edge}
        got = combine.composite_12m(rows)
        assert got["score_12m"] == score_12m, edge
        assert got["renormalised"] is renormalised
        assert "edge" not in got["weights_used"]


def test_edge_never_enters_the_composite() -> None:
    """Edge is scored and stored for the exposure cards; it moves no score."""
    assert instrument.SCORING["composite_weights"]["edge"] == 0
    base = {"friction": 30.0, "order": 30.0, "information": 30.0}
    seen = {_combine(support.blank_answer(E1=(level, ["a1"])), {**base, "edge": edge})["score_12m"]
            for edge in (0.0, 55.0, 100.0) for level in (None, 0, 4)}
    assert seen == {30}
    with pytest.raises(ValueError):
        combine.composite_12m({"friction": {"score": None}, "order": {"score": None},
                               "information": {"score": None}, "edge": {"score": 90.0}})


@pytest.mark.parametrize("directions, delta", [
    ([], 0),
    (["up"], 3),
    (["down"], -3),
    (["up", "up"], 6),
    (["up", "up", "up"], 9),
    (["up", "up", "up", "up"], 9),        # capped at +9
    (["down"] * 5, -9),                   # capped at -9
    (["up", "down", "unclear"], 0),       # unclear counts 0
    (["up", "unclear", "unclear"], 3),
])
def test_scheduled_events_move_score_3m_by_3_each_capped_at_9(directions: Any, delta: int) -> None:
    answer = support.blank_answer()
    answer["scheduled_events"] = [
        {"article_id": "a1", "date": "2026-10-10", "event": f"e{i}", "question": "O2", "direction": d}
        for i, d in enumerate(directions)
    ]
    got = _combine(answer, {"friction": 50.0, "order": 50.0, "information": 50.0})
    assert got["score_12m"] == 50
    assert got["score_3m"] == 50 + delta
    assert got["events"]["delta"] == delta


@pytest.mark.parametrize("level_score, events, score_3m", [
    (98.0, ["up"] * 3, 100),   # 98 + 9 is clamped to 100
    (2.0, ["down"] * 3, 0),    # 2 - 9 is clamped to 0
])
def test_score_3m_stays_on_the_0_to_100_scale(level_score: Any, events: Any, score_3m: int) -> None:
    answer = support.blank_answer()
    answer["scheduled_events"] = [
        {"article_id": "a1", "date": "2026-10-10", "event": f"e{i}", "question": "O2", "direction": d}
        for i, d in enumerate(events)
    ]
    got = _combine(answer, {"friction": level_score, "order": level_score, "information": level_score})
    assert got["score_3m"] == score_3m

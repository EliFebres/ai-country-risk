"""The data half, from the side of the ledger mean (`data_score.ledger_data_scores`) that reads it.

Fixed linear clamped scales, inflation by distance from 2%, missing left out, too old dropped, `as_of` never after the run.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest

from backend.llm import data_score, scorer_payload
from backend.util import indicators, vintage

SCORED = [c for c, s in indicators.INDICATOR_REGISTRY.items() if s.get("scored")]
UNSCORED = [c for c, s in indicators.INDICATOR_REGISTRY.items() if not s.get("scored")]
TODAY = dt.date(2026, 11, 29)


def _input_for(code: str, x: float) -> float:
    """Return the raw value whose transformed input is `x`."""
    t = indicators.INDICATOR_REGISTRY[code]["risk_scale"].get("transform")
    return x + 2.0 if t == "abs_from_2" else x


@pytest.mark.parametrize("code", SCORED)
def test_every_risk_scale_is_linear_between_its_ends_and_clamped_beyond(code: str) -> None:
    scale = indicators.INDICATOR_REGISTRY[code]["risk_scale"]
    zero, hundred = scale["zero_at"], scale["hundred_at"]
    at = lambda x: data_score.scale_value(code, _input_for(code, x))["score"]  # noqa: E731
    assert at(zero) == 0.0
    assert at(hundred) == 100.0
    assert at(zero + 0.25 * (hundred - zero)) == 25.0
    assert at(zero + 0.5 * (hundred - zero)) == 50.0
    beyond_hundred = hundred + (hundred - zero)
    beyond_zero = zero - (hundred - zero)
    assert at(beyond_hundred) == 100.0 and data_score.scale_value(code, _input_for(code, beyond_hundred))["clamped"]
    if indicators.INDICATOR_REGISTRY[code]["risk_scale"].get("transform") != "abs_from_2" or beyond_zero >= 0:
        assert at(beyond_zero) == 0.0


@pytest.mark.parametrize("cpi, score", [
    (2.0, 0.0),      # on target: no risk
    (3.0, 0.0),      # 1 point away: the scale's zero
    (1.0, 0.0),
    (13.0, round(100 * (11 - 1) / 24, 2)),   # |13 - 2| = 11 on a 1 -> 25 scale
    (-10.0, 45.83),  # deflation counts the same as inflation: |-10 - 2| = 12
    (27.0, 100.0),   # 25 points away
    (80.0, 100.0),
])
def test_inflation_is_scored_by_its_distance_from_two_percent(cpi: float, score: float) -> None:
    assert data_score.scale_value("FP.CPI.TOTL.ZG", cpi)["score"] == score


def test_a_series_marked_unscored_stays_unscored_even_with_a_scale(monkeypatch: pytest.MonkeyPatch) -> None:
    """`scored: False` is the rule, not the absence of a scale: a series that
    describes the economy's shape is never scored, whatever else it carries."""
    code = UNSCORED[0]
    spec = {**indicators.INDICATOR_REGISTRY[code], "risk_scale": {"zero_at": 0.0, "hundred_at": 10.0}}
    monkeypatch.setitem(indicators.INDICATOR_REGISTRY, code, spec)
    got = data_score.ledger_data_scores({spec["ledger"]: {"indicators": [_entry(code, 5.0)]}})
    assert got["data_scores"][spec["ledger"]] is None
    assert got["unscored"] == [code]


def _entry(code: str, value: float | None, period: int = 2025) -> dict[str, Any]:
    """Return an economics-block indicator entry."""
    return {"code": code, "value": value, "period": period}


def test_a_ledger_data_score_is_the_mean_of_what_resolved_and_missing_is_left_out() -> None:
    ledgers = {"order": {"indicators": [
        _entry("GOV_WGI_PV.EST", 1.5),     # 0
        _entry("GOV_WGI_RL.EST", -2.0),    # 100
        _entry("GOV_WGI_GE.EST", None),    # missing: out of the mean, not a 0 or a 50
    ]}}
    got = data_score.ledger_data_scores(ledgers)
    assert got["data_scores"]["order"] == 50.0
    assert got["n_by_ledger"]["order"] == 2
    assert got["data_scores"]["friction"] is None   # nothing resolved: None, never a default


@pytest.mark.parametrize("code", UNSCORED)
def test_a_series_marked_unscored_never_moves_a_score(code: str) -> None:
    ledger = indicators.INDICATOR_REGISTRY[code]["ledger"]
    base = {ledger: {"indicators": []}}
    for scored in SCORED:
        if indicators.INDICATOR_REGISTRY[scored]["ledger"] == ledger:
            base[ledger]["indicators"].append(_entry(scored, indicators.INDICATOR_REGISTRY[scored]["risk_scale"]["zero_at"]
                                                     + (2.0 if scored == "FP.CPI.TOTL.ZG" else 0.0)))
            break
    without = data_score.ledger_data_scores(base)["data_scores"][ledger]
    for value in (-1e6, 0.0, 1e6):
        withit = {ledger: {"indicators": base[ledger]["indicators"] + [_entry(code, value)]}}
        got = data_score.ledger_data_scores(withit)
        assert got["data_scores"][ledger] == without
        assert code in got["unscored"]
        assert code not in got["indicators"]


# --- From the panel to the payload: omission, the age limit, as_of ------------

def _panel(col: str, latest: float | None, year: int,
           series: dict[int, float] | None = None) -> dict[str, dict[str, Any]]:
    """Return a one-column data panel."""
    return {col: {"latest": latest, "latest_year": year, "series": series or {year: latest}}}


def _block(panel: dict[str, Any], curated: dict[str, Any] | None = None, today: dt.date = TODAY,
           first_seen: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return the economics block built from `panel`."""
    return scorer_payload.build_economics_block(panel, curated or {}, today=today, first_seen=first_seen)


def _find(block: dict[str, Any], code: str) -> dict[str, Any] | None:
    """Return the block's entry for `code`, or None if it is not in the payload."""
    for led in block["ledgers"].values():
        for e in led["indicators"]:
            if e["code"] == code:
                return e
    return None


def _dropped(block: dict[str, Any], code: str) -> dict[str, Any] | None:
    """Return the block's drop record for `code`, or None if it was kept."""
    return next((d for d in block["resolution"]["dropped"] if d["code"] == code), None)


def test_a_missing_value_is_named_and_dropped_never_filled() -> None:
    block = _block({"INFLATION": {"latest": None, "latest_year": 2025, "series": {}}})
    assert _find(block, "FP.CPI.TOTL.ZG") is None
    assert _dropped(block, "FP.CPI.TOTL.ZG")["reason"] == "no row"
    assert data_score.ledger_data_scores(block["ledgers"])["data_scores"]["friction"] is None


@pytest.mark.parametrize("year, kept", [(2021, True), (2020, False), (2018, False)])
def test_a_series_with_an_age_limit_is_dropped_once_its_latest_period_is_too_old(year: int, kept: bool) -> None:
    """Only interest payments carries a limit (5 years); every other series
    is kept however old, and says how old."""
    assert {c for c, s in indicators.INDICATOR_REGISTRY.items() if s.get("max_age_years")} == {"GC.XPN.INTP.RV.ZS"}
    block = _block(_panel("INT_PAYM_PCT_REV", 9.0, year))
    assert (_find(block, "GC.XPN.INTP.RV.ZS") is not None) is kept
    if not kept:
        assert _dropped(block, "GC.XPN.INTP.RV.ZS")["reason"].startswith("stale")
    # No limit on another series: a 2015 governance figure is still read.
    assert _find(_block(_panel("RULE_OF_LAW", 0.5, 2015)), "GOV_WGI_RL.EST") is not None


@pytest.mark.parametrize("period, first_seen, expected, scheme", [
    # lag estimate earlier than the first sighting: the estimate
    (2023, dt.date(2026, 9, 1), dt.date(2023, 12, 31) + dt.timedelta(days=548), vintage.LAG_ESTIMATE),
    # estimate after the day we first held it: the first sighting caps it
    (2025, dt.date(2026, 9, 27), dt.date(2026, 9, 27), vintage.FIRST_SEEN),
    # never seen before: seen today, which is the run date
    (2025, None, TODAY, vintage.FIRST_SEEN),
])
def test_as_of_is_the_earlier_of_period_end_plus_lag_and_first_seen(period: Any, first_seen: Any, expected: Any, scheme: str) -> None:
    seen = {scorer_payload.seen_key("GOV_WGI_RL.EST", period, 0.5): first_seen} if first_seen else None
    e = _find(_block(_panel("RULE_OF_LAW", 0.5, period), first_seen=seen), "GOV_WGI_RL.EST")
    assert dt.date.fromisoformat(e["as_of"]) == expected
    assert e["as_of_scheme"] == scheme


def test_as_of_is_never_after_the_run_date() -> None:
    """For every source and every recent period: a fetched value, and a
    curated one whose source states its own publication date."""
    for code, spec in indicators.INDICATOR_REGISTRY.items():
        for period in (2019, 2024, 2025, 2026):
            if spec.get("panel_col"):
                block = _block(_panel(spec["panel_col"], 1.0, period))
            else:
                published = vintage.period_end(period) + dt.timedelta(days=vintage.LAG_DAYS[spec["source"]])
                block = _block({}, {code: {"value": 50.0, "period": period, "as_of": published.isoformat(),
                                           "series": {period: 50.0}}})
            e = _find(block, code)
            if e is not None:
                assert dt.date.fromisoformat(e["as_of"]) <= TODAY, (code, period, e["as_of"])


@pytest.mark.parametrize("run_date, kept", [
    (dt.date(2026, 4, 1), False),     # a week rebuilt before RSF published its 2026 index
    (dt.date(2026, 5, 3), True),      # the day it was published
    (dt.date(2026, 9, 27), True),
])
def test_a_value_published_after_the_run_date_is_not_yet_knowable(run_date: dt.date, kept: bool) -> None:
    curated = {"RSF.PRESS.SCORE": {"value": 83.71, "period": 2025, "as_of": "2026-05-03",
                                   "series": {2025: 83.71}}}
    block = _block({}, curated, today=run_date)
    assert (_find(block, "RSF.PRESS.SCORE") is not None) is kept
    if not kept:
        assert _dropped(block, "RSF.PRESS.SCORE")["reason"].startswith("not yet published")
        assert data_score.ledger_data_scores(block["ledgers"])["data_scores"]["information"] is None


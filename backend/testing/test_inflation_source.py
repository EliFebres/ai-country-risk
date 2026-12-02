"""Which inflation figure the data half scores, from the side of the ledger mean that reads it.

The IMF's monthly value when its month ends after the World Bank year, else the annual value; `DATA_VERSION` covers the rule.
"""

from __future__ import annotations

import datetime as dt
import json
from typing import Any

import pytest

from backend.data_fetching import panels
from backend.llm import data_score, instrument, quality_report, scorer_payload
from backend.util import indicators, vintage

TODAY = dt.date(2026, 11, 29)
CODE = indicators.INFLATION_SOURCE_RULE["code"]
PANEL = {"INFLATION": {"latest": 2.4, "latest_year": 2025, "series": {2023: 4.3, 2024: 2.4, 2025: 2.4}}}


def _imf(month_end: dt.date, value: float) -> dict[str, Any]:
    """Return a stored IMF monthly `indicator_series` row as the store reads it."""
    return {"country_iso2": "PT", "indicator_code": CODE, "period": month_end.year, "as_of": month_end,
            "as_of_scheme": "source-published", "value": value, "unit": "% y/y", "source": "IMF",
            "ledger": "friction", "freq": "M", "created_at": dt.datetime(2026, 11, 20, 6, 0)}


def _inflation(recent: list[dict[str, Any]] | None, panel: dict[str, Any] = PANEL) -> dict[str, Any] | None:
    """Return the inflation entry the economics block resolves."""
    econ = scorer_payload.build_economics_block(panel, {}, today=TODAY, recent=recent)
    return next((i for i in econ["ledgers"]["friction"]["indicators"] if i["code"] == CODE), None)


def _friction_inflation_score(recent: list[dict[str, Any]] | None) -> float:
    """Return the inflation indicator's data score as the friction ledger mean reads it."""
    econ = scorer_payload.build_economics_block(PANEL, {}, today=TODAY, recent=recent)
    return data_score.ledger_data_scores(econ["ledgers"])["indicators"][CODE]["score"]


def test_a_fresher_imf_month_replaces_the_annual_value() -> None:
    got = _inflation([_imf(dt.date(2026, 9, 30), 3.0)])
    assert (got["source"], got["value"], got["period"], got["freq"]) == ("IMF", 3.0, "2026-09", "M")
    assert got["as_of"] == (dt.date(2026, 9, 30) + dt.timedelta(days=vintage.LAG_DAYS["IMF"])).isoformat()
    assert got["annual"]["source"] == "World Bank WDI" and got["annual"]["period"] == 2025
    assert got["fetched"] == "2026-11-20"


def test_the_imf_value_is_scored_on_the_same_scale() -> None:
    assert _friction_inflation_score([_imf(dt.date(2026, 9, 30), 9.0)]) == data_score.scale_value(CODE, 9.0)["score"]
    assert _friction_inflation_score(None) == data_score.scale_value(CODE, 2.4)["score"]


@pytest.mark.parametrize("month_end", [dt.date(2025, 12, 31), dt.date(2025, 6, 30)])
def test_an_imf_month_no_later_than_the_annual_year_leaves_the_annual_value(month_end: dt.date) -> None:
    got = _inflation([_imf(month_end, 3.0)])
    assert (got["source"], got["value"]) == ("World Bank WDI", 2.4)


def test_with_no_imf_row_the_annual_value_stands() -> None:
    assert _inflation([])["source"] == "World Bank WDI"
    assert _inflation(None)["source"] == "World Bank WDI"


def test_the_newest_imf_month_is_the_one_taken() -> None:
    got = _inflation([_imf(dt.date(2026, 8, 31), 5.0), _imf(dt.date(2026, 10, 31), 3.0)])
    assert (got["value"], got["period"]) == (3.0, "2026-10")


def test_an_imf_month_not_over_on_the_run_date_leaves_the_annual_value() -> None:
    assert _inflation([_imf(dt.date(2026, 11, 30), 3.0)])["source"] == "World Bank WDI"


def test_an_imf_month_first_held_today_is_dated_today() -> None:
    got = _inflation([_imf(dt.date(2026, 10, 31), 3.0)])
    assert (got["as_of"], got["as_of_scheme"]) == (TODAY.isoformat(), vintage.FIRST_SEEN)


def test_an_imf_month_fills_in_when_the_annual_value_is_missing() -> None:
    got = _inflation([_imf(dt.date(2026, 9, 30), 3.0)], panel={})
    assert (got["source"], got["value"]) == ("IMF", 3.0) and "annual" not in got


def test_a_week_scored_on_the_imf_month_still_stores_its_annual_history_as_annual() -> None:
    econ = scorer_payload.build_economics_block(PANEL, {}, today=TODAY, recent=[_imf(dt.date(2026, 9, 30), 3.0)])
    rows = [r for r in panels.series_rows("PT", econ) if r["indicator_code"] == CODE]
    assert rows and {(r["source"], r["freq"]) for r in rows} == {("World Bank WDI", "A")}
    assert {r["period"] for r in rows} == {2023, 2024, 2025}


def _version(registry: dict[str, Any] | None = None, rule: dict[str, Any] | None = None,
             lags: dict[str, int] | None = None) -> str:
    """Return the data version of the production inputs with any of them replaced."""
    return instrument.data_version_of(registry or indicators.INDICATOR_REGISTRY,
                                      rule or indicators.INFLATION_SOURCE_RULE, lags or vintage.LAG_DAYS)


def test_data_version_is_the_production_inputs_hash() -> None:
    assert instrument.DATA_VERSION == _version()


def test_data_version_moves_with_a_scale_end_a_source_or_the_inflation_rule() -> None:
    def edited(**over: Any) -> dict[str, Any]:
        reg = json.loads(json.dumps(indicators.INDICATOR_REGISTRY))
        reg[CODE].update(over)
        return reg
    scale = {**indicators.INDICATOR_REGISTRY[CODE]["risk_scale"], "hundred_at": 30.0}
    assert _version(registry=edited(risk_scale=scale)) != instrument.DATA_VERSION
    assert _version(registry=edited(source="IMF")) != instrument.DATA_VERSION
    assert _version(registry=edited(scored=False)) != instrument.DATA_VERSION
    assert _version(rule={**indicators.INFLATION_SOURCE_RULE, "take": "always annual"}) != instrument.DATA_VERSION
    assert _version(lags={**vintage.LAG_DAYS, "IMF": 30}) != instrument.DATA_VERSION


def test_data_version_ignores_a_label_or_an_unrelated_lag() -> None:
    reg = json.loads(json.dumps(indicators.INDICATOR_REGISTRY))
    reg[CODE]["label"] = "renamed"
    assert _version(registry=reg) == instrument.DATA_VERSION
    assert _version(lags={**vintage.LAG_DAYS, "OECD PISA": 1}) == instrument.DATA_VERSION


def test_the_quality_report_flags_a_data_version_change() -> None:
    row = {"instrument": {"data_version": "new", "prompt_version": "p", "scoring_params": "s"},
           "previous_instrument": {"data_version": "old", "prompt_version": "p", "scoring_params": "s"}}
    assert quality_report._instrument_flags("PT", row) == ["PT: data_version changed: old -> new"]



@pytest.mark.parametrize("before, now, step", [(2024, 2025, 1), ("2026-07", "2026-09", 2), ("2025-11", "2026-02", 3),
                                               (2025, "2026-09", None)])
def test_the_outlook_reads_a_period_step_in_the_periods_own_unit(before: Any, now: Any, step: int | None) -> None:
    from backend.llm.outlook import blocks

    def scoring(period: Any) -> dict[str, Any]:
        return {"indicators": {CODE: {"value": 3.0, "period": period, "score": 4.0, "ledger": "friction"}}}
    got = blocks._block_data({"indicators": []}, scoring(now), {"scoring": scoring(before)})
    assert got["indicators"][0]["change_vs_previous_snapshot"]["period"] == step

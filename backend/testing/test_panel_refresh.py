"""The World Bank panels' refresh: which panels the weekly run rebuilds, and the fetch date the census reports.

Each test writes panels into a temporary directory and watches what `ensure_missing_country_panels` fetches.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from backend.data_fetching import panel_writer, panels, world_bank
from backend.llm import census, scorer_payload
from backend.util import indicators

TODAY = dt.date(2026, 11, 29)


def _panel(last_year: int = 2025) -> pd.DataFrame:
    """Return a wide panel holding every registry column, one value a year to `last_year`."""
    years = list(range(last_year - 4, last_year + 1))
    return pd.DataFrame({c: [1.0 + i for i in range(len(years))] for c in indicators.ALL_INDICATORS},
                        index=pd.Index(years, name="year"))


@pytest.fixture
def fetches(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Route the World Bank build to a fixed panel and record each country fetched."""
    calls: list[str] = []

    def build(iso2: str, inds: Any, start: Any = None, end: Any = None, tidy_fetch: bool = True) -> pd.DataFrame:
        calls.append(iso2)
        return _panel()

    monkeypatch.setattr(world_bank, "build_country_panel", build)
    monkeypatch.setattr(panel_writer, "merge_extra_indicators", lambda panel, iso2, m: panel)
    return calls


def _run(root: Path, *iso2: str, today: dt.date = TODAY) -> dict[str, str]:
    """Run the panel stage for `iso2` on `today`."""
    return panels.ensure_missing_country_panels(root=root, indicators=indicators.INDICATORS,
                                                roster=[{"iso2": c} for c in iso2], today=today)


def _write(root: Path, iso2: str, fetched: dt.date | None) -> None:
    """Write a complete panel for `iso2`, with `fetched` recorded or (None) no record at all."""
    panel_writer.ingest_panel_wide(_panel(2024), iso2, root, fetched=fetched or TODAY)
    if fetched is None:
        (root / f"country_code={iso2}" / panel_writer.FETCHED_FILE).unlink()


# --- which panels are rebuilt ---------------------------------------------------

def test_a_missing_panel_is_built_and_its_fetch_date_recorded(tmp_path: Path, fetches: list[str]) -> None:
    due = _run(tmp_path, "PT")
    assert fetches == ["PT"] and due == {"PT": "missing"}
    record = json.loads((tmp_path / "country_code=PT" / panel_writer.FETCHED_FILE).read_text(encoding="utf-8"))
    assert record["fetched_at"] == TODAY.isoformat()
    assert record["latest_period"]["POL_STABILITY"] == 2025


def test_a_panel_fetched_more_than_90_days_ago_is_rebuilt(tmp_path: Path, fetches: list[str]) -> None:
    _write(tmp_path, "PT", TODAY - dt.timedelta(days=91))
    due = _run(tmp_path, "PT")
    assert fetches == ["PT"] and "91 days ago" in due["PT"]
    assert panel_writer.read_fetched(tmp_path, "PT") == TODAY


def test_a_panel_fetched_90_days_ago_is_kept(tmp_path: Path, fetches: list[str]) -> None:
    _write(tmp_path, "PT", TODAY - dt.timedelta(days=90))
    assert _run(tmp_path, "PT") == {} and fetches == []


def test_a_panel_with_no_recorded_fetch_date_is_rebuilt(tmp_path: Path, fetches: list[str]) -> None:
    _write(tmp_path, "PT", None)
    assert _run(tmp_path, "PT") == {"PT": "no recorded fetch date"} and fetches == ["PT"]


def test_a_second_run_on_the_same_day_rebuilds_nothing(tmp_path: Path, fetches: list[str]) -> None:
    _run(tmp_path, "PT", "US")
    assert _run(tmp_path, "PT", "US") == {}
    assert fetches == ["PT", "US"]


def test_a_rebuild_brings_every_wgi_series_to_one_period(tmp_path: Path, fetches: list[str]) -> None:
    _write(tmp_path, "PT", TODAY - dt.timedelta(days=200))
    _run(tmp_path, "PT")
    latest = json.loads((tmp_path / "country_code=PT" / panel_writer.FETCHED_FILE).read_text(encoding="utf-8"))
    wgi = {spec["panel_col"] for spec in indicators.INDICATOR_REGISTRY.values() if spec["source"] == "World Bank WGI"}
    assert len(wgi) == 6 and {latest["latest_period"][c] for c in wgi} == {2025}


def test_a_failed_fetch_keeps_the_old_panel(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _write(tmp_path, "PT", TODAY - dt.timedelta(days=200))
    monkeypatch.setattr(world_bank, "build_country_panel", lambda *a, **kw: (_ for _ in ()).throw(OSError("down")))
    _run(tmp_path, "PT")
    assert panel_writer.read_fetched(tmp_path, "PT") == TODAY - dt.timedelta(days=200)
    assert list((tmp_path / "country_code=PT").glob("*.parquet"))


def test_a_rewrite_leaves_one_parquet_file(tmp_path: Path, fetches: list[str]) -> None:
    _write(tmp_path, "PT", TODAY - dt.timedelta(days=200))
    _run(tmp_path, "PT")
    assert len(list((tmp_path / "country_code=PT").glob("*.parquet"))) == 1
    assert sorted(p.name for p in tmp_path.iterdir()) == ["country_code=PT"]


# --- what the census reports ------------------------------------------------------

def test_each_resolved_series_carries_its_period_and_fetch_date() -> None:
    panel = {"POL_STABILITY": {"latest": 0.9, "latest_year": 2024, "series": {2024: 0.9}}}
    curated = {"RSF.PRESS.SCORE": {"value": 80.0, "period": 2025, "as_of": dt.date(2026, 5, 3),
                                   "series": {2025: 80.0}, "retrieved_at": "2026-09-22"}}
    econ = scorer_payload.build_economics_block(panel, curated, today=TODAY, panel_fetched=dt.date(2026, 11, 6))
    series = {s["code"]: s for s in econ["resolution"]["series"]}
    assert series["GOV_WGI_PV.EST"] == {"code": "GOV_WGI_PV.EST", "period": 2024, "fetched": "2026-11-06"}
    assert series["RSF.PRESS.SCORE"]["fetched"] == "2026-09-22"


def test_the_census_line_names_each_series_period_and_fetch_date() -> None:
    panel = {"POL_STABILITY": {"latest": 0.9, "latest_year": 2024, "series": {2024: 0.9}}}
    econ = scorer_payload.build_economics_block(panel, {}, today=TODAY)
    c = census.build_census("PT", TODAY, economics=econ, pool_report={}, gate={"counts": {
        "eligible": 0, "selected": 0, "rejected_by_label": {}}, "selected": [], "per_theme": {}, "per_ledger": {}},
        digests={}, versions={}, budget=20)
    assert "GOV_WGI_PV.EST 2024/unrecorded" in census.format_census(c)

"""The hand-built series' editions, from the side of the run output, the quality report and the census that warn.

A stored edition behind the registry's latest warns, a next edition past its due date warns, a current one is silent.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest

from backend.data_fetching import curated_build, curated_loader
from backend.llm import census, scorer_payload
from backend.util import indicators

TODAY = dt.date(2026, 11, 30)
RSF, PISA = "RSF.PRESS.SCORE", "OECD.PISA.MEAN"


def _curated(rsf_period: int | None = 2025, pisa_period: int | None = 2025) -> dict[str, dict[str, Any]]:
    """Return two countries' curated rows holding these periods (None: the series is absent)."""
    rows: dict[str, dict[str, Any]] = {}
    for iso2 in ("PT", "US"):
        rows[iso2] = {}
        if rsf_period is not None:
            rows[iso2][RSF] = {"value": 80.0, "period": rsf_period, "as_of": "2026-05-03", "series": {}}
        if pisa_period is not None:
            rows[iso2][PISA] = {"value": 470.0, "period": pisa_period, "as_of": "2026-09-08", "series": {}}
    return rows


def test_current_editions_say_nothing() -> None:
    assert curated_loader.edition_warnings(TODAY, _curated()) == []


def test_a_stored_edition_behind_the_latest_published_warns_once() -> None:
    got = curated_loader.edition_warnings(TODAY, _curated(pisa_period=2022))
    assert len(got) == 1 and got[0].startswith(f"[editions] {PISA}: the stored edition is 2022")


def test_rsf_reads_its_edition_as_the_period_plus_one() -> None:
    assert curated_loader.edition_warnings(TODAY, _curated(rsf_period=2025)) == []
    assert "stored edition is 2025" in curated_loader.edition_warnings(TODAY, _curated(rsf_period=2024))[0]


@pytest.mark.parametrize("today, warns", [(dt.date(2027, 5, 2), False), (dt.date(2027, 5, 3), True)])
def test_the_next_edition_warns_from_its_due_date(today: dt.date, warns: bool) -> None:
    got = curated_loader.edition_warnings(today, _curated())
    assert bool(got) is warns
    if warns:
        assert got == [f"[editions] {RSF}: edition 2027 was due 2027-05-03, the stored edition is 2026: "
                       f"rebuild it and raise CURATED_EDITIONS"]


def test_a_series_missing_from_the_file_warns() -> None:
    assert "stored edition is None" in curated_loader.edition_warnings(TODAY, _curated(pisa_period=None))[0]


def test_the_census_names_a_country_whose_series_is_behind() -> None:
    econ = scorer_payload.build_economics_block({}, _curated(pisa_period=2022)["PT"], today=TODAY)
    assert econ["resolution"]["editions_behind"] == [{"code": PISA, "edition": 2022, "expected": 2025}]
    c = census.build_census("PT", TODAY, economics=econ, pool_report={}, gate={
        "counts": {"eligible": 0, "selected": 0, "rejected_by_label": {}}, "selected": [], "per_theme": {},
        "per_ledger": {}}, digests={}, versions={}, budget=20)
    assert f"[census]   EDITION BEHIND: {PISA} holds 2022, the latest is 2025" in census.format_census(c)


def test_the_registry_is_never_behind_what_the_builder_holds() -> None:
    eds = indicators.CURATED_EDITIONS
    assert max(curated_build.RSF_YEARS) <= eds[RSF]["expected"]
    assert curated_build.PISA_ROUND <= eds[PISA]["expected"]
    assert set(eds) == set(indicators.CURATED_CODES)

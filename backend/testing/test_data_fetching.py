"""What the data fetchers hand on: the prices loop's daily refreshes, the curated series, the structural facts.

The refresh tests vary what the database says and watch the decision follow: the stored date, not a flag, decides.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import NoReturn

import pytest

from backend.data_fetching import fmp_prices_fetch, prices_loop
from backend.data_upsert import feeds

# 12:00 UTC is 08:00 ET, so the UTC and ET calendar days agree here and the
# fixtures stay readable.
NOW = datetime(2026, 9, 22, 12, 0, tzinfo=timezone.utc)
TODAY_ET = prices_loop._today_et(NOW)


@pytest.fixture
def daemon(monkeypatch: pytest.MonkeyPatch) -> prices_loop.PricesDaemon:
    """A daemon whose every outbound call is counted in `calls` instead of made."""
    calls = {"reference_fetch": 0, "yield_fetch": 0, "upserts": 0}

    monkeypatch.setattr(
        fmp_prices_fetch, "fetch_reference_closes",
        lambda symbols, now_utc=None: calls.__setitem__("reference_fetch", calls["reference_fetch"] + 1) or {},
    )
    monkeypatch.setattr(
        fmp_prices_fetch, "fetch_treasury_yields",
        lambda assets, now_utc=None: calls.__setitem__("yield_fetch", calls["yield_fetch"] + 1) or {},
    )
    monkeypatch.setattr(
        feeds, "upsert_price_references",
        lambda refs, day: calls.__setitem__("upserts", calls["upserts"] + 1),
    )
    monkeypatch.setattr(
        feeds, "upsert_market_prices",
        lambda rows: calls.__setitem__("upserts", calls["upserts"] + 1),
    )

    d = prices_loop.PricesDaemon()
    d.calls = calls
    return d


def _stored_reference_date(monkeypatch: pytest.MonkeyPatch, value: date | None) -> None:
    """Make the database report `value` as the day the references were refreshed."""
    monkeypatch.setattr(feeds, "read_reference_refreshed_on", lambda: value)


def _stored_yield_timestamp(monkeypatch: pytest.MonkeyPatch, value: datetime | None) -> None:
    """Make the database report `value` as when the yields were last written."""
    monkeypatch.setattr(feeds, "read_yields_updated_at", lambda: value)


# --- references ---------------------------------------------------------------

def test_references_skip_when_the_database_says_today(daemon: prices_loop.PricesDaemon, monkeypatch: pytest.MonkeyPatch) -> None:
    _stored_reference_date(monkeypatch, TODAY_ET)
    daemon.maybe_refresh_references(NOW)
    assert daemon.calls["reference_fetch"] == 0


def test_references_refresh_when_the_stored_date_is_yesterday(daemon: prices_loop.PricesDaemon, monkeypatch: pytest.MonkeyPatch) -> None:
    _stored_reference_date(monkeypatch, TODAY_ET - timedelta(days=1))
    daemon.maybe_refresh_references(NOW)
    assert daemon.calls["reference_fetch"] == 1


def test_references_refresh_when_nothing_is_stored(daemon: prices_loop.PricesDaemon, monkeypatch: pytest.MonkeyPatch) -> None:
    _stored_reference_date(monkeypatch, None)
    daemon.maybe_refresh_references(NOW)
    assert daemon.calls["reference_fetch"] == 1


def test_a_partially_written_reference_table_does_not_hide_the_day(monkeypatch: pytest.MonkeyPatch) -> None:
    """The stored day is the newest reference row's (MAX, not 'every row agrees'), so one older row
    cannot send the loop back for a full refetch. Runs `read_reference_refreshed_on`'s own SQL."""
    import support
    from backend.data_upsert import feeds
    con = support.duck_db(monkeypatch, "market_price")
    today = datetime(2026, 11, 29, 15, 0)
    rows = [("SPY", today - timedelta(days=3), "reference-quarter", 1.0, today - timedelta(days=3)),
            ("QQQ", today - timedelta(days=3), "reference-ytd", 1.0, today),
            ("SPY", today, "quote", 2.0, today + timedelta(days=1))]       # a quote is not a reference
    for r in rows:
        con.execute("INSERT INTO market_price (symbol, ts, role, px, created_at) VALUES (?, ?, ?, ?, ?)", list(r))
    assert feeds.read_reference_refreshed_on() == today.date()


def test_reference_refresh_retries_but_is_capped(daemon: prices_loop.PricesDaemon, monkeypatch: pytest.MonkeyPatch) -> None:
    """A failed fetch leaves the stored date stale, so the next tick retries; without the cap
    a down upstream would be hit on every poll interval, forever."""
    _stored_reference_date(monkeypatch, TODAY_ET - timedelta(days=1))
    for _ in range(prices_loop.MAX_REFRESH_ATTEMPTS_PER_DAY):
        daemon.maybe_refresh_references(NOW)
    assert daemon.calls["reference_fetch"] == prices_loop.MAX_REFRESH_ATTEMPTS_PER_DAY

    daemon.maybe_refresh_references(NOW)
    assert daemon.calls["reference_fetch"] == prices_loop.MAX_REFRESH_ATTEMPTS_PER_DAY, "cap did not engage"

    daemon.maybe_refresh_references(NOW + timedelta(days=1))
    assert daemon.calls["reference_fetch"] == prices_loop.MAX_REFRESH_ATTEMPTS_PER_DAY + 1, "cap did not reset"


def test_an_unreadable_database_does_not_trigger_a_refresh(daemon: prices_loop.PricesDaemon, monkeypatch: pytest.MonkeyPatch) -> None:
    """Not knowing is not a reason to spend a request."""
    def boom() -> NoReturn:
        raise RuntimeError("connection refused")

    monkeypatch.setattr(feeds, "read_reference_refreshed_on", boom)
    daemon.maybe_refresh_references(NOW)
    assert daemon.calls["reference_fetch"] == 0


# --- yields -------------------------------------------------------------------

def test_yields_skip_when_the_stored_row_is_from_today(daemon: prices_loop.PricesDaemon, monkeypatch: pytest.MonkeyPatch) -> None:
    _stored_yield_timestamp(monkeypatch, NOW)
    daemon.maybe_refresh_yields(NOW)
    assert daemon.calls["yield_fetch"] == 0


def test_yields_refresh_when_the_stored_row_is_from_yesterday(daemon: prices_loop.PricesDaemon, monkeypatch: pytest.MonkeyPatch) -> None:
    _stored_yield_timestamp(monkeypatch, NOW - timedelta(days=1))
    daemon.maybe_refresh_yields(NOW)
    assert daemon.calls["yield_fetch"] == 1


def test_yields_refresh_when_there_are_no_rows(daemon: prices_loop.PricesDaemon, monkeypatch: pytest.MonkeyPatch) -> None:
    _stored_yield_timestamp(monkeypatch, None)
    daemon.maybe_refresh_yields(NOW)
    assert daemon.calls["yield_fetch"] == 1


# ---------------------------------------------------------------------------
# The curated loader: the two series no API serves.
# ---------------------------------------------------------------------------

from backend.data_fetching import curated_loader  # noqa: E402

_HEADER = ("country_iso2,indicator_code,period,value,as_of,"
           "source_url,source_table,retrieved_at\n")


def _csv(tmp_path: Path, body: str) -> Path:
    """Write a curated CSV of the header plus `body` and return its path."""
    p =tmp_path / "curated.csv"
    p.write_text(_HEADER + body, encoding="utf-8")
    return p


class TestCuratedLoader:
    def test_an_absent_file_is_silent(self, tmp_path: Path) -> None:
        """A country with no curated rows still scores; the census says which
        indicators were missing."""
        assert curated_loader.load_curated(tmp_path / "nothing.csv") == {}

    def test_a_header_only_file_loads_nothing(self, tmp_path: Path) -> None:
        assert curated_loader.load_curated(_csv(tmp_path, "")) == {}

    def test_a_good_row_loads_with_its_citation(self, tmp_path: Path) -> None:
        path = _csv(tmp_path, "PT,RSF.PRESS.SCORE,2026,75.4,2026-05-03,"
                              "https://rsf.org/en/index,Index table,2026-09-22\n")
        got = curated_loader.load_curated(path)
        assert got["PT"]["RSF.PRESS.SCORE"]["value"] == 75.4
        assert got["PT"]["RSF.PRESS.SCORE"]["source_url"] == "https://rsf.org/en/index"
        assert got["PT"]["RSF.PRESS.SCORE"]["retrieved_at"] == "2026-09-22"

    def test_a_malformed_value_raises_rather_than_being_skipped(self, tmp_path: Path) -> None:
        """A silently skipped row is how a file that loads 'successfully' ends
        up holding half the data someone thought they put in it."""
        path = _csv(tmp_path, "PT,RSF.PRESS.SCORE,2026,not-a-number,2026-05-03,"
                              "https://rsf.org,T,2026-09-22\n")
        with pytest.raises(curated_loader.CuratedFileError, match="not a number"):
            curated_loader.load_curated(path)

    def test_a_row_with_no_citation_raises(self, tmp_path: Path) -> None:
        path = _csv(tmp_path, "PT,RSF.PRESS.SCORE,2026,75.4,2026-05-03,,,2026-09-22\n")
        with pytest.raises(curated_loader.CuratedFileError, match="no source_url"):
            curated_loader.load_curated(path)

    def test_an_unknown_indicator_code_raises(self, tmp_path: Path) -> None:
        path = _csv(tmp_path, "PT,MADE.UP.CODE,2026,1.0,2026-05-03,"
                              "https://x,T,2026-09-22\n")
        with pytest.raises(curated_loader.CuratedFileError, match="not in INDICATOR_REGISTRY"):
            curated_loader.load_curated(path)

    def test_a_curated_row_cannot_shadow_a_fetched_indicator(self, tmp_path: Path) -> None:
        """Otherwise a hand-typed number quietly overrides the World Bank."""
        path = _csv(tmp_path, "PT,FP.CPI.TOTL.ZG,2024,3.0,2025-06-01,"
                              "https://x,T,2026-09-22\n")
        with pytest.raises(curated_loader.CuratedFileError, match="not curated"):
            curated_loader.load_curated(path)

    def test_several_years_become_a_series_with_the_freshest_on_top(self, tmp_path: Path) -> None:
        path = _csv(
            tmp_path,
            "PT,RSF.PRESS.SCORE,2024,80.0,2024-05-03,https://rsf.org,T,2026-09-22\n"
            "PT,RSF.PRESS.SCORE,2026,75.4,2026-05-03,https://rsf.org,T,2026-09-22\n"
            "PT,RSF.PRESS.SCORE,2025,78.0,2025-05-03,https://rsf.org,T,2026-09-22\n",
        )
        got = curated_loader.load_curated(path)["PT"]["RSF.PRESS.SCORE"]
        assert got["period"] == 2026
        assert got["value"] == 75.4
        assert got["series"] == {2024: 80.0, 2025: 78.0, 2026: 75.4}

    def test_a_country_with_no_rows_gets_an_empty_dict(self, tmp_path: Path) -> None:
        path = _csv(tmp_path, "PT,RSF.PRESS.SCORE,2026,75.4,2026-05-03,"
                              "https://rsf.org,T,2026-09-22\n")
        assert curated_loader.load_for_country("DE", path) == {}


# ---------------------------------------------------------------------------
# The curated build: what stops a transcription that looks fine.
# ---------------------------------------------------------------------------

from backend.data_fetching import curated_build  # noqa: E402
from backend.util import indicators, roster as _roster  # noqa: E402


class TestCuratedBuildGuards:
    """The failure mode here is not a crash. It is a file that loads cleanly and
    is wrong — one column copied over another, or a step that drops rows."""


    def test_no_roster_country_is_mapped_twice(self) -> None:
        """Two OECD names pointing at one ISO-2 would silently overwrite."""
        iso2s = list(curated_build.PISA_NAME_TO_ISO2.values())
        dupes = {i for i in iso2s if iso2s.count(i) > 1}
        # Only deliberate spelling variants of the same country may repeat.
        for iso2 in dupes:
            names = [n for n, v in curated_build.PISA_NAME_TO_ISO2.items() if v == iso2]
            assert len(names) == 2, f"{iso2} mapped from {names}"

    def test_every_mapped_code_is_in_the_roster(self) -> None:
        roster = {c["iso2"] for c in _roster.COUNTRY_ROSTER}
        for name, iso2 in curated_build.PISA_NAME_TO_ISO2.items():
            assert iso2 in roster, f"{name} -> {iso2} is not in the roster"


    def test_the_committed_press_freedom_series_starts_at_the_methodology_change(self) -> None:
        """RSF's methodology changed with the 2022 edition (assessing 2021): an earlier edition in
        the committed file would read as a trend and be a change of instrument."""
        series = [v["RSF.PRESS.SCORE"]["series"] for v in curated_loader.load_curated().values()
                  if "RSF.PRESS.SCORE" in v]
        assert min(min(s) for s in series) == min(curated_build.RSF_YEARS) + curated_build.RSF_PERIOD_OFFSET == 2021


class TestCuratedFileAsCommitted:
    """The file in the repo, read by the loader that the payload uses."""

    def test_it_loads_and_covers_the_whole_roster_for_press_freedom(self) -> None:
        rows = curated_loader.load_curated()
        roster = [c["iso2"] for c in _roster.COUNTRY_ROSTER]
        missing = [i for i in roster if "RSF.PRESS.SCORE" not in rows.get(i, {})]
        assert missing == [], f"no press-freedom score for {missing}"

    def test_press_freedom_carries_enough_history_to_have_a_direction(self) -> None:
        """Two points is a line; a single observation would leave the thin `information` ledger
        a level and no trajectory."""
        rows = curated_loader.load_curated()
        assert len(rows["PT"]["RSF.PRESS.SCORE"]["series"]) >= 3

    def test_absent_pisa_countries_are_absent_rather_than_interpolated(self) -> None:
        rows = curated_loader.load_curated()
        for iso2 in ("CN", "KW", "RU"):
            assert "OECD.PISA.MEAN" not in rows.get(iso2, {}), iso2

    def test_every_row_carries_a_citation_and_a_retrieval_date(self) -> None:
        rows = curated_loader.load_curated()
        for iso2, by_code in rows.items():
            for code, row in by_code.items():
                assert row["source_url"].startswith("http"), (iso2, code)
                assert row["source_table"], (iso2, code)
                assert row["retrieved_at"], (iso2, code)

    def test_every_as_of_is_a_plausible_publication_date(self) -> None:
        """The same invariant the panel indicators are held to."""
        from backend.util import vintage
        import datetime as d

        rows = curated_loader.load_curated()
        for iso2, by_code in rows.items():
            for code, row in by_code.items():
                source = indicators.INDICATOR_REGISTRY[code]["source"]
                as_of = d.date.fromisoformat(row["as_of"])
                assert vintage.is_plausible(as_of, source, row["period"]), \
                    f"{iso2} {code}: as_of {as_of} vs period {row['period']}"


# ---------------------------------------------------------------------------
# Structural facts: read before a single number.
# ---------------------------------------------------------------------------

from backend.data_fetching import structural_facts  # noqa: E402


class TestMonetaryRegime:
    def test_every_roster_country_has_a_declared_regime(self) -> None:
        """A country whose monetary regime is unstated has its whole payload
        read against a guess about how its economy works."""
        roster = {c["iso2"] for c in _roster.COUNTRY_ROSTER}
        assert set(_roster.MONETARY_REGIME) == roster

    def test_the_euro_area_has_no_monetary_sovereignty(self) -> None:
        """The policy rate is set in Frankfurt for the whole area."""
        for iso2 in ("PT", "DE", "IE", "GR"):
            assert _roster.MONETARY_REGIME[iso2]["sovereignty"] == "none", iso2

    def test_a_currency_board_is_not_the_same_as_a_peg(self) -> None:
        """Hong Kong's base is fully backed and the rate defended mechanically;
        a conventional peg leaves more room and more ways to fail."""
        assert _roster.MONETARY_REGIME["HK"]["sovereignty"] == "none"
        assert _roster.MONETARY_REGIME["SA"]["sovereignty"] == "constrained"
        assert _roster.MONETARY_REGIME["HK"]["regime"] != _roster.MONETARY_REGIME["SA"]["regime"]

    def test_a_heavily_managed_float_still_counts_as_sovereign(self) -> None:
        """The instrument is theirs, whatever they choose to do with it."""
        for iso2 in ("TR", "EG", "IN"):
            assert _roster.MONETARY_REGIME[iso2]["sovereignty"] == "full", iso2

    def test_every_sovereignty_value_is_one_of_three(self) -> None:
        allowed = {"full", "constrained", "none"}
        for iso2, spec in _roster.MONETARY_REGIME.items():
            assert spec["sovereignty"] in allowed, iso2
            assert spec["regime"], iso2


class TestStructuralFactsAsCommitted:
    def test_the_file_covers_the_whole_roster(self) -> None:
        facts = structural_facts.load()
        roster = {c["iso2"] for c in _roster.COUNTRY_ROSTER}
        assert set(facts) == roster

    def test_every_country_carries_region_income_and_regime(self) -> None:
        for iso2, f in structural_facts.load().items():
            for field in ("region", "income_group", "regime", "sovereignty"):
                assert f.get(field), (iso2, field)

    def test_taiwan_is_classified_from_the_declared_fallback_not_dropped(self) -> None:
        """It is not a World Bank member. A country with no structural facts at
        all would have the rest of its payload read against nothing."""
        tw = structural_facts.for_country("TW")
        assert tw["region"] == "East Asia & Pacific"
        assert "not a World Bank member" in tw["classification_source"]

    def test_the_classification_source_is_recorded_per_country(self) -> None:
        pt = structural_facts.for_country("PT")
        assert pt["classification_source"] == "World Bank country classification"

    def test_an_absent_file_is_silent_rather_than_fatal(self, tmp_path: Path) -> None:
        assert structural_facts.load(tmp_path / "nothing.json") == {}

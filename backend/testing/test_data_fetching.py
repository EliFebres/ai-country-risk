"""The prices loop's daily refreshes.

Consumer-side tests: each one asserts that the *stored* date is read and acted
on. None of them assert that a write happened - the point of the change these
cover is that the database, not a process-local flag, decides whether the day's
work is already done, and the only way to show that is to vary what the database
says and watch the decision follow.

No network, no database: the readers and the FMP fetchers are stubbed.
"""

from datetime import datetime, timedelta, timezone

import pytest

from backend.data_fetching import fmp_prices_fetch, prices_daemon
from backend.data_upsert import data_push

# 12:00 UTC is 08:00 ET, so the UTC and ET calendar days agree here and the
# fixtures stay readable.
NOW = datetime(2026, 9, 22, 12, 0, tzinfo=timezone.utc)
TODAY_ET = prices_daemon._today_et(NOW)


@pytest.fixture
def daemon(monkeypatch):
    """A daemon whose every outbound call is recorded instead of made."""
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
        data_push, "upsert_price_references",
        lambda refs, day: calls.__setitem__("upserts", calls["upserts"] + 1),
    )
    monkeypatch.setattr(
        data_push, "upsert_market_prices",
        lambda rows: calls.__setitem__("upserts", calls["upserts"] + 1),
    )

    d = prices_daemon.PricesDaemon()
    d.calls = calls
    return d


def _stored_reference_date(monkeypatch, value):
    monkeypatch.setattr(data_push, "read_reference_refreshed_on", lambda: value)


def _stored_yield_timestamp(monkeypatch, value):
    monkeypatch.setattr(data_push, "read_yields_updated_at", lambda: value)


# --- references ---------------------------------------------------------------

def test_references_skip_when_the_database_says_today(daemon, monkeypatch):
    _stored_reference_date(monkeypatch, TODAY_ET)
    daemon.maybe_refresh_references(NOW)
    assert daemon.calls["reference_fetch"] == 0


def test_references_refresh_when_the_stored_date_is_yesterday(daemon, monkeypatch):
    _stored_reference_date(monkeypatch, TODAY_ET - timedelta(days=1))
    daemon.maybe_refresh_references(NOW)
    assert daemon.calls["reference_fetch"] == 1


def test_references_refresh_when_nothing_is_stored(daemon, monkeypatch):
    _stored_reference_date(monkeypatch, None)
    daemon.maybe_refresh_references(NOW)
    assert daemon.calls["reference_fetch"] == 1


def test_a_partially_written_reference_table_does_not_hide_the_day(monkeypatch):
    """MAX(), not 'every row agrees': the stored day is the newest reference
    row's, so one row from an earlier day cannot send the loop back for a
    full refetch. Runs `read_reference_refreshed_on`'s own SQL."""
    import support
    from backend.data_upsert import data_push
    con = support.duck_db(monkeypatch, "market_price")
    today = datetime(2026, 11, 29, 15, 0)
    rows = [("SPY", today - timedelta(days=3), "reference-quarter", 1.0, today - timedelta(days=3)),
            ("QQQ", today - timedelta(days=3), "reference-ytd", 1.0, today),
            ("SPY", today, "quote", 2.0, today + timedelta(days=1))]       # a quote is not a reference
    for r in rows:
        con.execute("INSERT INTO market_price (symbol, ts, role, px, created_at) VALUES (?, ?, ?, ?, ?)", list(r))
    assert data_push.read_reference_refreshed_on() == today.date()


def test_reference_refresh_retries_but_is_capped(daemon, monkeypatch):
    """A failed fetch leaves the stored date stale, so the next tick retries.

    That is correct and is the reason the cap exists: without it a down upstream
    would be hit on every poll interval, forever.
    """
    _stored_reference_date(monkeypatch, TODAY_ET - timedelta(days=1))
    for _ in range(prices_daemon.MAX_REFRESH_ATTEMPTS_PER_DAY):
        daemon.maybe_refresh_references(NOW)
    assert daemon.calls["reference_fetch"] == prices_daemon.MAX_REFRESH_ATTEMPTS_PER_DAY

    daemon.maybe_refresh_references(NOW)
    assert daemon.calls["reference_fetch"] == prices_daemon.MAX_REFRESH_ATTEMPTS_PER_DAY, "cap did not engage"

    daemon.maybe_refresh_references(NOW + timedelta(days=1))
    assert daemon.calls["reference_fetch"] == prices_daemon.MAX_REFRESH_ATTEMPTS_PER_DAY + 1, "cap did not reset"


def test_an_unreadable_database_does_not_trigger_a_refresh(daemon, monkeypatch):
    """Not knowing is not a reason to spend a request."""
    def boom():
        raise RuntimeError("connection refused")

    monkeypatch.setattr(data_push, "read_reference_refreshed_on", boom)
    daemon.maybe_refresh_references(NOW)
    assert daemon.calls["reference_fetch"] == 0


# --- yields -------------------------------------------------------------------

def test_yields_skip_when_the_stored_row_is_from_today(daemon, monkeypatch):
    _stored_yield_timestamp(monkeypatch, NOW)
    daemon.maybe_refresh_yields(NOW)
    assert daemon.calls["yield_fetch"] == 0


def test_yields_refresh_when_the_stored_row_is_from_yesterday(daemon, monkeypatch):
    _stored_yield_timestamp(monkeypatch, NOW - timedelta(days=1))
    daemon.maybe_refresh_yields(NOW)
    assert daemon.calls["yield_fetch"] == 1


def test_yields_refresh_when_there_are_no_rows(daemon, monkeypatch):
    _stored_yield_timestamp(monkeypatch, None)
    daemon.maybe_refresh_yields(NOW)
    assert daemon.calls["yield_fetch"] == 1


# ---------------------------------------------------------------------------
# The curated loader: the two series no API serves.
# ---------------------------------------------------------------------------

import pytest  # noqa: E402

from backend.data_fetching import curated_loader  # noqa: E402

_HEADER = ("country_iso2,indicator_code,period,value,as_of,"
           "source_url,source_table,retrieved_at\n")


def _csv(tmp_path, body):
    p = tmp_path / "curated.csv"
    p.write_text(_HEADER + body, encoding="utf-8")
    return p


class TestCuratedLoader:
    def test_an_absent_file_is_silent(self, tmp_path):
        """A country with no curated rows still scores; the census says which
        indicators were missing."""
        assert curated_loader.load_curated(tmp_path / "nothing.csv") == {}

    def test_a_header_only_file_loads_nothing(self, tmp_path):
        assert curated_loader.load_curated(_csv(tmp_path, "")) == {}

    def test_a_good_row_loads_with_its_citation(self, tmp_path):
        path = _csv(tmp_path, "PT,RSF.PRESS.SCORE,2026,75.4,2026-05-03,"
                              "https://rsf.org/en/index,Index table,2026-09-22\n")
        got = curated_loader.load_curated(path)
        assert got["PT"]["RSF.PRESS.SCORE"]["value"] == 75.4
        assert got["PT"]["RSF.PRESS.SCORE"]["source_url"] == "https://rsf.org/en/index"
        assert got["PT"]["RSF.PRESS.SCORE"]["retrieved_at"] == "2026-09-22"

    def test_a_malformed_value_raises_rather_than_being_skipped(self, tmp_path):
        """A silently skipped row is how a file that loads 'successfully' ends
        up holding half the data someone thought they put in it."""
        path = _csv(tmp_path, "PT,RSF.PRESS.SCORE,2026,not-a-number,2026-05-03,"
                              "https://rsf.org,T,2026-09-22\n")
        with pytest.raises(curated_loader.CuratedFileError, match="not a number"):
            curated_loader.load_curated(path)

    def test_a_row_with_no_citation_raises(self, tmp_path):
        path = _csv(tmp_path, "PT,RSF.PRESS.SCORE,2026,75.4,2026-05-03,,,2026-09-22\n")
        with pytest.raises(curated_loader.CuratedFileError, match="no source_url"):
            curated_loader.load_curated(path)

    def test_an_unknown_indicator_code_raises(self, tmp_path):
        path = _csv(tmp_path, "PT,MADE.UP.CODE,2026,1.0,2026-05-03,"
                              "https://x,T,2026-09-22\n")
        with pytest.raises(curated_loader.CuratedFileError, match="not in INDICATOR_REGISTRY"):
            curated_loader.load_curated(path)

    def test_a_curated_row_cannot_shadow_a_fetched_indicator(self, tmp_path):
        """Otherwise a hand-typed number quietly overrides the World Bank."""
        path = _csv(tmp_path, "PT,FP.CPI.TOTL.ZG,2024,3.0,2025-06-01,"
                              "https://x,T,2026-09-22\n")
        with pytest.raises(curated_loader.CuratedFileError, match="not curated"):
            curated_loader.load_curated(path)

    def test_several_years_become_a_series_with_the_freshest_on_top(self, tmp_path):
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

    def test_a_country_with_no_rows_gets_an_empty_dict(self, tmp_path):
        path = _csv(tmp_path, "PT,RSF.PRESS.SCORE,2026,75.4,2026-05-03,"
                              "https://rsf.org,T,2026-09-22\n")
        assert curated_loader.load_for_country("DE", path) == {}


# ---------------------------------------------------------------------------
# The curated build: what stops a transcription that looks fine.
# ---------------------------------------------------------------------------

from backend.data_fetching import curated_build  # noqa: E402
from backend.util import constants as _consts  # noqa: E402


class TestCuratedBuildGuards:
    """The failure mode here is not a crash. It is a file that loads cleanly and
    is wrong — one column copied over another, or a step that drops rows."""


    def test_no_roster_country_is_mapped_twice(self):
        """Two OECD names pointing at one ISO-2 would silently overwrite."""
        iso2s = list(curated_build.PISA_NAME_TO_ISO2.values())
        dupes = {i for i in iso2s if iso2s.count(i) > 1}
        # Only deliberate spelling variants of the same country may repeat.
        for iso2 in dupes:
            names = [n for n, v in curated_build.PISA_NAME_TO_ISO2.items() if v == iso2]
            assert len(names) == 2, f"{iso2} mapped from {names}"

    def test_every_mapped_code_is_in_the_roster(self):
        roster = {c["iso2"] for c in _consts.COUNTRY_ROSTER}
        for name, iso2 in curated_build.PISA_NAME_TO_ISO2.items():
            assert iso2 in roster, f"{name} -> {iso2} is not in the roster"


    def test_the_committed_press_freedom_series_starts_at_the_methodology_change(self):
        """RSF rebuilt its methodology for the 2022 edition, which assesses 2021;
        an earlier edition in the file would read as a trend and be a change
        of instrument. Read from the committed file the payload loads."""
        series = [v["RSF.PRESS.SCORE"]["series"] for v in curated_loader.load_curated().values()
                  if "RSF.PRESS.SCORE" in v]
        assert min(min(s) for s in series) == min(curated_build.RSF_YEARS) + curated_build.RSF_PERIOD_OFFSET == 2021


class TestCuratedFileAsCommitted:
    """The file in the repo, read by the loader that the payload uses."""

    def test_it_loads_and_covers_the_whole_roster_for_press_freedom(self):
        rows = curated_loader.load_curated()
        roster = [c["iso2"] for c in _consts.COUNTRY_ROSTER]
        missing = [i for i in roster if "RSF.PRESS.SCORE" not in rows.get(i, {})]
        assert missing == [], f"no press-freedom score for {missing}"

    def test_press_freedom_carries_enough_history_to_have_a_direction(self):
        """Two points is a line. `information` was the thinnest ledger; a single
        observation would have left it with a level and no trajectory."""
        rows = curated_loader.load_curated()
        assert len(rows["PT"]["RSF.PRESS.SCORE"]["series"]) >= 3

    def test_absent_pisa_countries_are_absent_rather_than_interpolated(self):
        rows = curated_loader.load_curated()
        for iso2 in ("CN", "KW", "RU"):
            assert "OECD.PISA.MEAN" not in rows.get(iso2, {}), iso2

    def test_every_row_carries_a_citation_and_a_retrieval_date(self):
        rows = curated_loader.load_curated()
        for iso2, by_code in rows.items():
            for code, row in by_code.items():
                assert row["source_url"].startswith("http"), (iso2, code)
                assert row["source_table"], (iso2, code)
                assert row["retrieved_at"], (iso2, code)

    def test_every_as_of_is_a_plausible_publication_date(self):
        """The same invariant the panel indicators are held to."""
        from backend.util import vintage
        import datetime as d

        rows = curated_loader.load_curated()
        for iso2, by_code in rows.items():
            for code, row in by_code.items():
                source = _consts.INDICATOR_REGISTRY[code]["source"]
                as_of = d.date.fromisoformat(row["as_of"])
                assert vintage.is_plausible(as_of, source, row["period"]), \
                    f"{iso2} {code}: as_of {as_of} vs period {row['period']}"


# ---------------------------------------------------------------------------
# Structural facts: read before a single number.
# ---------------------------------------------------------------------------

from backend.data_fetching import structural_facts  # noqa: E402


class TestMonetaryRegime:
    def test_every_roster_country_has_a_declared_regime(self):
        """A country whose monetary regime is unstated has its whole payload
        read against a guess about how its economy works."""
        roster = {c["iso2"] for c in _consts.COUNTRY_ROSTER}
        assert set(_consts.MONETARY_REGIME) == roster

    def test_the_euro_area_has_no_monetary_sovereignty(self):
        """The policy rate is set in Frankfurt for the whole area."""
        for iso2 in ("PT", "DE", "IE", "GR"):
            assert _consts.MONETARY_REGIME[iso2]["sovereignty"] == "none", iso2

    def test_a_currency_board_is_not_the_same_as_a_peg(self):
        """Hong Kong's base is fully backed and the rate defended mechanically;
        a conventional peg leaves more room and more ways to fail."""
        assert _consts.MONETARY_REGIME["HK"]["sovereignty"] == "none"
        assert _consts.MONETARY_REGIME["SA"]["sovereignty"] == "constrained"
        assert _consts.MONETARY_REGIME["HK"]["regime"] != _consts.MONETARY_REGIME["SA"]["regime"]

    def test_a_heavily_managed_float_still_counts_as_sovereign(self):
        """The instrument is theirs, whatever they choose to do with it."""
        for iso2 in ("TR", "EG", "IN"):
            assert _consts.MONETARY_REGIME[iso2]["sovereignty"] == "full", iso2

    def test_every_sovereignty_value_is_one_of_three(self):
        allowed = {"full", "constrained", "none"}
        for iso2, spec in _consts.MONETARY_REGIME.items():
            assert spec["sovereignty"] in allowed, iso2
            assert spec["regime"], iso2


class TestStructuralFactsAsCommitted:
    def test_the_file_covers_the_whole_roster(self):
        facts = structural_facts.load()
        roster = {c["iso2"] for c in _consts.COUNTRY_ROSTER}
        assert set(facts) == roster

    def test_every_country_carries_region_income_and_regime(self):
        for iso2, f in structural_facts.load().items():
            for field in ("region", "income_group", "regime", "sovereignty"):
                assert f.get(field), (iso2, field)

    def test_taiwan_is_classified_from_the_declared_fallback_not_dropped(self):
        """It is not a World Bank member. A country with no structural facts at
        all would have the rest of its payload read against nothing."""
        tw = structural_facts.for_country("TW")
        assert tw["region"] == "East Asia & Pacific"
        assert "not a World Bank member" in tw["classification_source"]

    def test_the_classification_source_is_recorded_per_country(self):
        pt = structural_facts.for_country("PT")
        assert pt["classification_source"] == "World Bank country classification"

    def test_an_absent_file_is_silent_rather_than_fatal(self, tmp_path):
        assert structural_facts.load(tmp_path / "nothing.json") == {}

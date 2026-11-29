"""The backend's pure utilities, from the side of whoever reads their output.

The supervisor's due-check, the content hash that keys every stored body,
period ends, `as_of`, and the direction words the payload carries. No
network, no database, no model.

The characterization tests of the pre-v2.0 ETL helpers (`_to_utc_iso`,
`_parse_date_for_sort`, recorded in `characterization.json`) were deleted in
step 7b: the first only formats the run's start and finish banners, and the
second has had no production caller since `_rank_ids_by` was deleted, so the
mixed-timezone behaviour it pinned is unreachable.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

# --- the supervisor's ETL due-check -------------------------------------------
#
# Consumer-side tests: they assert that the stored snapshot date is *read* and
# acted on, not that anything was written. The decision is the whole point of
# the guard, so the decision is what is pinned.

from datetime import date, timedelta  # noqa: E402


def _supervisor(monkeypatch, stored):
    """A Supervisor whose database returns `stored` (a date, None, or an Exception)."""
    from backend.data_upsert import data_push
    from backend.util import supervisor as sup

    def fake_read():
        if isinstance(stored, Exception):
            raise stored
        return stored

    monkeypatch.setattr(data_push, "read_latest_snapshot_date", fake_read)
    return sup.Supervisor(), sup


NOW = datetime(2026, 9, 22, 12, 0, tzinfo=timezone.utc)


def test_etl_is_due_when_the_database_is_empty(monkeypatch):
    """A fresh deploy against an empty database runs immediately."""
    s, _ = _supervisor(monkeypatch, None)
    assert s.etl_is_due(NOW) is True


@pytest.mark.parametrize(
    "age_days, expected",
    [
        (0, False),   # ran today
        (1, False),
        (7, False),   # exactly at the threshold is not yet stale
        (8, True),    # a missed week
        (40, True),   # the machine was off for a month
    ],
)
def test_etl_due_follows_the_age_of_the_stored_ratings(monkeypatch, age_days, expected):
    s, _ = _supervisor(monkeypatch, NOW.date() - timedelta(days=age_days))
    assert s.etl_is_due(NOW) is expected


def test_a_database_error_skips_the_tick_rather_than_running_the_etl(monkeypatch):
    """Not knowing the age is not a reason to spend money."""
    s, _ = _supervisor(monkeypatch, RuntimeError("connection refused"))
    assert s.etl_is_due(NOW) is False


def test_attempts_are_capped_per_day(monkeypatch):
    """A persistently failing ETL retries, but does not hammer the paid APIs."""
    s, sup = _supervisor(monkeypatch, None)  # always due
    for _ in range(sup.MAX_ETL_ATTEMPTS_PER_DAY):
        assert s.etl_is_due(NOW) is True
        s._record_attempt(NOW.date())
    assert s.etl_is_due(NOW) is False, "cap did not engage"

    tomorrow = NOW + timedelta(days=1)
    assert s.etl_is_due(tomorrow) is True, "cap did not reset the next day"


# --- the supervisor's alert and --once (step 7c) ------------------------------


def _alerting(monkeypatch, *, last, scored, etl=None):
    """A Supervisor over a fake database; returns it with the ledger rows it writes."""
    from backend.data_upsert import data_push, store
    from backend.util import pipeline
    from backend.util import supervisor as sup

    rows = []
    monkeypatch.setattr(data_push, "read_latest_snapshot_date", lambda: last)
    monkeypatch.setattr(data_push, "read_scored_on", lambda d: set(scored))
    monkeypatch.setattr(store, "write_ledger", lambda **kw: rows.append(kw))
    monkeypatch.setattr(pipeline, "run_etl", etl or (lambda: None))
    s = sup.Supervisor()
    monkeypatch.setattr(s.prices, "load_state", lambda: None)
    monkeypatch.setattr(s.prices, "tick", lambda now: None)
    return s, rows


def _roster():
    from backend.util import constants
    return [c["iso2"] for c in constants.COUNTRY_ROSTER]


def test_once_exits_clean_without_running_when_the_week_is_not_due(monkeypatch):
    """Six days in seven: read the dates, spend nothing, write nothing, exit 0."""
    ran = []
    s, rows = _alerting(monkeypatch, last=NOW.date() - timedelta(days=2), scored=_roster(),
                        etl=lambda: ran.append(1))
    assert s.run_once(NOW) == 0
    assert ran == [] and rows == []


def test_a_due_week_that_leaves_countries_unscored_is_an_alert(monkeypatch):
    """run_etl catches each country's failure, so 'finished' is not 'complete'."""
    roster = _roster()
    s, rows = _alerting(monkeypatch, last=NOW.date(), scored=roster[2:])
    monkeypatch.setattr(s, "etl_is_due", lambda now: True)
    assert s.run_once(NOW) == 1
    assert [r["job_type"] for r in rows] == ["alert"]
    assert rows[0]["status"] == "error"
    assert rows[0]["detail"]["unscored"] == roster[:2]


def test_a_due_week_that_scores_everyone_is_not_an_alert(monkeypatch):
    s, rows = _alerting(monkeypatch, last=NOW.date(), scored=_roster())
    monkeypatch.setattr(s, "etl_is_due", lambda now: True)
    assert s.run_once(NOW) == 0
    assert rows == []


@pytest.mark.parametrize("last", [None, NOW.date() - timedelta(days=9)])
def test_no_snapshot_newer_than_eight_days_is_an_alert(monkeypatch, last):
    """The ETL failed, or never got to run: the gap that cost two weeks in November."""
    s, rows = _alerting(monkeypatch, last=last, scored=[])
    monkeypatch.setattr(s, "etl_is_due", lambda now: False)  # e.g. the attempt cap
    assert s.run_once(NOW) == 1
    assert rows[0]["detail"]["kind"] == "stale"


def test_eight_days_is_not_yet_stale(monkeypatch):
    s, rows = _alerting(monkeypatch, last=NOW.date() - timedelta(days=8), scored=[])
    monkeypatch.setattr(s, "etl_is_due", lambda now: False)
    assert s.run_once(NOW) == 0 and rows == []


def test_etl_countries_refuses_a_code_outside_the_roster():
    """run_etl filters by `only`, so a typo would run nothing and exit cleanly."""
    from backend import main

    assert main.etl_selection(False, ["pt", "us"]) == ["PT", "US"]
    assert main.etl_selection(False, None) is None
    with pytest.raises(SystemExit):
        main.etl_selection(False, ["XX"])
    with pytest.raises(SystemExit):
        main.etl_selection(True, ["PT"])


# ---------------------------------------------------------------------------
# Content hashing — the one place a cache key is computed.
# ---------------------------------------------------------------------------


class TestContentHash:
    """Two call sites that normalise differently give one article two hashes, the
    cache misses forever, and the bill looks like a cache that is working."""


    def test_reflowed_whitespace_is_the_same_article(self):
        """A re-scrape that rewraps a paragraph must not pay for a second digest."""
        from backend.util.hashing import content_hash

        assert content_hash("a  b\n\nc\t d ") == content_hash("a b c d")

    def test_a_non_breaking_space_is_the_same_article(self):
        from backend.util.hashing import content_hash

        assert content_hash("EUR 15bn") == content_hash("EUR 15bn")

    def test_case_is_not_collapsed(self):
        """A digest of shouting is not a digest of the same words spoken."""
        from backend.util.hashing import content_hash

        assert content_hash("US SANCTIONS LIFTED") != content_hash("us sanctions lifted")

    def test_added_words_are_a_different_article(self):
        from backend.util.hashing import content_hash

        assert content_hash("a b c") != content_hash("a b c d")

    def test_none_is_refused_rather_than_hashed(self):
        """Hashing the string 'None' would be a cache key that silently collides."""
        from backend.util.hashing import content_hash

        with pytest.raises(TypeError):
            content_hash(None)

    def test_the_normalised_text_is_inspectable(self):
        """A cache key you cannot see the input of is unauditable."""
        from backend.util.hashing import content_hash, normalize

        assert normalize("  a   b  ") == "a b"
        assert content_hash("  a   b  ") == content_hash(normalize("  a   b  "))


# ---------------------------------------------------------------------------
# `as_of` — when a number became knowable.
# ---------------------------------------------------------------------------

import datetime as _dt  # noqa: E402

from backend.util import constants as _constants, trends as _trends, vintage as _vintage  # noqa: E402


class TestPeriodEnd:
    def test_a_year_ends_on_the_last_day_of_it(self):
        assert _vintage.period_end(2024) == _dt.date(2024, 12, 31)
        assert _vintage.period_end("2024") == _dt.date(2024, 12, 31)

    def test_a_quarter_ends_at_its_quarter(self):
        assert _vintage.period_end("2024-05-15", "Q") == _dt.date(2024, 6, 30)

    def test_a_month_ends_at_its_month_including_february(self):
        assert _vintage.period_end("2024-02-03", "M") == _dt.date(2024, 2, 29)

    def test_an_unreadable_period_raises_rather_than_guessing(self):
        with pytest.raises(ValueError):
            _vintage.period_end("sometime last year")


class TestAsOf:
    def test_a_source_that_publishes_a_date_is_believed(self):
        as_of, scheme = _vintage.as_of_for(
            "OECD PISA", 2022, published="2023-12-05"
        )
        assert as_of == _dt.date(2023, 12, 5)
        assert scheme == _vintage.SOURCE_PUBLISHED

    def test_a_source_that_publishes_no_date_gets_its_declared_lag(self):
        as_of, scheme = _vintage.as_of_for("World Bank WDI", 2024)
        assert scheme == _vintage.LAG_ESTIMATE
        assert as_of > _dt.date(2024, 12, 31)

    def test_the_scheme_travels_with_the_date(self):
        """A measured date and a derived one must be distinguishable downstream."""
        _, a = _vintage.as_of_for("World Bank WDI", 2024)
        _, b = _vintage.as_of_for("World Bank WDI", 2024, published="2026-06-01")
        assert a != b

    def test_an_undeclared_source_raises_rather_than_assuming_no_lag(self):
        """Defaulting to zero lag is the fetch-clock bug wearing a different hat."""
        with pytest.raises(KeyError, match="no publication lag declared"):
            _vintage.as_of_for("Some Ministry Nobody Dated", 2024)


class TestAsOfInvariant:
    """The test that would have caught the fetch-clock bug on day one."""

    def test_as_of_never_precedes_the_period_it_describes(self):
        assert not _vintage.is_plausible(
            _dt.date(2024, 6, 1), "World Bank WDI", 2024
        )

    def test_as_of_never_exceeds_period_end_plus_the_declared_lag(self):
        """A 2019 figure stamped with today's date — which is exactly what the
        fetch clock produced — is not a plausible publication date."""
        assert not _vintage.is_plausible(
            _dt.date(2026, 9, 22), "World Bank WDI", 2019
        )


    def test_every_registry_source_produces_a_plausible_date(self):
        for code, spec in _constants.INDICATOR_REGISTRY.items():
            for year in (2019, 2022, 2024):
                as_of, _ = _vintage.as_of_for(spec["source"], year, freq=spec["freq"])
                assert _vintage.is_plausible(as_of, spec["source"], year, spec["freq"]), \
                    f"{code} @ {year}"


# ---------------------------------------------------------------------------
# Trajectory — computed here so the model does not do arithmetic in its head.
# ---------------------------------------------------------------------------


class TestDirection:

    def test_a_clear_fall_is_falling(self):
        assert _trends.direction_of([20.0, 15.0, 10.0, 8.0, 7.0]) == "falling"

    def test_movement_inside_the_band_is_flat(self):
        assert _trends.direction_of([5.0, 5.1, 4.95, 5.05, 5.02]) == "flat"

    def test_two_points_are_a_line_not_a_trend(self):
        assert _trends.direction_of([1.0, 9.0]) == "unknown"

    def test_gaps_do_not_stop_a_direction_being_read(self):
        assert _trends.direction_of([2.0, None, 5.0, None, 9.0]) == "rising"

    def test_nothing_observed_is_unknown_not_flat(self):
        """`flat` is a claim about the country; `unknown` is a claim about us."""
        assert _trends.direction_of([None, None, None, None, None]) == "unknown"


class TestAnnualHistory:
    def test_a_missing_year_is_present_and_empty_rather_than_absent(self):
        """A filled gap is a number the model treats as measured, and it never
        was; a shortened window hides that the gap existed."""
        got = _trends.describe({2022: 1.0, 2024: 3.0}, latest_year=2024)
        years = [h["year"] for h in got["history"]]
        assert years == [2020, 2021, 2022, 2023, 2024]
        assert got["history"][3]["value"] == "unknown"
        assert got["missing"] == 3

    def test_nothing_is_interpolated(self):
        got = _trends.describe({2020: 0.0, 2024: 100.0}, latest_year=2024)
        values = [h["value"] for h in got["history"]]
        assert values == [0.0, "unknown", "unknown", "unknown", 100.0]

    def test_acceleration_needs_enough_points_to_claim(self):
        assert _trends.describe({2023: 1.0, 2024: 2.0}, latest_year=2024)["accelerating"] is None

    def test_a_steepening_rise_is_accelerating(self):
        got = _trends.describe(
            {2020: 1.0, 2021: 2.0, 2022: 3.0, 2023: 8.0, 2024: 20.0}, latest_year=2024
        )
        assert got["direction"] == "rising"
        assert got["accelerating"] is True


# --- the quality report's first line (step 7c) --------------------------------


@pytest.mark.parametrize("last, expected", [
    (date(2026, 11, 29), "0 days since the last complete week (2026-11-29, 48/48 scored)"),
    (date(2026, 11, 28), "1 day since the last complete week"),
    (None, "last complete week: none yet"),
])
def test_the_quality_report_opens_with_days_since_the_last_complete_week(monkeypatch, last, expected):
    from backend.data_upsert import data_push
    from backend.llm import quality_report

    seen = {}

    def fake(roster):
        seen["roster"] = roster
        return last

    monkeypatch.setattr(data_push, "read_last_complete_week", fake)
    line = quality_report.completeness_line(date(2026, 11, 29))
    assert expected in line
    assert len(seen["roster"]) == 48


# --- the step 7c week report reads the log and compares without a database ----


def test_week_report_reads_the_story_count_from_the_gate_line(tmp_path):
    from backend.llm import step7c_week
    log = tmp_path / "etl.log"
    log.write_text("[gate] AU: 41 relevant in 33 stories, 8 set aside as the same story\n"
                   "[gate] AU: 41 candidates -> 30 relevant -> 20 selected\n", encoding="utf-8")
    assert step7c_week._log(str(log)) == {"AU": {"stories": 33}}


def test_prod_minus_dev_names_the_reason(tmp_path, monkeypatch):
    import json as _json
    from backend.llm import step7c_week
    monkeypatch.setattr(step7c_week, "OUT_DIR", tmp_path)
    led = {k: {"news": 10, "data": 10, "score": 10, "mode": "both"} for k in step7c_week.LEDGERS}

    def row(score, urls, q):
        return {"score_12m": score, "selected_urls": urls, "questions": q, "ledgers": led,
                "data_only": 20.0, "git_sha": "abc"}

    same = [f"u{i}" for i in range(10)]
    prod = {"AA": row(30, same, {"E1": 2}), "BB": row(40, [f"p{i}" for i in range(10)], {"E1": 1}), "CC": row(5, same, {})}
    dev = {"AA": row(25, same, {"E1": 1}), "BB": row(35, same, {"E1": 1}), "CC": row(6, same, {})}
    for t, rows in (("prod", prod), ("dev", dev)):
        (tmp_path / f"week_{t}_2026-11-29.json").write_text(_json.dumps({"countries": rows}), encoding="utf-8")
    out = step7c_week.compare(__import__("datetime").date(2026, 11, 29))
    by = {r["iso2"]: r for r in out["rows"]}
    assert by["AA"]["reason"] == "a different vote on largely the same articles"
    assert by["BB"]["reason"] == "different articles"
    assert by["CC"]["reason"] is None
    assert [r["iso2"] for r in out["over_threshold"]] == ["AA", "BB"]

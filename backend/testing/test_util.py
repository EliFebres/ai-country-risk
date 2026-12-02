"""The backend's pure utilities, from the side of whoever reads their output.

The supervisor's due-check and alerts, the content hash, period ends, `as_of`, direction words, the week report, dates.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

# --- the supervisor's ETL due-check -------------------------------------------
#
# Consumer-side tests: they assert that the stored snapshot date is *read* and
# acted on, not that anything was written. The decision is the whole point of
# the guard, so the decision is what is pinned.

from datetime import date, timedelta  # noqa: E402


def _supervisor(monkeypatch: pytest.MonkeyPatch, stored: date | None | Exception) -> tuple[Any, Any]:
    """Return a Supervisor whose database returns `stored` (raised if an Exception), and its module."""
    from backend.data_upsert import feeds
    from backend.util import supervisor as sup

    def fake_read() -> date | None:
        if isinstance(stored, Exception):
            raise stored
        return stored

    monkeypatch.setattr(feeds, "read_latest_snapshot_date", fake_read)
    return sup.Supervisor(), sup


NOW = datetime(2026, 9, 22, 12, 0, tzinfo=timezone.utc)


def test_etl_is_due_when_the_database_is_empty(monkeypatch: pytest.MonkeyPatch) -> None:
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
def test_etl_due_follows_the_age_of_the_stored_ratings(monkeypatch: pytest.MonkeyPatch, age_days: int, expected: Any) -> None:
    s, _ = _supervisor(monkeypatch, NOW.date() - timedelta(days=age_days))
    assert s.etl_is_due(NOW) is expected


def test_a_database_error_skips_the_tick_rather_than_running_the_etl(monkeypatch: pytest.MonkeyPatch) -> None:
    """Not knowing the age is not a reason to spend money."""
    s, _ = _supervisor(monkeypatch, RuntimeError("connection refused"))
    assert s.etl_is_due(NOW) is False


def test_attempts_are_capped_per_day(monkeypatch: pytest.MonkeyPatch) -> None:
    """A persistently failing ETL retries, but does not hammer the paid APIs."""
    s, sup = _supervisor(monkeypatch, None)  # always due
    for _ in range(sup.MAX_ETL_ATTEMPTS_PER_DAY):
        assert s.etl_is_due(NOW) is True
        s._record_attempt(NOW.date())
    assert s.etl_is_due(NOW) is False, "cap did not engage"

    tomorrow = NOW + timedelta(days=1)
    assert s.etl_is_due(tomorrow) is True, "cap did not reset the next day"


# --- the supervisor's alert and --once ----------------------------------------


def _alerting(monkeypatch: pytest.MonkeyPatch, *, last: date | None, scored: list[str],
              etl: Callable[[], Any] | None = None) -> tuple[Any, list[dict[str, Any]]]:
    """Return a Supervisor over a fake database, with the ledger rows it writes.

    Args:
        monkeypatch: The test's monkeypatch.
        last: The latest stored snapshot date, or None for an empty database.
        scored: The countries scored on that date.
        etl: What `run_etl` does; nothing by default.

    Returns:
        The Supervisor and the list its ledger writes land in.
    """
    from backend.data_upsert import feeds, store
    from backend.util import pipeline
    from backend.util import supervisor as sup

    rows = []
    monkeypatch.setattr(feeds, "read_latest_snapshot_date", lambda: last)
    monkeypatch.setattr(feeds, "read_scored_on", lambda d: set(scored))
    monkeypatch.setattr(store, "write_ledger", lambda **kw: rows.append(kw))
    monkeypatch.setattr(pipeline, "run_etl", etl or (lambda: None))
    s = sup.Supervisor()
    monkeypatch.setattr(s.prices, "load_state", lambda: None)
    monkeypatch.setattr(s.prices, "tick", lambda now: None)
    return s, rows


def _roster() -> list[str]:
    """Return the roster's ISO2 codes, in roster order."""
    from backend.util import roster as _roster
    return [c["iso2"] for c in _roster.COUNTRY_ROSTER]


def test_once_exits_clean_without_running_when_the_week_is_not_due(monkeypatch: pytest.MonkeyPatch) -> None:
    """Six days in seven: read the dates, spend nothing, write nothing, exit 0."""
    ran = []
    s, rows = _alerting(monkeypatch, last=NOW.date() - timedelta(days=2), scored=_roster(),
                        etl=lambda: ran.append(1))
    assert s.run_once(NOW) == 0
    assert ran == [] and rows == []


def test_a_due_week_that_leaves_countries_unscored_is_an_alert(monkeypatch: pytest.MonkeyPatch) -> None:
    """run_etl catches each country's failure, so 'finished' is not 'complete'."""
    roster = _roster()
    s, rows = _alerting(monkeypatch, last=NOW.date(), scored=roster[2:])
    monkeypatch.setattr(s, "etl_is_due", lambda now: True)
    assert s.run_once(NOW) == 1
    assert [r["job_type"] for r in rows] == ["alert"]
    assert rows[0]["status"] == "error"
    assert rows[0]["detail"]["unscored"] == roster[:2]


def test_a_due_week_that_scores_everyone_is_not_an_alert(monkeypatch: pytest.MonkeyPatch) -> None:
    s, rows = _alerting(monkeypatch, last=NOW.date(), scored=_roster())
    monkeypatch.setattr(s, "etl_is_due", lambda now: True)
    assert s.run_once(NOW) == 0
    assert rows == []


@pytest.mark.parametrize("last", [None, NOW.date() - timedelta(days=9)])
def test_no_snapshot_newer_than_eight_days_is_an_alert(monkeypatch: pytest.MonkeyPatch, last: date | None) -> None:
    """The ETL failed, or never got to run: a silent gap can cost weeks."""
    s, rows = _alerting(monkeypatch, last=last, scored=[])
    monkeypatch.setattr(s, "etl_is_due", lambda now: False)  # e.g. the attempt cap
    assert s.run_once(NOW) == 1
    assert rows[0]["detail"]["kind"] == "stale"


def test_eight_days_is_not_yet_stale(monkeypatch: pytest.MonkeyPatch) -> None:
    s, rows = _alerting(monkeypatch, last=NOW.date() - timedelta(days=8), scored=[])
    monkeypatch.setattr(s, "etl_is_due", lambda now: False)
    assert s.run_once(NOW) == 0 and rows == []


def test_etl_countries_refuses_a_code_outside_the_roster() -> None:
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


    def test_reflowed_whitespace_is_the_same_article(self) -> None:
        """A re-scrape that rewraps a paragraph must not pay for a second digest."""
        from backend.util.hashing import content_hash

        assert content_hash("a  b\n\nc\t d ") == content_hash("a b c d")

    def test_a_non_breaking_space_is_the_same_article(self) -> None:
        from backend.util.hashing import content_hash

        assert content_hash("EUR 15bn") == content_hash("EUR 15bn")

    def test_case_is_not_collapsed(self) -> None:
        """A digest of shouting is not a digest of the same words spoken."""
        from backend.util.hashing import content_hash

        assert content_hash("US SANCTIONS LIFTED") != content_hash("us sanctions lifted")

    def test_added_words_are_a_different_article(self) -> None:
        from backend.util.hashing import content_hash

        assert content_hash("a b c") != content_hash("a b c d")

    def test_none_is_refused_rather_than_hashed(self) -> None:
        """Hashing the string 'None' would be a cache key that silently collides."""
        from backend.util.hashing import content_hash

        with pytest.raises(TypeError):
            content_hash(None)

    def test_the_normalised_text_is_inspectable(self) -> None:
        """A cache key you cannot see the input of is unauditable."""
        from backend.util.hashing import content_hash, normalize

        assert normalize("  a   b  ") == "a b"
        assert content_hash("  a   b  ") == content_hash(normalize("  a   b  "))


# ---------------------------------------------------------------------------
# `as_of` — when a number became knowable.
# ---------------------------------------------------------------------------

import datetime as _dt  # noqa: E402

from backend.llm import scorer_payload as _scorer_payload  # noqa: E402
from backend.util import indicators, vintage as _vintage  # noqa: E402


class TestPeriodEnd:
    def test_a_year_ends_on_the_last_day_of_it(self) -> None:
        assert _vintage.period_end(2024) == _dt.date(2024, 12, 31)
        assert _vintage.period_end("2024") == _dt.date(2024, 12, 31)

    def test_a_quarter_ends_at_its_quarter(self) -> None:
        assert _vintage.period_end("2024-05-15", "Q") == _dt.date(2024, 6, 30)

    def test_a_month_ends_at_its_month_including_february(self) -> None:
        assert _vintage.period_end("2024-02-03", "M") == _dt.date(2024, 2, 29)

    def test_an_unreadable_period_raises_rather_than_guessing(self) -> None:
        with pytest.raises(ValueError):
            _vintage.period_end("sometime last year")


class TestAsOf:
    def test_a_source_that_publishes_a_date_is_believed(self) -> None:
        as_of, scheme = _vintage.as_of_for(
            "OECD PISA", 2022, published="2023-12-05"
        )
        assert as_of == _dt.date(2023, 12, 5)
        assert scheme == _vintage.SOURCE_PUBLISHED

    def test_a_source_that_publishes_no_date_gets_its_declared_lag(self) -> None:
        as_of, scheme = _vintage.as_of_for("World Bank WDI", 2024)
        assert scheme == _vintage.LAG_ESTIMATE
        assert as_of > _dt.date(2024, 12, 31)

    def test_the_scheme_travels_with_the_date(self) -> None:
        """A measured date and a derived one must be distinguishable downstream."""
        _, a = _vintage.as_of_for("World Bank WDI", 2024)
        _, b = _vintage.as_of_for("World Bank WDI", 2024, published="2026-06-01")
        assert a != b

    def test_an_undeclared_source_raises_rather_than_assuming_no_lag(self) -> None:
        """Defaulting to zero lag would stamp a value with the fetch clock under another name."""
        with pytest.raises(KeyError, match="no publication lag declared"):
            _vintage.as_of_for("Some Ministry Nobody Dated", 2024)


class TestAsOfInvariant:
    """A value's `as_of` is when it became knowable, never when it was fetched."""

    def test_as_of_never_precedes_the_period_it_describes(self) -> None:
        assert not _vintage.is_plausible(
            _dt.date(2024, 6, 1), "World Bank WDI", 2024
        )

    def test_as_of_never_exceeds_period_end_plus_the_declared_lag(self) -> None:
        """A 2019 figure stamped with today's date (the fetch clock) is not a plausible publication date."""
        assert not _vintage.is_plausible(
            _dt.date(2026, 9, 22), "World Bank WDI", 2019
        )


    def test_every_registry_source_produces_a_plausible_date(self) -> None:
        for code, spec in indicators.INDICATOR_REGISTRY.items():
            for year in (2019, 2022, 2024):
                as_of, _ = _vintage.as_of_for(spec["source"], year, freq=spec["freq"])
                assert _vintage.is_plausible(as_of, spec["source"], year, spec["freq"]), \
                    f"{code} @ {year}"


# ---------------------------------------------------------------------------
# Trajectory — computed here so the model does not do arithmetic in its head.
# ---------------------------------------------------------------------------


class TestDirection:

    def test_a_clear_fall_is_falling(self) -> None:
        assert _scorer_payload.direction_of([20.0, 15.0, 10.0, 8.0, 7.0]) == "falling"

    def test_movement_inside_the_band_is_flat(self) -> None:
        assert _scorer_payload.direction_of([5.0, 5.1, 4.95, 5.05, 5.02]) == "flat"

    def test_two_points_are_a_line_not_a_trend(self) -> None:
        assert _scorer_payload.direction_of([1.0, 9.0]) == "unknown"

    def test_gaps_do_not_stop_a_direction_being_read(self) -> None:
        assert _scorer_payload.direction_of([2.0, None, 5.0, None, 9.0]) == "rising"

    def test_nothing_observed_is_unknown_not_flat(self) -> None:
        """`flat` is a claim about the country; `unknown` is a claim about us."""
        assert _scorer_payload.direction_of([None, None, None, None, None]) == "unknown"


class TestAnnualHistory:
    def test_a_missing_year_is_present_and_empty_rather_than_absent(self) -> None:
        """A filled gap is a number the model treats as measured, and it never
        was; a shortened window hides that the gap existed."""
        got = _scorer_payload.describe({2022: 1.0, 2024: 3.0}, latest_year=2024)
        years = [h["year"] for h in got["history"]]
        assert years == [2020, 2021, 2022, 2023, 2024]
        assert got["history"][3]["value"] == "unknown"
        assert got["missing"] == 3

    def test_nothing_is_interpolated(self) -> None:
        got = _scorer_payload.describe({2020: 0.0, 2024: 100.0}, latest_year=2024)
        values = [h["value"] for h in got["history"]]
        assert values == [0.0, "unknown", "unknown", "unknown", 100.0]

    def test_acceleration_needs_enough_points_to_claim(self) -> None:
        assert _scorer_payload.describe({2023: 1.0, 2024: 2.0}, latest_year=2024)["accelerating"] is None

    def test_a_steepening_rise_is_accelerating(self) -> None:
        got = _scorer_payload.describe(
            {2020: 1.0, 2021: 2.0, 2022: 3.0, 2023: 8.0, 2024: 20.0}, latest_year=2024
        )
        assert got["direction"] == "rising"
        assert got["accelerating"] is True


# --- the quality report's first line ------------------------------------------


@pytest.mark.parametrize("last, expected", [
    (date(2026, 11, 29), "0 days since the last complete week (2026-11-29, 48/48 scored)"),
    (date(2026, 11, 28), "1 day since the last complete week"),
    (None, "last complete week: none yet"),
])
def test_the_quality_report_opens_with_days_since_the_last_complete_week(monkeypatch: pytest.MonkeyPatch, last: date | None, expected: Any) -> None:
    from backend.data_upsert import feeds
    from backend.llm import quality_report

    seen = {}

    def fake(roster: list[str]) -> date | None:
        seen["roster"] = roster
        return last

    monkeypatch.setattr(feeds, "read_last_complete_week", fake)
    line = quality_report.completeness_line(date(2026, 11, 29))
    assert expected in line
    assert len(seen["roster"]) == 48


# --- the week report reads the log and names its files by date ----------------


def test_week_report_reads_the_story_count_from_the_gate_line(tmp_path: Path) -> None:
    from backend.data_upsert import week_report
    log = tmp_path / "etl.log"
    log.write_text("[gate] AU: 41 relevant in 33 stories, 8 set aside as the same story\n"
                   "[gate] AU: 41 candidates -> 30 relevant -> 20 selected\n", encoding="utf-8")
    assert week_report._log(str(log)) == {"AU": {"stories": 33}}


def test_the_week_report_writes_week_date_json_and_md(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import json as _json
    from backend.data_upsert import week_report
    from backend.util import db
    monkeypatch.setattr(week_report, "OUT_DIR", tmp_path)
    monkeypatch.setattr(db, "announce", lambda: ("h", "neondb"))
    seen = []
    monkeypatch.setattr(week_report, "week", lambda d, log: seen.append((d, log)) or
                        {"run_date": d.isoformat(), "countries": {}, "unscored": []})
    week_report.run_week_report("2026-11-29", log="run.log")
    assert seen == [(__import__("datetime").date(2026, 11, 29), "run.log")]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["week_2026-11-29.json", "week_2026-11-29.md"]
    assert _json.loads((tmp_path / "week_2026-11-29.json").read_text(encoding="utf-8"))["run_date"] == "2026-11-29"
    assert (tmp_path / "week_2026-11-29.md").read_text(encoding="utf-8").startswith("# 2026-11-29: 0 scored")


# --- util/dates ---------------------------------------------------------------

_EST = _dt.timezone(_dt.timedelta(hours=-5))


@pytest.mark.parametrize("value, expected", [
    (None, None),
    ("", None),
    ("2026-11-2", None),
    ("2026-11-29", _dt.date(2026, 11, 29)),
    ("2026-11-29T23:59:59Z", _dt.date(2026, 11, 29)),
    ("2026-11-29T23:59:59+05:00", _dt.date(2026, 11, 29)),
    ("  2026-11-29", None),
    ("2026-02-30", None),
    ("garbage!!!!", None),
    (20261129, None),
    (_dt.date(2026, 11, 29), _dt.date(2026, 11, 29)),
    (_dt.datetime(2026, 11, 29, 23, 30), _dt.date(2026, 11, 29)),
    (_dt.datetime(2026, 11, 29, 23, 30, tzinfo=_EST), _dt.date(2026, 11, 29)),
])
def test_to_date_takes_a_date_a_datetime_or_an_iso_prefix_and_nothing_else(value: Any, expected: Any) -> None:
    """A datetime gives its own date, never converted to UTC; a string gives
    the date of its first ten characters, or None."""
    from backend.util.dates import to_date

    got = to_date(value)
    assert got == expected and type(got) is type(expected)


def test_the_utc_minute_stamp_reads_a_naive_datetime_as_utc() -> None:
    from backend.util.dates import utc_minute_stamp

    assert utc_minute_stamp(_dt.datetime(2026, 11, 29, 23, 30, 59)) == "2026-11-29T23:30Z"
    assert utc_minute_stamp(_dt.datetime(2026, 11, 29, 23, 30, tzinfo=_EST)) == "2026-11-30T04:30Z"

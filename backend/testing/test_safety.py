"""The guards that keep a run from writing the wrong thing, or paying for nothing.

Each from the side it protects: provenance, schema drift, production by accident, re-runs, the cap, the read-only role.
"""

from __future__ import annotations

import contextlib
import datetime as dt
from collections.abc import Callable
from pathlib import Path
from typing import Any, NoReturn

import pytest

import conftest
import support
from backend.data_upsert import schema, store
from backend.data_fetching import panels
from backend.llm import assemble
from backend.news_fetching import gather
from backend.util import db, pipeline

RUN = dt.date(2026, 11, 29)
STAMPS = {"prompt_version": "pv1", "data_version": "dv1", "scoring_model": "gpt-6-luna", "digest_model": "gpt-6-luna",
          "gate_model": "gpt-6-luna", "git_sha": "abc123", "payload_fingerprint": "fp1",
          "scorer_input_sha256": "in1", "scoring_params": "gpt-6-luna@low;t=0"}


def _snapshot(**over: Any) -> dict[str, Any]:
    """Return a stamped `risk_snapshot` row for PT on `RUN`, `over` applied."""
    return {"country_iso2": "PT", "run_date": RUN, "score_12m": 40, "score_3m": 41,
            "manifest": {"census": {}}, **STAMPS, **over}


def _stored(con: Any, cols: list[str]) -> tuple | None:
    """Return the stored PT snapshot's `cols`."""
    return con.execute(f"SELECT {', '.join(cols)} FROM risk_snapshot WHERE country_iso2 = 'PT'").fetchone()


def test_the_stamped_fields_are_how_a_row_was_produced() -> None:
    assert set(schema.STAMPED_FIELDS) == set(STAMPS)


@pytest.mark.parametrize("field", sorted(STAMPS))
def test_a_stamp_once_written_refuses_a_different_value(monkeypatch: pytest.MonkeyPatch, field: str) -> None:
    con = support.duck_db(monkeypatch, "risk_snapshot")
    store.upsert_snapshot(_snapshot())
    store.upsert_snapshot(_snapshot(score_12m=42))          # same stamps: a re-write is allowed
    assert _stored(con, ["score_12m"]) == (42,)
    with pytest.raises(store.StampConflict):
        store.upsert_snapshot(_snapshot(**{field: "something else"}))
    assert _stored(con, [field]) == (STAMPS[field],)


def test_a_stamp_left_empty_may_be_filled_in_later(monkeypatch: pytest.MonkeyPatch) -> None:
    con = support.duck_db(monkeypatch, "risk_snapshot")
    store.upsert_snapshot(_snapshot(git_sha=None))
    store.upsert_snapshot(_snapshot())
    assert _stored(con, ["git_sha"]) == ("abc123",)


def test_a_snapshot_with_no_manifest_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    support.duck_db(monkeypatch, "risk_snapshot")
    with pytest.raises(ValueError):
        store.upsert_snapshot(_snapshot(manifest=None))


def _outlook(**over: Any) -> dict[str, Any]:
    """Return a stamped `country_outlook` row for PT on `RUN`, `over` applied."""
    h ={"direction": "flat", "score_low": 35, "score_high": 45, "p_band": {"low": 0.1, "elevated": 0.8, "high": 0.1}}
    return {"country_iso2": "PT", "run_date": RUN, "horizon_4w": h, "horizon_12w": h,
            "ledger_direction": {}, "drivers": [], "manifest": {"payload": {}},
            "outlook_prompt_version": "op1", "outlook_model": "gpt-6-luna", "git_sha": "abc123",
            "payload_fingerprint": "ofp", "lessons_version": "l1", **over}


@pytest.mark.parametrize("field", schema.OUTLOOK_STAMPED_FIELDS)
def test_an_outlook_stamp_refuses_a_different_value(monkeypatch: pytest.MonkeyPatch, field: str) -> None:
    support.duck_db(monkeypatch, "country_outlook")
    store.write_outlook(_outlook())
    with pytest.raises(store.StampConflict):
        store.write_outlook(_outlook(**{field: "something else"}))


# --- Schema drift -----------------------------------------------------------

def _drifted_cursor(table: str, drop: tuple[str, ...] = (), add: tuple[str, ...] = (),
                    key: list[str] | None = None) -> support.FakeCursor:
    """Return a cursor whose catalogue shows `table` with columns dropped or added, or another key."""
    def columns(sql: str, params: Any) -> list[tuple[str]]:
        if params and params[0] == table:
            cols = [c for c in schema.expected_columns(schema.TABLES[table]) if c not in drop] + list(add)
            return [(c,) for c in cols]
        return []

    def keys(sql: str, params: Any) -> list[tuple[str]]:
        name = params[0].split(".", 1)[1]
        want = schema.expected_primary_key(schema.TABLES[name])
        return [(c,) for c in (key if name == table and key is not None else want)]

    return support.FakeCursor({"information_schema.columns": columns, "pg_index": keys,
                               "to_regclass": [(None,)]})


@pytest.mark.parametrize("change", [
    {"drop": ("manifest",)},
    {"add": ("legacy_score",)},
    {"key": ["country_iso2"]},
])
def test_bootstrap_refuses_a_table_in_the_wrong_shape(change: dict[str, Any]) -> None:
    cur = _drifted_cursor("risk_snapshot", **change)
    with pytest.raises(schema.SchemaDrift):
        schema.bootstrap(support.FakeConn(cur))
    assert not cur.sql("CREATE TABLE")            # nothing was created over it


def test_bootstrap_on_an_absent_table_is_not_drift() -> None:
    assert schema.drift(support.FakeCursor({"pg_index": []})) == {}


# --- Which database ---------------------------------------------------------

OWNER_URL = "postgresql://owner:s3cret@ep-x.c-8.example.neon.tech/neondb?sslmode=require"


@pytest.mark.parametrize("value", [None, "", "   "])
def test_an_unset_or_empty_database_url_fails_before_connecting(monkeypatch: pytest.MonkeyPatch, value: str | None) -> None:
    """The message names the variable and where to set it; psycopg2 is never reached."""
    if value is not None:
        monkeypatch.setenv("DATABASE_URL", value)
    with pytest.raises(db.DatabaseNotConfigured, match=r"DATABASE_URL is not set\. Set it in backend/\.env"):
        conftest.ORIGINALS["db.connect"]()


def test_no_other_variable_stands_in_for_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every other service variable set, the retired database names included: still no URL."""
    for name in conftest.SERVICE_VARS:
        if name != "DATABASE_URL":
            monkeypatch.setenv(name, "postgresql://other.example/db")
    with pytest.raises(db.DatabaseNotConfigured):
        db.database_url()


def test_the_ledger_columns_name_the_host_and_database_but_never_the_password(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", OWNER_URL)
    assert db.where() == ("ep-x.c-8.example.neon.tech", "neondb")
    assert db.redact() == "postgresql://owner@ep-x.c-8.example.neon.tech/neondb"


#: The positional arguments and required flags each command needs to parse.
_ARGV = {"replay": ["--model", "gpt-6-luna", "--countries", "PT", "--from", "2026-11-29", "--to", "2026-11-29"],
         "week-report": ["2026-11-29"], "readonly-role": ["prove"], "benchmark": ["--model", "gpt-6-luna"]}


def _commands() -> list[str]:
    """Return every command `main` dispatches, sorted."""
    from backend import main
    return sorted(main.COMMANDS)


@pytest.mark.parametrize("command", _commands())
def test_every_database_command_names_its_database_before_its_handler_runs(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], command: str) -> None:
    """By the time the (faked) handler runs, the host and database are printed, password stripped;
    a command that never connects prints nothing about a database."""
    from backend import main
    from backend.util import env

    for names in env.REQUIRED.values():
        for name in names:
            monkeypatch.setenv(name, OWNER_URL if name == "DATABASE_URL" else "fake")
    printed = []
    monkeypatch.setattr(main, "_resolve", lambda c: lambda **kw: printed.append(capsys.readouterr().out))
    monkeypatch.setattr(main, "print_bootstrap", lambda result: None)
    main.main([command, *_ARGV.get(command, [])])
    assert len(printed) == 1
    if command in main.NO_DATABASE:
        assert "database" not in printed[0] and "DATABASE_URL" not in env.REQUIRED[command]
    else:
        assert "[main] database     : postgresql://owner@ep-x.c-8.example.neon.tech/neondb\n" in printed[0]
        assert "s3cret" not in printed[0]


@pytest.mark.parametrize("command", [c for c in _commands() if c != "benchmark"])
def test_a_database_command_without_database_url_stops_at_launch_naming_it(monkeypatch: pytest.MonkeyPatch, command: str) -> None:
    from backend import main

    monkeypatch.setenv("OPENAI_API_KEY", "fake")
    monkeypatch.setenv("FMP_API_KEY", "fake")
    monkeypatch.setattr(main, "_resolve", lambda c: pytest.fail("the handler ran"))
    with pytest.raises(SystemExit, match=f"{command}: missing required environment variable\\(s\\): DATABASE_URL"):
        main.main([command, *_ARGV.get(command, [])])


def _handlers() -> dict[str, Callable[[], Any]]:
    """Return each database tool's own entry function, by name."""
    from backend.data_upsert import audit, backup, readonly_role, week_report
    from backend.llm import quality_report
    from backend.llm.forecast import report as forecast_report
    return {
        "backup": lambda: backup.run_backup(),
        "audit": lambda: audit.run_audit(only="schema"),
        "week-report": lambda: week_report.run_week_report("2026-11-29"),
        "readonly-role prove": lambda: readonly_role.run_readonly_role("prove"),
        "readonly-role create": lambda: readonly_role.run_readonly_role("create"),
        "forecast-report": forecast_report.run_report,
        "report": lambda: quality_report.run_report(RUN),
    }


@pytest.mark.parametrize("name", sorted(_handlers()))
def test_a_handler_called_directly_announces_before_it_connects(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, name: str) -> None:
    """Not only through `main`: each tool's own function prints the database first."""
    import psycopg2

    from backend.data_upsert import backup

    class Stop(BaseException):
        pass

    events = []

    def opened(*a: Any, **kw: Any) -> NoReturn:
        events.append("connect")
        raise Stop()

    monkeypatch.setattr(db, "announce", lambda: events.append("announce") or ("h", "neondb"))
    monkeypatch.setattr(db, "connect", opened)
    monkeypatch.setattr(psycopg2, "connect", opened)
    monkeypatch.setattr(backup, "BACKUP_DIR", tmp_path)
    monkeypatch.setenv("DATABASE_URL", OWNER_URL)
    with pytest.raises(Stop):
        _handlers()[name]()
    assert events[:2] == ["announce", "connect"]


# --- The same-day guard -----------------------------------------------------

def test_a_country_already_scored_today_is_skipped_before_anything_is_paid_for(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*a: Any, **kw: Any) -> NoReturn:
        raise AssertionError("reached past the same-day guard")

    monkeypatch.setattr(pipeline.provenance, "git_sha", lambda: "abc123")
    monkeypatch.setattr(pipeline.db, "announce", lambda: ("h", "neondb"))
    monkeypatch.setattr(pipeline.client, "announce_params", lambda: None)
    monkeypatch.setattr(pipeline.store, "read_snapshot", lambda iso2, d: {"country_iso2": iso2, "run_date": d})
    monkeypatch.setattr(pipeline, "seed_roster", forbidden)
    monkeypatch.setattr(gather, "gather_candidates", forbidden)
    monkeypatch.setattr(assemble, "assemble_country", forbidden)
    monkeypatch.setattr(pipeline.store, "write_ledger", forbidden)
    monkeypatch.setattr(pipeline.store, "ensure_schema", forbidden)
    assert pipeline.run_etl(only=["PT", "KW"]) is None


def test_a_country_not_yet_scored_today_goes_on_to_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    class Reached(BaseException):   # past the run's own `except Exception`
        pass

    monkeypatch.setattr(pipeline.provenance, "git_sha", lambda: "abc123")
    monkeypatch.setattr(pipeline.db, "announce", lambda: ("h", "neondb"))
    monkeypatch.setattr(pipeline.client, "announce_params", lambda: None)
    monkeypatch.setattr(pipeline.store, "read_snapshot", lambda iso2, d: {"x": 1} if iso2 == "KW" else None)
    started = {}
    monkeypatch.setattr(pipeline.store, "write_ledger",
                        lambda **kw: started.update(kw) or (_ for _ in ()).throw(Reached()))
    with pytest.raises(Reached):
        pipeline.run_etl(only=["PT", "KW"])
    assert started["detail"] == {"only": ["PT"]}


@pytest.mark.parametrize("field", sorted(STAMPS))
def test_a_later_write_that_leaves_a_stamp_empty_does_not_erase_it(monkeypatch: pytest.MonkeyPatch, field: str) -> None:
    con = support.duck_db(monkeypatch, "risk_snapshot")
    store.upsert_snapshot(_snapshot())
    store.upsert_snapshot(_snapshot(score_12m=43, **{field: None}))
    assert _stored(con, [field, "score_12m"]) == (STAMPS[field], 43)


@pytest.mark.parametrize("field", schema.OUTLOOK_STAMPED_FIELDS)
def test_a_later_outlook_write_that_leaves_a_stamp_empty_does_not_erase_it(monkeypatch: pytest.MonkeyPatch, field: str) -> None:
    con = support.duck_db(monkeypatch, "country_outlook")
    store.write_outlook(_outlook())
    store.write_outlook(_outlook(**{field: None}))
    assert con.execute(f"SELECT {field} FROM country_outlook").fetchone() == (_outlook()[field],)


# --- Only the weekly run writes what the dashboard and the ledger read --------

from backend.data_upsert import feeds  # noqa: E402

PRODUCTION_WRITES = [
    ("risk_snapshot", lambda: store.upsert_snapshot(_snapshot())),
    ("country_outlook", lambda: store.write_outlook(_outlook())),
    ("watch_item", lambda: store.upsert_watch_items([])),
    ("watch_item", lambda: store.resolve_watch_item("PT", "x", status="happened", resolved_run_date=RUN)),
    ("watch_item", lambda: store.update_watch_importance("PT", {"x": 0.5})),
    ("watch_item", lambda: store.mark_watch_shown("PT", ["x"])),
    ("run_ledger", lambda: store.write_ledger(job_type="etl", run_date=RUN, status="ok")),
    ("economic_calendar_event", lambda: feeds.upsert_economic_events([])),
    ("market_price", lambda: feeds.upsert_market_prices([])),
    ("market_price", lambda: feeds.upsert_price_references({}, RUN)),
    ("news_alert", lambda: feeds.upsert_news_alerts([], RUN)),
]


@pytest.mark.parametrize("table, write", PRODUCTION_WRITES, ids=[f"{t}-{i}" for i, (t, _) in enumerate(PRODUCTION_WRITES)])
def test_restricted_code_refuses_to_write_production_tables(monkeypatch: pytest.MonkeyPatch, table: str, write: Callable[[], Any]) -> None:
    from backend.llm import replay

    cur = support.fake_db(monkeypatch)
    with db.restricted("replay", diagnostics=replay.DIAGNOSTIC_KINDS):
        with pytest.raises(db.WriteRefused, match=table):
            write()
    assert cur.executed == []                     # refused before anything was sent


def test_restricted_code_may_write_its_listed_diagnostic_kinds_and_evidence(monkeypatch: pytest.MonkeyPatch) -> None:
    cur = support.fake_db(monkeypatch)
    monkeypatch.setattr(store.db, "execute_values", lambda cur, sql, batch, **kw: cur.execute(sql))
    with db.restricted("replay", diagnostics=("replay", "rescore")):
        store.write_artifacts([("h", {"x": 1})], kind="digest", version="v", model="m")
        store.upsert_articles([{"url": "https://x.example/1", "content_sha256": "h"}])
        for kind in ("replay", "rescore"):
            store.write_diagnostic(country_iso2="PT", run_date=RUN, kind=kind, model="m", payload={})
    assert len(cur.executed) >= 4


@pytest.mark.parametrize("kind", ["scorer-calls", "canary", "outlook-arm", "watch-eval", "replay-gate"])
def test_restricted_code_refuses_a_diagnostic_kind_it_did_not_name(monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    cur = support.fake_db(monkeypatch)
    with db.restricted("replay", diagnostics=("replay", "rescore")):
        with pytest.raises(db.WriteRefused, match=kind):
            store.write_diagnostic(country_iso2="PT", run_date=RUN, kind=kind, model="m", payload={})
    assert cur.executed == []


def test_unrestricted_code_writes_production_tables_and_any_diagnostic(monkeypatch: pytest.MonkeyPatch) -> None:
    support.duck_db(monkeypatch, "risk_snapshot")
    assert db.restriction() is None
    store.upsert_snapshot(_snapshot())
    cur = support.fake_db(monkeypatch)
    store.write_diagnostic(country_iso2="PT", run_date=RUN, kind="scorer-calls", model="m", payload={})
    assert cur.sql("INSERT INTO snapshot_diagnostic")


@pytest.mark.parametrize("role, kind", [("scorer", "replay"), ("scorer", "rescore"), ("gate", "replay-gate")])
def test_replay_runs_restricted_to_its_own_diagnostic_kinds(monkeypatch: pytest.MonkeyPatch, role: str, kind: str) -> None:
    """Inside `run_replay` (weeks and model faked) its own kinds are written, any other kind and
    every production table raise, and the restriction ends with it."""
    from backend.llm import replay

    cur = support.fake_db(monkeypatch)
    monkeypatch.setattr(db, "announce", lambda: ("h", "neondb"))
    monkeypatch.setattr(replay, "_run_dates", lambda iso2, a, b: [RUN])
    seen = []

    def week(iso2: str, dates: list[dt.date], *args: Any) -> list[Any]:
        seen.append(db.restriction())
        store.write_diagnostic(country_iso2=iso2, run_date=RUN, kind=kind, model="m", payload={})
        with pytest.raises(db.WriteRefused, match="scorer-calls"):
            store.write_diagnostic(country_iso2=iso2, run_date=RUN, kind="scorer-calls", model="m", payload={})
        store.write_ledger(job_type="etl", run_date=RUN, status="ok")
        return []

    monkeypatch.setattr(replay, "_replay_scorer" if role == "scorer" else "_replay_gate", week)
    with pytest.raises(db.WriteRefused, match="run_ledger"):
        replay.run_replay(model="gpt-6-luna", countries=["PT"], from_date="2026-11-29", to_date="2026-11-29",
                          role=role, kind=kind if role == "scorer" else replay.KIND)
    assert seen == ["replay"]
    assert len(cur.sql("INSERT INTO snapshot_diagnostic")) == 1
    assert db.restriction() is None


@pytest.mark.parametrize("table, write", PRODUCTION_WRITES, ids=[f"{t}-{i}" for i, (t, _) in enumerate(PRODUCTION_WRITES)])
def test_the_benchmark_cannot_write_a_production_table(monkeypatch: pytest.MonkeyPatch, table: str, write: Callable[[], Any]) -> None:
    from backend.benchmark import run as benchmark

    sent = []
    monkeypatch.setattr(db, "connect", lambda *a, **kw: sent.append(1) or support.FakeConn(support.FakeCursor()))
    with benchmark.no_database():
        with pytest.raises((db.WriteRefused, benchmark.DatabaseForbidden)):
            write()
    assert sent == []                              # refused before any connection


def test_the_benchmark_writes_no_diagnostic(monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.benchmark import run as benchmark

    with benchmark.no_database() as attempts:
        with pytest.raises(db.WriteRefused):
            store.write_diagnostic(country_iso2="PT", run_date=RUN, kind="replay", model="m", payload={})
    assert attempts == []                          # refused before it tried to connect


def test_the_benchmark_cannot_open_a_database_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    """Inside the benchmark every way to a database raises, reads included,
    and the attempt is counted even when a caller swallows the raise."""
    import psycopg2

    from backend.benchmark import run as benchmark

    opened = []
    monkeypatch.setattr(db, "connect", lambda *a, **kw: opened.append("db.connect"))
    monkeypatch.setattr(psycopg2, "connect", lambda *a, **kw: opened.append("psycopg2"))
    with benchmark.no_database() as attempts:
        for read in (lambda: store.read_articles(["https://x.example/1"]),
                     lambda: store.read_artifacts(["h"], kind="relevance", version="v"),
                     lambda: psycopg2.connect("postgresql://x")):
            with pytest.raises(benchmark.DatabaseForbidden):
                read()
    assert opened == [] and len(attempts) == 3
    db.connect()                                   # restored afterwards
    assert opened == ["db.connect"]


# --- The weekly spend cap ---------------------------------------------------

def _quiet_run(monkeypatch: pytest.MonkeyPatch, spent_before_loop: float) -> tuple[dict[str, Any], float]:
    """Run the ETL for three countries with everything around the country loop faked.

    Args:
        monkeypatch: The test's monkeypatch.
        spent_before_loop: Dollars already on the meter when the loop starts.

    Returns:
        What was called (assembled countries, canary and alert calls, ledger rows), and the weekly cap.
    """
    from backend.llm import instrument
    from backend.util import usage

    calls = {"assembled": [], "canary": 0, "alerts": 0, "ledger": []}
    monkeypatch.setattr(pipeline.provenance, "git_sha", lambda: "abc123")
    monkeypatch.setattr(pipeline.db, "announce", lambda: ("h", "neondb"))
    monkeypatch.setattr(pipeline.client, "announce_params", lambda: None)
    monkeypatch.setattr(pipeline.store, "read_snapshot", lambda iso2, d: None)
    monkeypatch.setattr(pipeline.store, "write_ledger", lambda **kw: calls["ledger"].append(kw))
    monkeypatch.setattr(pipeline, "seed_roster", lambda: 0)
    monkeypatch.setattr(pipeline.store, "ensure_schema", lambda: {})
    monkeypatch.setattr(pipeline.store, "write_artifacts", lambda *a, **kw: 0)
    monkeypatch.setattr(panels, "ensure_missing_country_panels", lambda **kw: None)
    monkeypatch.setattr(pipeline.imf_macro_fetch, "fetch_recent_indicators", lambda iso3: {})
    monkeypatch.setattr(pipeline.forecast_grade, "run", lambda d: {})
    monkeypatch.setattr(pipeline.forecast_report, "write_lessons", lambda d: None)
    monkeypatch.setattr(pipeline.quality_report, "run_report", lambda d: None)
    monkeypatch.setattr(pipeline.canary, "run_canary",
                        lambda *a, **kw: calls.__setitem__("canary", calls["canary"] + 1) or {})
    monkeypatch.setattr(pipeline.alerts_ranker, "rank_global_alerts",
                        lambda *a, **kw: calls.__setitem__("alerts", calls["alerts"] + 1) or [])

    real_meter = usage.Meter

    def meter() -> usage.Meter:
        m = real_meter()
        m.add("gpt-6-luna", int(spent_before_loop / usage.price_of("gpt-6-luna")[0] * 1_000_000), 0)
        return m

    monkeypatch.setattr(pipeline.usage, "Meter", meter)

    def assemble_(name: str, iso2: str, *a: Any, **kw: Any) -> NoReturn:
        calls["assembled"].append(iso2)
        raise RuntimeError("stop here: the country's paid work would start")

    monkeypatch.setattr(assemble, "assemble_country", assemble_)
    pipeline.run_etl(only=["PT", "KW", "US"])
    return calls, instrument.WEEKLY_CAP_USD


def test_a_run_over_its_weekly_cap_scores_no_further_country(monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.llm import instrument
    calls, cap = _quiet_run(monkeypatch, spent_before_loop=instrument.WEEKLY_CAP_USD + 0.01)
    assert calls["assembled"] == []                 # no country's paid work began
    assert calls["canary"] == 0 and calls["alerts"] == 0
    closing = calls["ledger"][-1]
    assert closing["job_type"] == "run" and closing["status"] == "budget_exhausted"
    assert "cap" in closing["detail"]["budget"]


def test_a_run_under_its_cap_runs_every_country(monkeypatch: pytest.MonkeyPatch) -> None:
    calls, cap = _quiet_run(monkeypatch, spent_before_loop=0.0)
    assert cap == 10.0
    assert sorted(calls["assembled"]) == ["KW", "PT", "US"]
    assert calls["ledger"][-1]["status"] == "ok"


# --- A partial re-run and the day's alerts ------------------------------------

class _RunClock(dt.datetime):
    """The run's clock, stopped at noon UTC on `RUN`."""

    @classmethod
    def now(cls, tz: dt.tzinfo | None = None) -> dt.datetime:
        """Return noon UTC on `RUN`."""
        return dt.datetime(RUN.year, RUN.month, RUN.day, 12, 0, tzinfo=dt.timezone.utc)


def _stored_alert(iso2: str, rank: int) -> dict[str, Any]:
    """Return a ranked alert, as an earlier run on `RUN` stored it, for `iso2` at `rank`."""
    return {"country_iso2": iso2, "country_name": iso2, "url": f"https://earlier.example/{iso2}",
            "title": f"{iso2} earlier story", "source": "Earlier", "published_at": "2026-11-28T00:00:00Z",
            "summary": "s", "image": None, "topic": "Macro", "severity": "Caution",
            "importance": 0.5, "rationale": "r", "global_rank": rank}


def _alerts_on_run(con: Any) -> list[tuple]:
    """Return every stored alert row for `RUN`, in a stable order."""
    return con.execute("SELECT country_iso2, rank, url, title, importance FROM news_alert "
                       "WHERE run_date = ? ORDER BY country_iso2, rank", [RUN]).fetchall()


def _alerts_run(monkeypatch: pytest.MonkeyPatch, only: list[str] | None) -> list[str]:
    """Run the ETL on `RUN` with each country's work faked as scored, one article each into the pool.

    The alerts stage is the real code down to the model client, which is faked and answers for every article.

    Args:
        monkeypatch: The test's monkeypatch; `db.connect` must already lead to a DuckDB holding `news_alert`.
        only: The countries to run, or None for the whole roster.

    Returns:
        The model of each alerts client built, one item per model call.
    """
    from backend.llm import alerts_ranker

    monkeypatch.setattr(pipeline, "datetime", _RunClock)
    monkeypatch.setattr(pipeline.provenance, "git_sha", lambda: "abc123")
    monkeypatch.setattr(pipeline.db, "announce", lambda: ("h", "neondb"))
    monkeypatch.setattr(pipeline.client, "announce_params", lambda: None)
    monkeypatch.setattr(pipeline.store, "read_snapshot", lambda iso2, d: None)
    monkeypatch.setattr(pipeline.store, "write_ledger", lambda **kw: None)
    monkeypatch.setattr(pipeline, "seed_roster", lambda: 0)
    monkeypatch.setattr(pipeline.store, "ensure_schema", lambda: {})
    monkeypatch.setattr(pipeline.store, "write_artifacts", lambda *a, **kw: 0)
    monkeypatch.setattr(panels, "ensure_missing_country_panels", lambda **kw: None)
    monkeypatch.setattr(pipeline.fmp_calendar_fetch, "fetch_economic_calendar", lambda: [])
    monkeypatch.setattr(pipeline.imf_macro_fetch, "fetch_recent_indicators", lambda iso3: {})
    monkeypatch.setattr(pipeline.canary, "run_canary", lambda *a, **kw: {})
    monkeypatch.setattr(pipeline.forecast_grade, "run", lambda d: {})
    monkeypatch.setattr(pipeline.forecast_report, "write_lessons", lambda d: None)
    monkeypatch.setattr(pipeline.quality_report, "run_report", lambda d: None)

    def country_loop(roster: list[dict[str, Any]], *a: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]], None]:
        per_country = [{"iso2": c["iso2"], "seconds": 1.0, "usd": 0.0, "outcome": "ok", "calls": 3,
                        "extended": False} for c in roster]
        pool = [{"country_iso2": c["iso2"], "country_name": c["name"], "url": f"https://news.example/{c['iso2']}",
                 "title": f"{c['iso2']} story", "source": "Example", "published_at": "2026-11-29T00:00:00Z",
                 "summary": "s", "image": None} for c in roster]
        return per_country, pool, None

    monkeypatch.setattr(pipeline, "_country_loop", country_loop)

    models: list[str] = []
    answer = {"alerts": [{"id": f"g{i}", "importance": 1 - i / 100, "topic": "Conflict", "severity": "Critical",
                          "rationale": "new"} for i in range(1, 49)]}

    class _Client:
        def with_structured_output(self, **kw: Any) -> support.FakeStructured:
            """Return a structured client that answers once for every pooled article."""
            return support.FakeStructured([answer])

    def make_client(spec: Any, *, api_key: str | None = None, max_tokens: int | None = None) -> _Client:
        models.append(spec.model)
        return _Client()

    monkeypatch.setattr(alerts_ranker.client, "make_client", make_client)
    monkeypatch.setenv("OPENAI_API_KEY", "test-fake-key")
    pipeline.run_etl(only=only)
    return models


def _seed_alerts(con: Any, monkeypatch: pytest.MonkeyPatch) -> list[tuple]:
    """Store an earlier run's two alerts for `RUN` and return them as read back."""
    feeds.upsert_news_alerts([_stored_alert("DE", 1), _stored_alert("US", 2)], RUN)
    rows = _alerts_on_run(con)
    assert len(rows) == 2
    return rows


def test_a_partial_run_keeps_the_alerts_already_stored_for_its_date(monkeypatch: pytest.MonkeyPatch,
                                                                     caplog: pytest.LogCaptureFixture) -> None:
    con = support.duck_db(monkeypatch, "news_alert")
    before = _seed_alerts(con, monkeypatch)
    with caplog.at_level("INFO", logger=pipeline.__name__):
        models = _alerts_run(monkeypatch, only=["PT"])
    assert models == []                             # nothing paid for
    assert _alerts_on_run(con) == before            # the day's feed is untouched
    assert "[alerts] kept the 2 alerts already stored for 2026-11-29: this run scored 1 of 48 countries" \
        in caplog.messages


def test_a_partial_run_on_a_date_with_no_alerts_ranks_and_stores_what_it_has(monkeypatch: pytest.MonkeyPatch) -> None:
    con = support.duck_db(monkeypatch, "news_alert")
    models = _alerts_run(monkeypatch, only=["PT", "KW"])
    assert len(models) == 1
    assert {(r[0], r[2]) for r in _alerts_on_run(con)} == {("PT", "https://news.example/PT"),
                                                         ("KW", "https://news.example/KW")}


def test_a_full_roster_run_replaces_the_days_alerts(monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.llm import alerts_ranker

    con = support.duck_db(monkeypatch, "news_alert")
    _seed_alerts(con, monkeypatch)
    models = _alerts_run(monkeypatch, only=None)
    assert len(models) == 1
    rows = _alerts_on_run(con)
    assert len(rows) == alerts_ranker.ALERTS_TOP_N
    assert all(r[2].startswith("https://news.example/") for r in rows)   # no earlier alert survives


class _AlertReadFails(support.DuckCursor):
    """A DuckDB cursor on which every read of `news_alert` fails, as a dropped connection would."""

    def execute(self, sql: str, params: Any = None) -> None:
        """Raise for a SELECT on `news_alert`; run anything else."""
        if sql.lstrip().upper().startswith("SELECT") and "news_alert" in sql:
            raise RuntimeError("connection dropped")
        return super().execute(sql, params)


def test_a_partial_run_whose_alerts_read_fails_keeps_the_alerts_and_finishes(monkeypatch: pytest.MonkeyPatch,
                                                                             caplog: pytest.LogCaptureFixture) -> None:
    con = support.duck_db(monkeypatch, "news_alert")
    before = _seed_alerts(con, monkeypatch)

    class _Conn(support.DuckConn):
        def cursor(self, *a: Any, **kw: Any) -> _AlertReadFails:
            """Return a cursor whose `news_alert` reads fail."""
            return _AlertReadFails(self.con)

    monkeypatch.setattr(db, "connect", lambda *a, **kw: _Conn(con))
    with caplog.at_level("INFO", logger=pipeline.__name__):
        models = _alerts_run(monkeypatch, only=["PT"])
    assert models == []
    assert _alerts_on_run(con) == before
    alerts_lines = [m for m in caplog.messages if m.startswith("[alerts]")]
    assert len(alerts_lines) == 1 and "connection dropped" in alerts_lines[0] and "kept" in alerts_lines[0]
    assert caplog.messages[-1].startswith("=== Run finished at")


# --- What reads the database cannot write it ----------------------------------


class _Conn:
    """A psycopg2 connection that records each `set_session` call."""

    def __init__(self) -> None:
        self.sessions: list[dict[str, Any]] = []

    def set_session(self, **kw: Any) -> None:
        """Record the session settings."""
        self.sessions.append(kw)


def test_connections_opened_under_read_only_are_read_only(monkeypatch: pytest.MonkeyPatch) -> None:
    import psycopg2
    opened = []
    monkeypatch.setattr(psycopg2, "connect", lambda url: opened.append(_Conn()) or opened[-1])
    monkeypatch.setenv("DATABASE_URL", "postgresql://x/y")
    from conftest import ORIGINALS
    monkeypatch.setattr(db, "connect", ORIGINALS["db.connect"])
    db.connect()
    with db.read_only():
        db.connect()
    db.connect()
    assert [c.sessions for c in opened] == [[], [{"readonly": True}], []]


def test_the_audit_the_backup_and_the_week_report_read_through_read_only_connections(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """All three read the production database; none may be able to change it."""
    from backend.data_upsert import backup
    from backend.data_upsert import audit, week_report

    seen = []
    monkeypatch.setattr(audit, "_run", lambda label, only: seen.append(db._READ_ONLY.get()) or {})
    audit.run("t")
    monkeypatch.setattr(db, "announce", lambda: ("h", "neondb"))
    monkeypatch.setattr(backup, "backup_paths", lambda *a, **kw: {"country": _Missing()})
    monkeypatch.setattr(backup, "BACKUP_DIR", tmp_path)
    monkeypatch.setattr(backup.store, "dump_table_csv", lambda t, p: seen.append(db._READ_ONLY.get()) or 0)
    backup.run_backup()
    monkeypatch.setattr(week_report, "_ledger_rows", lambda d: seen.append(db._READ_ONLY.get()) or {})
    monkeypatch.setattr(week_report, "country", lambda *a: None)
    week_report.week(RUN, None)
    assert seen == [True, True, True]


def test_the_audit_rebuild_check_ends_its_transaction_before_the_slow_rebuilds(monkeypatch: pytest.MonkeyPatch) -> None:
    """A full week's rebuilds outlast Neon's five-minute idle-in-transaction limit, which closed the audit's connection."""
    from backend.data_upsert import audit
    from backend.llm import reconstruct

    events = []

    class Conn:
        def rollback(self) -> None:
            events.append("rollback")

    class Cur:
        connection = Conn()

        def execute(self, sql: str, params: Any = None) -> None:
            events.append("query")
            self.rows = [(RUN,)] if "max(run_date)" in sql else [("PT",), ("US",)]

        def fetchall(self) -> list[tuple[Any, ...]]:
            return self.rows

    monkeypatch.setattr(audit.store, "read_snapshot", lambda iso2, d: {"scorer_input_sha256": "s"})
    monkeypatch.setattr(reconstruct, "rebuild_payload",
                        lambda iso2, d, snapshot: events.append(f"rebuild {iso2}") or {"ok": True, "sent_sha256": "s"})
    out = audit.check_rebuild(Cur())
    assert events.index("rollback") < events.index("rebuild PT")
    assert "query" not in events[events.index("rollback"):]
    assert out["all_match"] is True


def test_the_audit_ends_each_checks_transaction_failed_or_not(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Every check starts on a fresh read-only transaction; a failure is recorded, and the run goes on."""
    from backend.data_upsert import audit

    events = []

    class Conn:
        def cursor(self) -> Any:
            return contextlib.nullcontext("cur")

        def rollback(self) -> None:
            events.append("rollback")

        def close(self) -> None:
            events.append("close")

    def boom(cur: Any) -> dict[str, Any]:
        events.append("b")
        raise RuntimeError("x")

    monkeypatch.setattr(audit, "CHECKS", {"a": lambda cur: events.append("a") or {}, "b": boom,
                                          "c": lambda cur: events.append("c") or {}})
    monkeypatch.setattr(audit.db, "where", lambda: ("h", "neondb"))
    monkeypatch.setattr(audit.db, "connect", lambda: Conn())
    monkeypatch.setattr(audit, "OUT_DIR", tmp_path)
    out = audit._run("t", None)
    assert events == ["a", "rollback", "b", "rollback", "c", "rollback", "rollback", "close"]
    assert out["checks"]["b"] == {"error": "RuntimeError: x"}


class _Missing:
    """A backup path that does not exist yet."""

    name = "x.csv"

    def exists(self) -> bool:
        """Return False: nothing is there."""
        return False


def test_a_backup_filename_names_its_database_and_label() -> None:
    import datetime as _dt
    from backend.data_upsert import backup
    files = backup.backup_paths("neondb", _dt.date(2026, 11, 29), label="first")
    assert len(files) == 12
    assert files["risk_snapshot"].name == "2026-11-29-neondb-first-risk_snapshot.csv"
    assert backup.backup_paths("neondb", _dt.date(2026, 11, 29))["country"].name == "2026-11-29-neondb-country.csv"
    with pytest.raises(ValueError):
        backup.backup_paths("neondb", _dt.date(2026, 11, 29), label="../x")


def test_a_backup_never_overwrites(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from backend.data_upsert import backup

    monkeypatch.setattr(db, "announce", lambda: ("h", "neondb"))
    monkeypatch.setattr(backup, "BACKUP_DIR", tmp_path)
    taken = backup.backup_paths("neondb", dt.datetime.now(dt.timezone.utc).date(), directory=tmp_path)["country"]
    taken.write_text("kept", encoding="utf-8")
    monkeypatch.setattr(backup.store, "dump_table_csv", lambda t, p: pytest.fail("dumped over a backup"))
    with pytest.raises(SystemExit, match="refusing to overwrite"):
        backup.run_backup()
    assert taken.read_text(encoding="utf-8") == "kept"


def test_the_audit_label_defaults_to_today_and_only_is_a_comma_list(monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.data_upsert import audit

    got = []
    monkeypatch.setattr(db, "announce", lambda: ("h", "neondb"))
    monkeypatch.setattr(audit, "run", lambda label, only=None: got.append((label, only)))
    audit.run_audit()
    audit.run_audit(label="before", only="stamps, caches")
    assert got == [(dt.datetime.now(dt.timezone.utc).date().isoformat(), None), ("before", ["stamps", "caches"])]



def test_code_at_reads_the_newest_layout_first_and_falls_back_to_older_ones() -> None:
    """A row's sha holds its versions in one of three layouts: three files with outlook/instrument.py,
    the same with outlook_instrument.py, or the single llm/constants.py."""
    from backend.data_upsert import audit

    new = ("backend/llm/models.py", "backend/llm/instrument.py", "backend/llm/outlook/instrument.py")
    split = ("backend/llm/models.py", "backend/llm/instrument.py", "backend/llm/outlook_instrument.py")
    old = ("backend/llm/constants.py",)
    assert audit.CODE_AT_LAYOUTS == (new, split, old)
    assert audit.layout_at(lambda p: p in new + split + old) == new
    assert audit.layout_at(lambda p: p in new) == new
    assert audit.layout_at(lambda p: p in split) == split
    assert audit.layout_at(lambda p: p in split + old) == split
    assert audit.layout_at(lambda p: p in old) == old
    # half a layout is not that layout
    assert audit.layout_at(lambda p: p in old + new[:2]) == old
    with pytest.raises(FileNotFoundError):
        audit.layout_at(lambda p: False)


def test_code_at_executes_each_layout_as_it_was_at_the_sha(monkeypatch: pytest.MonkeyPatch) -> None:
    """Files and prompts come from the sha, never the working tree; a sha with llm/outlook_instrument.py
    executes it as `backend.llm.outlook_instrument` and leaves nothing of it behind."""
    import importlib
    import sys

    from backend.data_upsert import audit
    from backend.llm import instrument, models, prompt_files
    from backend.llm.outlook import instrument as outlook_instrument
    from backend.util import paths

    shown = []

    def show(sha: str, path: str) -> str:
        shown.append((sha, path))
        if sha == "split" and path == "backend/llm/outlook_instrument.py":
            path = "backend/llm/outlook/instrument.py"   # the same file, before the move
        text = (paths.PROJECT_ROOT / path).read_bytes().decode("utf-8")
        if sha == "edited" and path.endswith("prompts/scorer_checklist.txt"):
            text += " One more sentence."
        return text

    def exists(sha: str, path: str) -> bool:
        if sha == "split" and path.startswith("backend/llm/outlook"):
            return path == "backend/llm/outlook_instrument.py"
        return (paths.PROJECT_ROOT / path).exists()

    monkeypatch.setattr(audit, "_git_show", show)
    monkeypatch.setattr(audit, "_exists_at", exists)
    monkeypatch.setattr(audit, "_CODE_AT", {})
    loaded = {n: sys.modules[f"backend.llm.{n}"] for n in ("instrument", "models", "outlook.instrument",
                                                            "prompt_files")}
    versions = (instrument.PROMPT_VERSION, instrument.QUESTIONS_VERSION, outlook_instrument.OUTLOOK_PROMPT_VERSION)

    same = audit.code_at("same")
    assert "error" not in same, same
    assert (same["PROMPT_VERSION"], same["QUESTIONS_VERSION"], same["OUTLOOK_PROMPT_VERSION"]) == versions
    assert same["scorer_model"] == models.MODELS["scorer"]["model"]
    assert ("same", "backend/llm/outlook/instrument.py") in shown
    edited = audit.code_at("edited")
    assert "error" not in edited, edited
    assert edited["PROMPT_VERSION"] != instrument.PROMPT_VERSION
    assert edited["QUESTIONS_VERSION"] == instrument.QUESTIONS_VERSION
    split = audit.code_at("split")
    assert "error" not in split, split
    assert (split["PROMPT_VERSION"], split["QUESTIONS_VERSION"], split["OUTLOOK_PROMPT_VERSION"]) == versions
    assert ("split", "backend/llm/outlook_instrument.py") in shown
    assert ("split", "backend/llm/outlook/instrument.py") not in shown
    # the real modules are back, in sys.modules and on their packages
    for name, module in loaded.items():
        parent, _, attr = f"backend.llm.{name}".rpartition(".")
        assert sys.modules[f"backend.llm.{name}"] is module and getattr(importlib.import_module(parent), attr) is module
    import backend.llm as package
    assert "backend.llm.outlook_instrument" not in sys.modules and not hasattr(package, "outlook_instrument")
    assert prompt_files.load("scorer_checklist") == instrument.CHECKLIST_PROMPT


def test_code_at_gives_a_sha_from_before_the_constants_split_its_own_util_constants(monkeypatch: pytest.MonkeyPatch) -> None:
    """A sha whose outlook instrument imports from backend/util/constants.py executes that file as it was
    at the sha (an edited map computes its own OUTLOOK_PROMPT_VERSION), and leaves nothing behind."""
    import sys

    import backend.util as util_package
    from backend.data_fetching import market_config
    from backend.data_upsert import audit
    from backend.llm.outlook import instrument as outlook_instrument
    from backend.util import paths

    new_import = "from backend.data_fetching.market_config import FMP_CALENDAR_QUESTION_MAP"
    old_import = "from backend.util.constants import FMP_CALENDAR_QUESTION_MAP"

    def show(sha: str, path: str) -> str:
        if path == audit.UTIL_CONSTANTS:
            words = market_config.FMP_CALENDAR_QUESTION_MAP
            if sha == "edited":
                words = words + (("O9", ("coup",)),)
            return f"FMP_CALENDAR_QUESTION_MAP = {words!r}\n"
        text = (paths.PROJECT_ROOT / path).read_bytes().decode("utf-8")
        if path == "backend/llm/outlook/instrument.py":
            assert new_import in text
            text = text.replace(new_import, old_import)
        return text

    def exists(sha: str, path: str) -> bool:
        return path == audit.UTIL_CONSTANTS or (paths.PROJECT_ROOT / path).exists()

    monkeypatch.setattr(audit, "_git_show", show)
    monkeypatch.setattr(audit, "_exists_at", exists)
    monkeypatch.setattr(audit, "_CODE_AT", {})
    assert "backend.util.constants" not in sys.modules

    same = audit.code_at("same")
    assert "error" not in same, same
    assert same["OUTLOOK_PROMPT_VERSION"] == outlook_instrument.OUTLOOK_PROMPT_VERSION
    edited = audit.code_at("edited")
    assert "error" not in edited, edited
    assert edited["OUTLOOK_PROMPT_VERSION"] != outlook_instrument.OUTLOOK_PROMPT_VERSION
    assert "backend.util.constants" not in sys.modules and not hasattr(util_package, "constants")

# --- The frontend's read-only role -------------------------------------------
# The backend never stores the role's login: `create` prints a new one once,
# and `prove` / `outlook` act as the role through the owner's connection, in a
# transaction that is always rolled back.

#: A password with characters a URL must quote.
_PASSWORD = "a/b+c d:e@f"
_QUOTED = "a%2Fb%2Bc%20d%3Ae%40f"
_ROLE_URL = f"postgresql://frontend_ro:{_QUOTED}@ep-x.c-8.example.neon.tech/neondb?sslmode=require"


class _RoleCursor(support.FakeCursor):
    """The role's view: statements in `refused` raise the error given for them."""

    def __init__(self, answers: dict[str, Any], refused: dict[str, type[Exception]]) -> None:
        super().__init__(answers)
        self.refused = refused

    def execute(self, sql: str, params: Any = None) -> None:
        """Record the statement, then raise if the role may not run it."""
        super().execute(sql, params)
        for start, error in self.refused.items():
            if support.squash(sql).startswith(start):
                raise error(f"permission denied: {start}")


class _RoleConn(support.FakeConn):
    """A connection that appends commit, rollback and close to a shared event list."""

    def __init__(self, cur: support.FakeCursor, events: list[str]) -> None:
        super().__init__(cur)
        self.events = events

    def commit(self) -> None:
        """Record a commit."""
        self.events.append("commit")

    def rollback(self) -> None:
        """Record a rollback."""
        self.events.append("rollback")

    def close(self) -> None:
        """Record a close."""
        self.events.append("close")


def _denied() -> type[Exception]:
    """Return the error Postgres raises for a missing privilege."""
    import psycopg2.errors
    return psycopg2.errors.InsufficientPrivilege


def _role_db(monkeypatch: pytest.MonkeyPatch, exists: bool = False,
             refused: dict[str, type[Exception]] | None = None,
             answers: dict[str, Any] | None = None) -> tuple[_RoleCursor, list[str]]:
    """Fake the database as the role sees it, and ban writing any file.

    Args:
        monkeypatch: The test's monkeypatch.
        exists: Whether the role already exists.
        refused: Statement prefixes the role may not run, with the error each raises; writes by default.
        answers: Extra scripted answers for the cursor.

    Returns:
        The recording cursor and the connection events (connect, commit, rollback, close).
    """
    import builtins
    import pathlib

    refused = {s: _denied() for s in ("INSERT", "UPDATE", "DELETE", "CREATE TABLE")} if refused is None else refused
    cur = _RoleCursor({"current_database()": ("neondb", "owner"), "pg_roles": (1,) if exists else None,
                       "SELECT current_user": ("frontend_ro",), "count(*) FROM risk_snapshot": (0,),
                       **(answers or {})}, refused)
    events = []
    monkeypatch.setattr(db, "connect", lambda *a, **kw: events.append("connect") or _RoleConn(cur, events))
    monkeypatch.setattr(db, "announce", lambda: ("ep-x.c-8.example.neon.tech", "neondb"))
    monkeypatch.setenv("DATABASE_URL", OWNER_URL)

    def no_write(*a: Any, **kw: Any) -> NoReturn:
        raise AssertionError("readonly-role wrote a file")
    real_open = builtins.open

    def guarded_open(file: Any, mode: str = "r", *a: Any, **kw: Any) -> Any:
        if any(c in mode for c in "wax+"):
            no_write()
        return real_open(file, mode, *a, **kw)
    monkeypatch.setattr(pathlib.Path, "write_text", no_write)
    monkeypatch.setattr(pathlib.Path, "write_bytes", no_write)
    monkeypatch.setattr(builtins, "open", guarded_open)
    return cur, events


def _no_secret(out: str) -> None:
    """Assert `out` holds no part of the role's login."""
    assert "frontend_ro:" not in out and "postgresql://" not in out and _PASSWORD not in out and _QUOTED not in out


_GRANTS = [
    'GRANT CONNECT ON DATABASE "neondb" TO frontend_ro',
    "GRANT USAGE ON SCHEMA public TO frontend_ro",
    "REVOKE CREATE ON SCHEMA public FROM frontend_ro",
    "GRANT SELECT ON ALL TABLES IN SCHEMA public TO frontend_ro",
    'ALTER DEFAULT PRIVILEGES FOR ROLE "owner" IN SCHEMA public GRANT SELECT ON TABLES TO frontend_ro',
    'GRANT frontend_ro TO "owner" WITH SET TRUE',
]


def test_creating_a_missing_role_prints_its_login_once_and_stores_it_nowhere(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from backend.data_upsert import readonly_role

    monkeypatch.setattr(readonly_role.secrets, "token_urlsafe", lambda n: _PASSWORD)
    cur, events = _role_db(monkeypatch, exists=False)
    readonly_role.run_readonly_role("create")
    out = capsys.readouterr().out
    created = [(s, p) for s, p in cur.executed if s.startswith("CREATE ROLE")]
    assert created == [("CREATE ROLE frontend_ro WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT "
                        "PASSWORD %s", (_PASSWORD,))]
    assert all(g in cur.sql() for g in _GRANTS)
    assert out.count(_ROLE_URL) == 1 and out.count("frontend_ro:") == 1 and _PASSWORD not in out
    assert "put this in the frontend's environment as DATABASE_URL; it is not stored anywhere" in out
    assert events.count("commit") == 1 and "[prove] PASS" in out


def test_creating_an_existing_role_changes_no_password_and_prints_no_secret(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from backend.data_upsert import readonly_role

    def no_password(n: int) -> NoReturn:
        raise AssertionError("a password was generated for an existing role")
    monkeypatch.setattr(readonly_role.secrets, "token_urlsafe", no_password)
    cur, events = _role_db(monkeypatch, exists=True)
    readonly_role.run_readonly_role("create")
    out = capsys.readouterr().out
    assert not [s for s in cur.sql() if "PASSWORD" in s.upper() or s.startswith(("CREATE ROLE", "ALTER ROLE"))]
    assert {p for _, p in cur.executed} == {None, ("frontend_ro",)}   # no parameter but the role's name
    assert all(g in cur.sql() for g in _GRANTS)
    _no_secret(out)
    assert "[prove] PASS" in out


def test_rotating_sets_a_new_password_and_prints_the_login_once(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from backend.data_upsert import readonly_role

    monkeypatch.setattr(readonly_role.secrets, "token_urlsafe", lambda n: _PASSWORD)
    cur, _ = _role_db(monkeypatch, exists=True)
    readonly_role.run_readonly_role("create", rotate=True)
    out = capsys.readouterr().out
    assert [(s, p) for s, p in cur.executed if "PASSWORD" in s] == [
        ("ALTER ROLE frontend_ro WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD %s", (_PASSWORD,))]
    assert out.count(_ROLE_URL) == 1 and out.count("frontend_ro:") == 1


def test_the_role_url_is_the_owners_host_and_database_with_the_role_and_a_quoted_password() -> None:
    from urllib.parse import unquote, urlparse

    from backend.data_upsert import readonly_role

    url = readonly_role._role_url(OWNER_URL, _PASSWORD)
    p = urlparse(url)
    assert url == _ROLE_URL
    assert (p.username, unquote(p.password), p.hostname, p.path, p.query) == (
        "frontend_ro", _PASSWORD, "ep-x.c-8.example.neon.tech", "/neondb", "sslmode=require")
    assert readonly_role._role_url("postgresql://o:p@h:5433/d", "x") == "postgresql://frontend_ro:x@h:5433/d"


@pytest.mark.parametrize("action", ["prove", "outlook"])
def test_rotate_goes_with_create_only(monkeypatch: pytest.MonkeyPatch, action: str) -> None:
    from backend.data_upsert import readonly_role

    _, events = _role_db(monkeypatch)
    with pytest.raises(SystemExit, match="--rotate"):
        readonly_role.run_readonly_role(action, rotate=True)
    assert events == []


def test_the_proof_passes_as_the_role_and_never_commits(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from backend.data_upsert import readonly_role

    cur, events = _role_db(monkeypatch)
    readonly_role.run_readonly_role("prove")
    out = capsys.readouterr().out
    assert cur.sql()[:2] == ["SET LOCAL ROLE frontend_ro", "SELECT current_user"]
    assert cur.sql().count("SAVEPOINT attempt") == 5 and cur.sql().count("ROLLBACK TO SAVEPOINT attempt") == 5
    assert "commit" not in events and events[-2:] == ["rollback", "close"]
    assert [line.split()[1] for line in out.splitlines() if "-> as expected" in line] == [
        "SELECT", "INSERT", "UPDATE", "DELETE", "CREATE"]
    assert out.rstrip().endswith("[prove] PASS")
    _no_secret(out)


@pytest.mark.parametrize("refused, wrong", [
    ({s: _denied() for s in ("INSERT", "DELETE", "CREATE TABLE")}, "UPDATE"),         # a write was allowed
    ({s: _denied() for s in ("SELECT count", "INSERT", "UPDATE", "DELETE", "CREATE TABLE")}, "SELECT"),
    ({"INSERT": __import__("psycopg2").errors.UniqueViolation,                          # refused, but not for privilege
      **{s: _denied() for s in ("UPDATE", "DELETE", "CREATE TABLE")}}, "INSERT"),
])
def test_the_proof_fails_and_exits_non_zero_when_the_role_can_do_too_much_or_too_little(
        monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], refused: dict[str, type[Exception]], wrong: str) -> None:
    from backend.data_upsert import readonly_role

    _, events = _role_db(monkeypatch, refused=refused)
    with pytest.raises(SystemExit) as stop:
        readonly_role.run_readonly_role("prove")
    out = capsys.readouterr().out
    assert stop.value.code == 1
    assert [line.split()[1] for line in out.splitlines() if line.endswith("WRONG")] == [wrong]
    assert out.rstrip().endswith("[prove] FAIL") and "commit" not in events and "rollback" in events


def test_the_proof_fails_when_the_owner_cannot_act_as_the_role(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from backend.data_upsert import readonly_role

    _, events = _role_db(monkeypatch, refused={"SET LOCAL ROLE": _denied()})
    with pytest.raises(SystemExit):
        readonly_role.run_readonly_role("prove")
    out = capsys.readouterr().out
    assert "SET ROLE refused" in out and out.rstrip().endswith("[prove] FAIL") and "commit" not in events


#: The frontend's queries (frontend/app/lib/risk-server.ts, fetchOutlook);
#: the module must send exactly these.
_FRONTEND_SQL = [
    "SELECT run_date, headed_text, horizon_4w, horizon_12w, confidence, drivers, changes_since_last, lessons_version "
    "FROM country_outlook WHERE country_iso2 = %s ORDER BY run_date DESC LIMIT 1",
    "SELECT title, kind, due_date, question, expected_direction, importance, first_seen_run_date FROM watch_item "
    "WHERE country_iso2 = %s AND status = 'open' ORDER BY importance DESC NULLS LAST, (due_date IS NULL) ASC, "
    "due_date ASC NULLS LAST, title ASC LIMIT 5",
    "SELECT variant, count(*) FROM snapshot_diagnostic WHERE kind = 'outlook-eval' AND country_iso2 = %s "
    "AND variant IN ('4w','12w') GROUP BY variant",
    "SELECT payload->>'precision_12w' FROM snapshot_diagnostic WHERE kind = 'watch-eval' AND country_iso2 = %s "
    "ORDER BY run_date DESC LIMIT 1",
]


def test_outlook_reads_as_the_role_with_the_frontends_four_queries(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from backend.data_upsert import readonly_role

    outlook = (dt.date(2026, 11, 29), "Portugal, 12 weeks: 24-31, flat. " * 5, {"direction": "flat"},
               {"direction": "up"}, 0.62, [], None, "v1")
    watch = [("Portugal: the budget vote passes parliament before the deadline set for it", "event",
              dt.date(2026, 12, 15), "Q3", "up", 0.9, dt.date(2026, 11, 22))]
    cur, events = _role_db(monkeypatch, answers={
        "FROM country_outlook": outlook, "FROM watch_item": watch,
        "'outlook-eval'": [("4w", 3)], "'watch-eval'": None})
    readonly_role.run_readonly_role("outlook", iso2="pt")
    out = capsys.readouterr().out
    assert cur.sql()[:2] == ["SET LOCAL ROLE frontend_ro", "SELECT current_user"]
    assert [(s, p) for s, p in cur.executed[2:]] == [(q, ("PT",)) for q in _FRONTEND_SQL]
    assert "commit" not in events and events[-2:] == ["rollback", "close"]
    assert "run_date 2026-11-29; 4w flat, 12w up; confidence 0.62" in out
    assert f"headed_text: {outlook[1][:90]}\n" in out
    assert "open watch items: 1" in out and "event importance 0.9 due 2026-12-15 Q3: " + watch[0][0][:70] in out
    assert "grades: 4w 3, 12w 0" in out and "precision_12w: none yet" in out


def test_outlook_exits_non_zero_when_the_country_has_no_outlook(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from backend.data_upsert import readonly_role

    cur, events = _role_db(monkeypatch)
    with pytest.raises(SystemExit) as stop:
        readonly_role.run_readonly_role("outlook", iso2="PT")
    assert stop.value.code == 1
    assert "no outlook row for PT" in capsys.readouterr().out
    assert cur.sql()[2:] == [_FRONTEND_SQL[0]] and "commit" not in events and "rollback" in events


@pytest.mark.parametrize("argv, options", [
    (["prove"], {"action": "prove", "rotate": False, "iso2": "PT"}),
    (["create", "--rotate"], {"action": "create", "rotate": True, "iso2": "PT"}),
    (["outlook", "--iso2", "KW"], {"action": "outlook", "rotate": False, "iso2": "KW"}),
])
def test_the_readonly_role_command_passes_its_flags(monkeypatch: pytest.MonkeyPatch, argv: list[str], options: dict[str, Any]) -> None:
    from backend import main

    got = []
    monkeypatch.setenv("DATABASE_URL", OWNER_URL)
    monkeypatch.setattr(main, "_resolve", lambda c: lambda **kw: got.append(kw))
    main.main(["readonly-role", *argv])
    assert got == [options]

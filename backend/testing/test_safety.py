"""The guards that keep a run from writing the wrong thing, or paying for nothing.

Each is tested from the side it protects: a stored row's provenance, a
database in the wrong shape, production by accident, and a second run on
the same day. The stamp tests run the store's own SQL against an in-process
DuckDB holding the real `risk_snapshot` and `country_outlook` tables.
"""

import datetime as dt

import pytest

import conftest
import support
from backend.data_upsert import schema, store
from backend.util import db, pipeline

RUN = dt.date(2026, 11, 29)
STAMPS = {"prompt_version": "pv1", "scoring_model": "gpt-6-luna", "digest_model": "gpt-6-luna",
          "gate_model": "gpt-6-luna", "git_sha": "abc123", "payload_fingerprint": "fp1",
          "scorer_input_sha256": "in1", "scoring_params": "gpt-6-luna@low;t=0"}


def _snapshot(**over):
    return {"country_iso2": "PT", "run_date": RUN, "score_12m": 40, "score_3m": 41,
            "manifest": {"census": {}}, **STAMPS, **over}


def _stored(con, cols):
    return con.execute(f"SELECT {', '.join(cols)} FROM risk_snapshot WHERE country_iso2 = 'PT'").fetchone()


def test_the_stamped_fields_are_how_a_row_was_produced():
    assert set(schema.STAMPED_FIELDS) == set(STAMPS)


@pytest.mark.parametrize("field", sorted(STAMPS))
def test_a_stamp_once_written_refuses_a_different_value(monkeypatch, field):
    con = support.duck_db(monkeypatch, "risk_snapshot")
    store.upsert_snapshot(_snapshot())
    store.upsert_snapshot(_snapshot(score_12m=42))          # same stamps: a re-write is allowed
    assert _stored(con, ["score_12m"]) == (42,)
    with pytest.raises(store.StampConflict):
        store.upsert_snapshot(_snapshot(**{field: "something else"}))
    assert _stored(con, [field]) == (STAMPS[field],)


def test_a_stamp_left_empty_may_be_filled_in_later(monkeypatch):
    con = support.duck_db(monkeypatch, "risk_snapshot")
    store.upsert_snapshot(_snapshot(git_sha=None))
    store.upsert_snapshot(_snapshot())
    assert _stored(con, ["git_sha"]) == ("abc123",)


def test_a_snapshot_with_no_manifest_is_refused(monkeypatch):
    support.duck_db(monkeypatch, "risk_snapshot")
    with pytest.raises(ValueError):
        store.upsert_snapshot(_snapshot(manifest=None))


def _outlook(**over):
    h = {"direction": "flat", "score_low": 35, "score_high": 45, "p_band": {"low": 0.1, "elevated": 0.8, "high": 0.1}}
    return {"country_iso2": "PT", "run_date": RUN, "horizon_4w": h, "horizon_12w": h,
            "ledger_direction": {}, "drivers": [], "manifest": {"payload": {}},
            "outlook_prompt_version": "op1", "outlook_model": "gpt-6-luna", "git_sha": "abc123",
            "payload_fingerprint": "ofp", "lessons_version": "l1", **over}


@pytest.mark.parametrize("field", schema.OUTLOOK_STAMPED_FIELDS)
def test_an_outlook_stamp_refuses_a_different_value(monkeypatch, field):
    support.duck_db(monkeypatch, "country_outlook")
    store.write_outlook(_outlook())
    with pytest.raises(store.StampConflict):
        store.write_outlook(_outlook(**{field: "something else"}))


# --- Schema drift -----------------------------------------------------------

def _drifted_cursor(table, drop=(), add=(), key=None):
    def columns(sql, params):
        if params and params[0] == table:
            cols = [c for c in schema.expected_columns(schema.TABLES[table]) if c not in drop] + list(add)
            return [(c,) for c in cols]
        return []

    def keys(sql, params):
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
def test_bootstrap_refuses_a_table_in_the_wrong_shape(change):
    cur = _drifted_cursor("risk_snapshot", **change)
    with pytest.raises(schema.SchemaDrift):
        schema.bootstrap(support.FakeConn(cur))
    assert not cur.sql("CREATE TABLE")            # nothing was created over it


def test_bootstrap_on_an_absent_table_is_not_drift():
    assert schema.drift(support.FakeCursor({"pg_index": []})) == {}


# --- Which database ---------------------------------------------------------

OWNER_URL = "postgresql://owner:s3cret@ep-x.c-8.example.neon.tech/neondb?sslmode=require"


@pytest.mark.parametrize("value", [None, "", "   "])
def test_an_unset_or_empty_database_url_fails_before_connecting(monkeypatch, value):
    """The message names the variable and where to set it; psycopg2 is never reached."""
    if value is not None:
        monkeypatch.setenv("DATABASE_URL", value)
    with pytest.raises(db.DatabaseNotConfigured, match=r"DATABASE_URL is not set\. Set it in backend/\.env"):
        conftest.ORIGINALS["db.connect"]()


def test_no_other_variable_stands_in_for_database_url(monkeypatch):
    """Every other service variable set, the old database names included: still no URL."""
    for name in conftest.SERVICE_VARS:
        if name != "DATABASE_URL":
            monkeypatch.setenv(name, "postgresql://other.example/db")
    with pytest.raises(db.DatabaseNotConfigured):
        db.database_url()


def test_the_ledger_columns_name_the_host_and_database_but_never_the_password(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", OWNER_URL)
    assert db.where() == ("ep-x.c-8.example.neon.tech", "neondb")
    assert db.redact() == "postgresql://owner@ep-x.c-8.example.neon.tech/neondb"


#: The positional arguments and required flags each command needs to parse.
_ARGV = {"replay": ["--model", "gpt-6-luna", "--countries", "PT", "--from", "2026-11-29", "--to", "2026-11-29"],
         "week-report": ["2026-11-29"], "readonly-role": ["prove"], "benchmark": ["--model", "gpt-6-luna"]}


def _commands():
    from backend import main
    return sorted(main.COMMANDS)


@pytest.mark.parametrize("command", _commands())
def test_every_database_command_names_its_database_before_its_handler_runs(monkeypatch, capsys, command):
    """Walks `main.COMMANDS` with each handler faked: what was printed by the
    time the handler is called holds the host and database, password stripped.
    The benchmark, which never connects, prints nothing about a database."""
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
def test_a_database_command_without_database_url_stops_at_launch_naming_it(monkeypatch, command):
    from backend import main

    monkeypatch.setenv("OPENAI_API_KEY", "fake")
    monkeypatch.setenv("FMP_API_KEY", "fake")
    monkeypatch.setattr(main, "_resolve", lambda c: pytest.fail("the handler ran"))
    with pytest.raises(SystemExit, match=f"{command}: missing required environment variable\\(s\\): DATABASE_URL"):
        main.main([command, *_ARGV.get(command, [])])


def _handlers():
    from backend.data_upsert import backup
    from backend.llm import db_audit, forecast_eval, quality_report, step7c_week
    from backend.util import readonly_role
    return {
        "backup": lambda: backup.run_backup(),
        "audit": lambda: db_audit.run_audit(only="schema"),
        "week-report": lambda: step7c_week.run_week_report("2026-11-29"),
        "readonly-role prove": lambda: readonly_role.run_readonly_role("prove"),
        "readonly-role create": lambda: readonly_role.run_readonly_role("create"),
        "forecast-report": forecast_eval.run_report,
        "report": lambda: quality_report.run_report(RUN),
    }


@pytest.mark.parametrize("name", sorted(_handlers()))
def test_a_handler_called_directly_announces_before_it_connects(monkeypatch, tmp_path, name):
    """Not only through `main`: each tool's own function prints the database first."""
    import psycopg2

    from backend.data_upsert import backup

    class Stop(BaseException):
        pass

    events = []

    def opened(*a, **kw):
        events.append("connect")
        raise Stop()

    monkeypatch.setattr(db, "announce", lambda: events.append("announce") or ("h", "neondb"))
    monkeypatch.setattr(db, "connect", opened)
    monkeypatch.setattr(psycopg2, "connect", opened)
    monkeypatch.setattr(backup, "BACKUP_DIR", tmp_path)
    monkeypatch.setenv("DATABASE_URL", OWNER_URL)
    monkeypatch.setenv("READONLY_DATABASE_URL", "postgresql://frontend_ro:x@h/neondb")
    with pytest.raises(Stop):
        _handlers()[name]()
    assert events[:2] == ["announce", "connect"]


# --- The same-day guard -----------------------------------------------------

def test_a_country_already_scored_today_is_skipped_before_anything_is_paid_for(monkeypatch):
    def forbidden(*a, **kw):
        raise AssertionError("reached past the same-day guard")

    monkeypatch.setattr(pipeline.provenance, "git_sha", lambda: "abc123")
    monkeypatch.setattr(pipeline.db, "announce", lambda: ("h", "neondb"))
    monkeypatch.setattr(pipeline.langchain_llm, "announce_params", lambda: None)
    monkeypatch.setattr(pipeline.store, "read_snapshot", lambda iso2, d: {"country_iso2": iso2, "run_date": d})
    for name in ("seed_roster", "gather_candidates", "assemble_country"):
        monkeypatch.setattr(pipeline, name, forbidden)
    monkeypatch.setattr(pipeline.store, "write_ledger", forbidden)
    monkeypatch.setattr(pipeline.store, "ensure_schema", forbidden)
    assert pipeline.run_etl(only=["PT", "KW"]) is None


def test_a_country_not_yet_scored_today_goes_on_to_the_run(monkeypatch):
    class Reached(BaseException):   # past the run's own `except Exception`
        pass

    monkeypatch.setattr(pipeline.provenance, "git_sha", lambda: "abc123")
    monkeypatch.setattr(pipeline.db, "announce", lambda: ("h", "neondb"))
    monkeypatch.setattr(pipeline.langchain_llm, "announce_params", lambda: None)
    monkeypatch.setattr(pipeline.store, "read_snapshot", lambda iso2, d: {"x": 1} if iso2 == "KW" else None)
    started = {}
    monkeypatch.setattr(pipeline.store, "write_ledger",
                        lambda **kw: started.update(kw) or (_ for _ in ()).throw(Reached()))
    with pytest.raises(Reached):
        pipeline.run_etl(only=["PT", "KW"])
    assert started["detail"] == {"only": ["PT"]}


@pytest.mark.parametrize("field", sorted(STAMPS))
def test_a_later_write_that_leaves_a_stamp_empty_does_not_erase_it(monkeypatch, field):
    con = support.duck_db(monkeypatch, "risk_snapshot")
    store.upsert_snapshot(_snapshot())
    store.upsert_snapshot(_snapshot(score_12m=43, **{field: None}))
    assert _stored(con, [field, "score_12m"]) == (STAMPS[field], 43)


@pytest.mark.parametrize("field", schema.OUTLOOK_STAMPED_FIELDS)
def test_a_later_outlook_write_that_leaves_a_stamp_empty_does_not_erase_it(monkeypatch, field):
    con = support.duck_db(monkeypatch, "country_outlook")
    store.write_outlook(_outlook())
    store.write_outlook(_outlook(**{field: None}))
    assert con.execute(f"SELECT {field} FROM country_outlook").fetchone() == (_outlook()[field],)


# --- Only the weekly run writes what the dashboard and the ledger read --------

from backend.data_upsert import data_push  # noqa: E402

PRODUCTION_WRITES = [
    ("risk_snapshot", lambda: store.upsert_snapshot(_snapshot())),
    ("country_outlook", lambda: store.write_outlook(_outlook())),
    ("watch_item", lambda: store.upsert_watch_items([])),
    ("watch_item", lambda: store.resolve_watch_item("PT", "x", status="happened", resolved_run_date=RUN)),
    ("watch_item", lambda: store.update_watch_importance("PT", {"x": 0.5})),
    ("watch_item", lambda: store.mark_watch_shown("PT", ["x"])),
    ("run_ledger", lambda: store.write_ledger(job_type="etl", run_date=RUN, status="ok")),
    ("economic_calendar_event", lambda: data_push.upsert_economic_events([])),
    ("market_price", lambda: data_push.upsert_market_prices([])),
    ("market_price", lambda: data_push.upsert_price_references({}, RUN)),
    ("news_alert", lambda: data_push.upsert_news_alerts([], RUN)),
]


@pytest.mark.parametrize("table, write", PRODUCTION_WRITES, ids=[f"{t}-{i}" for i, (t, _) in enumerate(PRODUCTION_WRITES)])
def test_restricted_code_refuses_to_write_production_tables(monkeypatch, table, write):
    from backend.llm import replay

    cur = support.fake_db(monkeypatch)
    with db.restricted("replay", diagnostics=replay.DIAGNOSTIC_KINDS):
        with pytest.raises(db.WriteRefused, match=table):
            write()
    assert cur.executed == []                     # refused before anything was sent


def test_restricted_code_may_write_its_listed_diagnostic_kinds_and_evidence(monkeypatch):
    cur = support.fake_db(monkeypatch)
    monkeypatch.setattr(store.extras, "execute_values", lambda cur, sql, batch, **kw: cur.execute(sql))
    with db.restricted("replay", diagnostics=("replay", "rescore")):
        store.write_artifacts([("h", {"x": 1})], kind="digest", version="v", model="m")
        store.upsert_articles([{"url": "https://x.example/1", "content_sha256": "h"}])
        for kind in ("replay", "rescore"):
            store.write_diagnostic(country_iso2="PT", run_date=RUN, kind=kind, model="m", payload={})
    assert len(cur.executed) >= 4


@pytest.mark.parametrize("kind", ["scorer-calls", "canary", "outlook-arm", "watch-eval", "replay-gate"])
def test_restricted_code_refuses_a_diagnostic_kind_it_did_not_name(monkeypatch, kind):
    cur = support.fake_db(monkeypatch)
    with db.restricted("replay", diagnostics=("replay", "rescore")):
        with pytest.raises(db.WriteRefused, match=kind):
            store.write_diagnostic(country_iso2="PT", run_date=RUN, kind=kind, model="m", payload={})
    assert cur.executed == []


def test_unrestricted_code_writes_production_tables_and_any_diagnostic(monkeypatch):
    support.duck_db(monkeypatch, "risk_snapshot")
    assert db.restriction() is None
    store.upsert_snapshot(_snapshot())
    cur = support.fake_db(monkeypatch)
    store.write_diagnostic(country_iso2="PT", run_date=RUN, kind="scorer-calls", model="m", payload={})
    assert cur.sql("INSERT INTO snapshot_diagnostic")


@pytest.mark.parametrize("role, kind", [("scorer", "replay"), ("scorer", "rescore"), ("gate", "replay-gate")])
def test_replay_runs_restricted_to_its_own_diagnostic_kinds(monkeypatch, role, kind):
    """`run_replay` itself, with the stored weeks and the model faked: inside
    it the replay's own kinds are written, any other kind and every production
    table raise, and the restriction ends with it."""
    from backend.llm import replay

    cur = support.fake_db(monkeypatch)
    monkeypatch.setattr(db, "announce", lambda: ("h", "neondb"))
    monkeypatch.setattr(replay, "_run_dates", lambda iso2, a, b: [RUN])
    seen = []

    def week(iso2, dates, *args):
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
def test_the_benchmark_cannot_write_a_production_table(monkeypatch, table, write):
    from backend.benchmark import run as benchmark

    sent = []
    monkeypatch.setattr(db, "connect", lambda *a, **kw: sent.append(1) or support.FakeConn(support.FakeCursor()))
    with benchmark.no_database():
        with pytest.raises((db.WriteRefused, benchmark.DatabaseForbidden)):
            write()
    assert sent == []                              # refused before any connection


def test_the_benchmark_writes_no_diagnostic(monkeypatch):
    from backend.benchmark import run as benchmark

    with benchmark.no_database() as attempts:
        with pytest.raises(db.WriteRefused):
            store.write_diagnostic(country_iso2="PT", run_date=RUN, kind="replay", model="m", payload={})
    assert attempts == []                          # refused before it tried to connect


def test_the_benchmark_cannot_open_a_database_connection(monkeypatch):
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

def _quiet_run(monkeypatch, spent_before_loop):
    """Everything around the country loop faked; `spent_before_loop` dollars
    already on the meter when the loop starts. Returns what was called."""
    from backend.llm import constants as ai
    from backend.util import usage

    calls = {"assembled": [], "canary": 0, "alerts": 0, "ledger": []}
    monkeypatch.setattr(pipeline.provenance, "git_sha", lambda: "abc123")
    monkeypatch.setattr(pipeline.db, "announce", lambda: ("h", "neondb"))
    monkeypatch.setattr(pipeline.langchain_llm, "announce_params", lambda: None)
    monkeypatch.setattr(pipeline.store, "read_snapshot", lambda iso2, d: None)
    monkeypatch.setattr(pipeline.store, "write_ledger", lambda **kw: calls["ledger"].append(kw))
    monkeypatch.setattr(pipeline, "seed_roster", lambda: 0)
    monkeypatch.setattr(pipeline.store, "ensure_schema", lambda: {})
    monkeypatch.setattr(pipeline.store, "write_artifacts", lambda *a, **kw: 0)
    monkeypatch.setattr(pipeline, "ensure_missing_country_panels", lambda **kw: None)
    monkeypatch.setattr(pipeline.imf_macro_fetch, "fetch_recent_indicators", lambda iso3: {})
    monkeypatch.setattr(pipeline.forecast_eval, "run", lambda d: {})
    monkeypatch.setattr(pipeline.forecast_eval, "write_lessons", lambda d: None)
    monkeypatch.setattr(pipeline.quality_report, "run_report", lambda d: None)
    monkeypatch.setattr(pipeline.canary, "run_canary",
                        lambda *a, **kw: calls.__setitem__("canary", calls["canary"] + 1) or {})
    monkeypatch.setattr(pipeline.alerts_ranker, "rank_global_alerts",
                        lambda *a, **kw: calls.__setitem__("alerts", calls["alerts"] + 1) or [])

    real_meter = usage.Meter

    def meter():
        m = real_meter()
        m.add("gpt-6-luna", int(spent_before_loop / usage.price_of("gpt-6-luna")[0] * 1_000_000), 0)
        return m

    monkeypatch.setattr(pipeline.usage, "Meter", meter)

    def assemble(name, iso2, *a, **kw):
        calls["assembled"].append(iso2)
        raise RuntimeError("stop here: the country's paid work would start")

    monkeypatch.setattr(pipeline, "assemble_country", assemble)
    pipeline.run_etl(only=["PT", "KW", "US"])
    return calls, ai.WEEKLY_CAP_USD


def test_a_run_over_its_weekly_cap_scores_no_further_country(monkeypatch):
    from backend.llm import constants as ai
    calls, cap = _quiet_run(monkeypatch, spent_before_loop=ai.WEEKLY_CAP_USD + 0.01)
    assert calls["assembled"] == []                 # no country's paid work began
    assert calls["canary"] == 0 and calls["alerts"] == 0
    closing = calls["ledger"][-1]
    assert closing["job_type"] == "run" and closing["status"] == "budget_exhausted"
    assert "cap" in closing["detail"]["budget"]


def test_a_run_under_its_cap_runs_every_country(monkeypatch):
    calls, cap = _quiet_run(monkeypatch, spent_before_loop=0.0)
    assert cap == 10.0
    assert sorted(calls["assembled"]) == ["KW", "PT", "US"]
    assert calls["ledger"][-1]["status"] == "ok"


# --- What reads the database cannot write it (step 7c) ------------------------


class _Conn:
    def __init__(self):
        self.sessions = []

    def set_session(self, **kw):
        self.sessions.append(kw)


def test_connections_opened_under_read_only_are_read_only(monkeypatch):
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


def test_the_audit_the_backup_and_the_week_report_read_through_read_only_connections(monkeypatch, tmp_path):
    """All three read the production database; none may be able to change it."""
    from backend.data_upsert import backup
    from backend.llm import db_audit, step7c_week

    seen = []
    monkeypatch.setattr(db_audit, "_run", lambda label, only: seen.append(db._READ_ONLY.get()) or {})
    db_audit.run("t")
    monkeypatch.setattr(db, "announce", lambda: ("h", "neondb"))
    monkeypatch.setattr(backup, "backup_paths", lambda *a, **kw: {"country": _Missing()})
    monkeypatch.setattr(backup, "BACKUP_DIR", tmp_path)
    monkeypatch.setattr(backup.store, "dump_table_csv", lambda t, p: seen.append(db._READ_ONLY.get()) or 0)
    backup.run_backup()
    monkeypatch.setattr(step7c_week, "_ledger_rows", lambda d: seen.append(db._READ_ONLY.get()) or {})
    monkeypatch.setattr(step7c_week, "country", lambda *a: None)
    step7c_week.week(RUN, None)
    assert seen == [True, True, True]


class _Missing:
    name = "x.csv"

    def exists(self):
        return False


def test_a_backup_filename_names_its_database_and_label():
    import datetime as _dt
    from backend.data_upsert import backup
    files = backup.backup_paths("neondb", _dt.date(2026, 11, 29), label="first")
    assert len(files) == 12
    assert files["risk_snapshot"].name == "2026-11-29-neondb-first-risk_snapshot.csv"
    assert backup.backup_paths("neondb", _dt.date(2026, 11, 29))["country"].name == "2026-11-29-neondb-country.csv"
    with pytest.raises(ValueError):
        backup.backup_paths("neondb", _dt.date(2026, 11, 29), label="../x")


def test_a_backup_never_overwrites(monkeypatch, tmp_path):
    from backend.data_upsert import backup

    monkeypatch.setattr(db, "announce", lambda: ("h", "neondb"))
    monkeypatch.setattr(backup, "BACKUP_DIR", tmp_path)
    taken = backup.backup_paths("neondb", dt.datetime.now(dt.timezone.utc).date(), directory=tmp_path)["country"]
    taken.write_text("kept", encoding="utf-8")
    monkeypatch.setattr(backup.store, "dump_table_csv", lambda t, p: pytest.fail("dumped over a backup"))
    with pytest.raises(SystemExit, match="refusing to overwrite"):
        backup.run_backup()
    assert taken.read_text(encoding="utf-8") == "kept"


def test_the_audit_label_defaults_to_today_and_only_is_a_comma_list(monkeypatch):
    from backend.llm import db_audit

    got = []
    monkeypatch.setattr(db, "announce", lambda: ("h", "neondb"))
    monkeypatch.setattr(db_audit, "run", lambda label, only=None: got.append((label, only)))
    db_audit.run_audit()
    db_audit.run_audit(label="before", only="stamps, caches")
    assert got == [(dt.datetime.now(dt.timezone.utc).date().isoformat(), None), ("before", ["stamps", "caches"])]


@pytest.mark.parametrize("before, after", [
    ("A='1'\nOLD='x'\nB='2'\n", "A='1'\nNEW='u'\nB='2'\n"),          # the old name's line becomes the new one
    ("A='1'\nNEW='old'\nOLD='x'\n", "A='1'\nNEW='u'\n"),             # both present: one line is left
    ("A='1'\n", "A='1'\nNEW='u'\n"),                                 # neither: appended
])
def test_creating_the_readonly_role_leaves_one_line_under_the_new_name(monkeypatch, tmp_path, before, after):
    from backend.util import readonly_role

    path = tmp_path / ".env"
    path.write_text(before.replace("OLD", readonly_role.OLD_VAR).replace("NEW", readonly_role.VAR), encoding="utf-8")
    monkeypatch.setattr(readonly_role, "ENV_FILE", path)
    readonly_role._write_env("u")
    assert path.read_text(encoding="utf-8") == after.replace("NEW", readonly_role.VAR)
    assert readonly_role.VAR == "READONLY_DATABASE_URL"

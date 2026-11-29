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

@pytest.mark.parametrize("env, message", [
    ({}, "RISK_DB_TARGET is not set"),
    ({"RISK_DB_TARGET": "staging"}, "not a known target"),
    ({"RISK_DB_TARGET": "prod"}, "no production database yet"),
    ({"RISK_DB_TARGET": "prod", "DEV_DATABASE_URL": "postgresql://dev/db"}, "no production database yet"),
    ({"RISK_DB_TARGET": "dev"}, "DEV_DATABASE_URL is empty"),
])
def test_an_unnamed_or_empty_database_target_fails_before_connecting(monkeypatch, env, message):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    with pytest.raises(db.DbTargetError, match=message):
        conftest.ORIGINALS["db.connect"]()


def test_prod_never_falls_back_to_the_dev_url(monkeypatch):
    monkeypatch.setenv("RISK_DB_TARGET", "prod")
    monkeypatch.setenv("DEV_DATABASE_URL", "postgresql://dev/db")
    monkeypatch.setenv("DATABASE_URL", "postgresql://bare/db")
    with pytest.raises(db.DbTargetError):
        db.url_for()


# --- The same-day guard -----------------------------------------------------

def test_a_country_already_scored_today_is_skipped_before_anything_is_paid_for(monkeypatch):
    def forbidden(*a, **kw):
        raise AssertionError("reached past the same-day guard")

    monkeypatch.setattr(pipeline.provenance, "git_sha", lambda: "abc123")
    monkeypatch.setattr(pipeline.db, "announce", lambda: "dev")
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
    monkeypatch.setattr(pipeline.db, "announce", lambda: "dev")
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


# --- Measurement code never writes what the dashboard and the ledger read ----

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
def test_measurement_code_refuses_to_write_production_tables(monkeypatch, table, write):
    cur = support.fake_db(monkeypatch)
    with db.measurement("step5e"):
        with pytest.raises(db.ProductionWriteRefused, match=table):
            write()
    assert cur.executed == []                     # refused before anything was sent


def test_measurement_code_may_still_write_its_evidence_and_diagnostics(monkeypatch):
    cur = support.fake_db(monkeypatch)
    monkeypatch.setattr(store.extras, "execute_values", lambda cur, sql, batch, **kw: cur.execute(sql))
    with db.measurement("scorer_measure"):
        store.write_artifacts([("h", {"x": 1})], kind="digest", version="v", model="m")
        store.upsert_articles([{"url": "https://x.example/1", "content_sha256": "h"}])
        store.write_diagnostic(country_iso2="PT", run_date=RUN, kind="replay", model="m", payload={})
    assert len(cur.executed) >= 3


def test_outside_a_measurement_production_writes_proceed(monkeypatch):
    support.duck_db(monkeypatch, "risk_snapshot")
    assert db.measuring() is None
    store.upsert_snapshot(_snapshot())


def test_a_measurement_entry_point_runs_as_a_measurement(monkeypatch):
    """`db.measurement_entry` puts everything its function does under the
    refusal: the body sees `db.measuring()` set, and a production write
    inside it raises. (The measurement modules that used it are at git tag
    `v2-research-archive`; the decorator stays until the next phase.)"""
    seen = []

    @db.measurement_entry("a-measurement")
    def main():
        seen.append(db.measuring())
        store.write_ledger(job_type="etl", run_date=RUN, status="ok")

    support.fake_db(monkeypatch)
    with pytest.raises(db.ProductionWriteRefused):
        main()
    assert seen == ["a-measurement"]
    assert db.measuring() is None


@pytest.mark.parametrize("table, write", PRODUCTION_WRITES, ids=[f"{t}-{i}" for i, (t, _) in enumerate(PRODUCTION_WRITES)])
def test_the_benchmark_cannot_write_a_production_table(monkeypatch, table, write):
    from backend.benchmark import run as benchmark

    sent = []
    monkeypatch.setattr(db, "connect", lambda *a, **kw: sent.append(1) or support.FakeConn(support.FakeCursor()))
    with benchmark.no_database():
        with pytest.raises((db.ProductionWriteRefused, benchmark.DatabaseForbidden)):
            write()
    assert sent == []                              # refused before any connection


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
    monkeypatch.setattr(pipeline.db, "announce", lambda: "dev")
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


# --- Prod is never measured, and what reads prod cannot write it (step 7c) ----


def test_a_measurement_entry_point_refuses_the_prod_target(monkeypatch):
    """Not only the production tables: a measurement does not start against prod."""
    ran = []

    @db.measurement_entry("a-measurement")
    def main():
        ran.append(1)

    monkeypatch.setenv("RISK_DB_TARGET", "prod")
    with pytest.raises(db.MeasurementOnProdRefused, match="a-measurement"):
        main()
    assert ran == []


class _Conn:
    def __init__(self):
        self.sessions = []

    def set_session(self, **kw):
        self.sessions.append(kw)


def test_connections_opened_under_read_only_are_read_only(monkeypatch):
    import psycopg2
    opened = []
    monkeypatch.setattr(psycopg2, "connect", lambda url: opened.append(_Conn()) or opened[-1])
    monkeypatch.setattr(db, "url_for", lambda target=None: "postgresql://x/y")
    from conftest import ORIGINALS
    monkeypatch.setattr(db, "connect", ORIGINALS["db.connect"])
    db.connect()
    with db.read_only():
        db.connect()
    db.connect()
    assert [c.sessions for c in opened] == [[], [{"readonly": True}], []]


def test_the_audit_and_the_backup_read_through_read_only_connections(monkeypatch):
    """Both are run against prod; neither may be able to change it."""
    from backend.data_upsert import backup
    from backend.llm import db_audit

    seen = []
    monkeypatch.setenv("RISK_DB_TARGET", "prod")
    monkeypatch.setattr(db_audit, "_run", lambda label, only, target: seen.append(db._READ_ONLY.get()) or {})
    db_audit.run("t")
    monkeypatch.setattr(db, "announce", lambda: "prod")
    monkeypatch.setattr(db, "where", lambda url=None: ("h", "neondb"))
    monkeypatch.setattr(backup, "backup_paths", lambda *a, **kw: {"country": _Missing()})
    monkeypatch.setattr(backup.BACKUP_DIR.__class__, "mkdir", lambda *a, **kw: None)
    monkeypatch.setattr(backup.store, "dump_table_csv", lambda t, p: seen.append(db._READ_ONLY.get()) or 0)
    backup.run_backup()
    assert seen == [True, True]


class _Missing:
    name = "x.csv"

    def exists(self):
        return False


def test_a_backup_filename_names_its_target():
    import datetime as _dt
    from backend.data_upsert import backup
    files = backup.backup_paths("prod", "neondb", _dt.date(2026, 11, 29), label="first")
    assert len(files) == 12
    assert files["risk_snapshot"].name == "2026-11-29-prod-neondb-first-risk_snapshot.csv"
    with pytest.raises(ValueError):
        backup.backup_paths("prod", "neondb", _dt.date(2026, 11, 29), label="../x")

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

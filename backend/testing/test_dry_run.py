"""`etl --dry-run`, from the side of production, which it may read and never write.

Production is a fake psycopg2 connection that answers reads and raises on any write; the week is a stub that writes
through the store as the weekly run does.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

import psycopg2
import pytest

from backend.data_upsert import store
from backend.util import db, dry_run, paths

RUN = dt.datetime.now(dt.timezone.utc).date()

#: The real `db.connect`, the code under test; the suite's guard replaces it for every test.
REAL_CONNECT = db.connect


class Production:
    """A production database that serves every SELECT empty and refuses anything else, as a read-only session does."""

    def __init__(self) -> None:
        self.opened: list[bool] = []
        self.statements: list[str] = []

    def connect(self, *a: Any, **kw: Any) -> Any:
        """Open a session; it is read-only only if `set_session(readonly=True)` is called on it."""
        outer, state = self, {"readonly": False}

        class Cur:
            description: list[tuple[str]] = [("x",)]

            def execute(self, sql: str, params: Any = None) -> None:
                outer.statements.append(" ".join(sql.split()))
                if not sql.lstrip().upper().startswith("SELECT") or not state["readonly"]:
                    raise psycopg2.errors.ReadOnlySqlTransaction("cannot execute in a read-only transaction")

            def fetchall(self) -> list[tuple]:
                return []

            def __enter__(self) -> Any:
                return self

            def __exit__(self, *exc: object) -> bool:
                return False

        class Conn:
            def set_session(self, readonly: bool = False, **kw: Any) -> None:
                state["readonly"] = readonly

            def cursor(self, *a: Any, **kw: Any) -> Cur:
                return Cur()

            def rollback(self) -> None:
                pass

            def close(self) -> None:
                outer.opened.append(state["readonly"])

        return Conn()


@pytest.fixture
def production(monkeypatch: pytest.MonkeyPatch) -> Production:
    """Route every psycopg2 connection to the read-only fake production."""
    prod = Production()
    monkeypatch.setattr(db, "connect", REAL_CONNECT)
    monkeypatch.setattr(psycopg2, "connect", prod.connect)
    monkeypatch.setattr(db, "database_url", lambda: "postgresql://owner@prod-host/prod")
    from backend.data_upsert import schema
    monkeypatch.setattr(schema, "drift", lambda cur: {})
    return prod


def _snapshot(iso2: str) -> dict[str, Any]:
    """Return the smallest snapshot the store writes."""
    return {"country_iso2": iso2, "run_date": RUN, "score_12m": 30, "score_3m": 30, "prompt_version": "pv",
            "manifest": {"census": {"indicators": {"resolved_by_ledger": {}}, "articles": {"selected": 0}},
                         "scoring": {"ledgers": {}, "data_scores": {}, "indicators": {}}, "indicators": []}}


def _week(written: list[str]) -> Any:
    """Return a stand-in for `run_etl` that writes as the weekly run does and records where `connect` led."""
    def run_etl(only: list[str] | None = None) -> None:
        for iso2 in only or []:
            store.upsert_snapshot(_snapshot(iso2))
            store.write_ledger(job_type="etl", country_iso2=iso2, run_date=RUN, status="ok", spend_usd=0.01)
        written.append(type(db.connect()).__name__)
    return run_etl


def _dry_run(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, written: list[str]) -> Path:
    """Run the dry run for PT with the week stubbed and the panels empty."""
    from backend.util import pipeline
    monkeypatch.setattr(pipeline, "run_etl", _week(written))
    monkeypatch.setattr(paths, "PANEL_DIR", tmp_path / "no-panels")
    monkeypatch.setattr(dry_run, "_data_before", lambda iso2, today: {"data_scores": {}, "inflation": None})
    return dry_run.run(only=["PT"], out_dir=tmp_path / "out")


def test_the_dry_run_reads_production_read_only_and_writes_only_its_stand_in(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path, production: Production) -> None:
    written: list[str] = []
    folder = _dry_run(monkeypatch, tmp_path, written)
    assert production.opened == [True]                       # one connection, read-only
    assert production.statements and all(s.startswith("SELECT") for s in production.statements)
    assert written == ["ShadowConn"]                          # inside the week, connect() is the stand-in
    report = json.loads((folder / "PT.json").read_text(encoding="utf-8"))
    assert report["scored"] is True and report["score_12m"] == 30
    assert json.loads((folder / "summary.json").read_text(encoding="utf-8"))["countries"] == ["PT"]


def test_a_write_on_the_production_connection_is_refused(production: Production) -> None:
    with db.read_only():
        conn = db.connect()
    with pytest.raises(psycopg2.errors.ReadOnlySqlTransaction):
        with conn.cursor() as cur:
            cur.execute("INSERT INTO risk_snapshot (country_iso2) VALUES ('PT')")


def test_inside_the_stand_in_no_write_reaches_production(monkeypatch: pytest.MonkeyPatch) -> None:
    import duckdb

    from backend.util import shadow

    monkeypatch.setattr(db, "connect", REAL_CONNECT)
    monkeypatch.setattr(psycopg2, "connect", lambda *a, **kw: pytest.fail("production was opened"))
    monkeypatch.setattr(db, "database_url", lambda: "postgresql://owner@prod-host/prod")
    con = duckdb.connect()
    shadow.create_tables(con)
    with db.shadow(con):
        store.upsert_snapshot(_snapshot("PT"))
        store.write_ledger(job_type="etl", country_iso2="PT", run_date=RUN, status="ok")
    assert con.execute("SELECT count(*) FROM risk_snapshot").fetchone() == (1,)
    assert con.execute("SELECT count(*) FROM run_ledger").fetchone() == (1,)
    assert not db.in_shadow()

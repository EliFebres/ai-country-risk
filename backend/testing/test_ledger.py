"""`run_ledger` and the usage meter, from the side of whoever reads the cost.

A retry keeps the failure it retried (every attempt is a row), and every
reader that wants one row per unit of work takes the latest `started_at`.
The store's and the readers' own SQL runs against an in-process DuckDB, with
the step 7a retry check's two attempts as the row fixture. The meter is read
by every cap and every cost line: reasoning tokens are output, cached input is
billed at its own rate.
"""

import datetime as dt

import pytest

import support
from backend.data_upsert import store
from backend.llm import db_audit, step7c_week
from backend.util import usage

RUN = dt.date(2026, 11, 29)
RETRY = support.load_json(support.FIXTURES / "step7a" / "ledger_retry.json")["rows"]


def _attempts(monkeypatch, job="etl", iso2="PT"):
    con = support.duck_db(monkeypatch, "run_ledger", "risk_snapshot", "country_outlook")
    for status, started in RETRY:                       # error, then ok a second later
        store.write_ledger(job_type=job, country_iso2=iso2, run_date=RUN, status=status,
                           started_at=dt.datetime.fromisoformat(started), spend_usd=0.1)
    return con


def test_a_retry_keeps_every_attempt(monkeypatch):
    con = _attempts(monkeypatch)
    assert [r[0] for r in con.execute("SELECT status FROM run_ledger ORDER BY started_at").fetchall()] == ["error", "ok"]
    assert [r["status"] for r in store.read_ledger(RUN, every_attempt=True)] == ["error", "ok"]


def test_closing_an_attempt_updates_its_own_row(monkeypatch):
    con = support.duck_db(monkeypatch, "run_ledger")
    t = store.write_ledger(job_type="run", run_date=RUN, status="running")
    store.write_ledger(job_type="run", run_date=RUN, status="ok", started_at=t)
    assert con.execute("SELECT status FROM run_ledger").fetchall() == [("ok",)]


def test_every_reader_takes_the_latest_attempt(monkeypatch):
    con = _attempts(monkeypatch)
    assert [r["status"] for r in store.read_ledger(RUN)] == ["ok"]
    assert store.read_latest_ledger("etl", country_iso2="PT")["status"] == "ok"
    # The two readers outside the store, each with its own SQL.
    con.execute("UPDATE run_ledger SET spend_usd = 0.2 WHERE status = 'ok'")
    assert step7c_week._ledger_rows(RUN)["PT"]["etl"]["usd"] == 0.2
    cur = support.DuckCursor(con)
    con.execute("INSERT INTO risk_snapshot (country_iso2, run_date, score_12m, score_3m, manifest) "
                "VALUES ('PT', ?, 40, 40, '{}')", [RUN])
    monkeypatch.setattr(db_audit, "SINCE_STAMPS", RUN)
    got = db_audit.check_stamps(cur)
    assert got["snapshots"][0]["cost_usd"] == 0.2


def test_every_ledger_row_says_which_machine_and_which_database(monkeypatch):
    import socket
    con = support.duck_db(monkeypatch, "run_ledger")
    monkeypatch.setattr(socket, "gethostname", lambda: "minipc")
    store.write_ledger(job_type="etl", country_iso2="PT", run_date=RUN, status="ok")
    assert con.execute("SELECT host, db_host, db_name FROM run_ledger").fetchone() == ("minipc", "test-host", "test-db")


# --- The meter --------------------------------------------------------------

def test_reasoning_tokens_are_billed_as_output():
    model = "gpt-6-luna"
    inp, out = usage.price_of(model)
    m = usage.Meter()
    m.add_response(model, {"raw": support.Raw(input_tokens=1_000_000, output_tokens=200_000, reasoning=150_000)})
    assert m.reasoning_tokens == 150_000
    assert m.spend_usd == pytest.approx(inp + 0.2 * out)   # the 150k are inside the 200k, billed once, as output


def test_cached_input_is_billed_at_the_cached_rate():
    model = "gpt-6-luna"
    inp, out = usage.price_of(model)
    cached_rate = usage.CACHED_INPUT_USD_PER_1M[model]
    assert cached_rate < inp
    m = usage.Meter()
    m.add_response(model, {"raw": support.Raw(input_tokens=1_000_000, output_tokens=0, cached=400_000)})
    assert m.cached_input_tokens == 400_000
    assert m.spend_usd == pytest.approx(0.6 * inp + 0.4 * cached_rate)
    # A model with no cached rate bills cached tokens as plain input.
    other = next(k for k in usage.PRICES_USD_PER_1M if k not in usage.CACHED_INPUT_USD_PER_1M)
    assert usage.cost_usd(other, 1_000_000, 0, cached_input_tokens=400_000) == pytest.approx(usage.price_of(other)[0])

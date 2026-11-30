"""Shared helpers for the suite: stored fixtures, a recording cursor, a fake model.

Nothing here reaches a service. The fakes stand in at the boundaries the
product code already has: ``db.connect`` (a connection whose cursor records
every statement), and the ``structured`` client that ``score_country`` and
``digest_text`` accept (scripted replies).
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

BACKEND = Path(__file__).resolve().parents[1]
#: Test-only fixtures. Copies of measurement files keep their measurement
#: folder's layout (`step6/gate.json` was `backend/measurements/step6/gate.json`,
#: at git tag `v2-research-archive`); the freeze test's are under `freeze/`.
FIXTURES = Path(__file__).resolve().parent / "fixtures"
#: What the benchmark, the canary and the noise-floor loader read, one copy.
BENCHMARK_FIXTURES = BACKEND / "benchmark" / "fixtures"


@contextlib.contextmanager
def logging_restored():
    """Whatever a test does to logging (`main.main` calls `log.configure()`)
    is undone after it: the root logger's handlers and level, and the level of
    every logger the one setup touches."""
    import logging

    from backend.util import log

    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    levels = {name: logging.getLogger(name).level for name in log.QUIETED}
    try:
        yield
    finally:
        root.handlers[:] = handlers
        root.setLevel(level)
        for name, lvl in levels.items():
            logging.getLogger(name).setLevel(lvl)


def load_json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_jsonl(path: Path) -> List[Dict[str, Any]]:
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def squash(sql: str) -> str:
    return " ".join(sql.split())


class FakeCursor:
    """Records every statement; answers from a script.

    ``answers`` maps a substring of the SQL to what ``fetchone``/``fetchall``
    return after a statement containing it. The first matching substring
    wins; an unmatched query fetches ``None`` / ``[]``.
    """

    def __init__(self, answers: Optional[Dict[str, Any]] = None):
        self.executed: List[tuple] = []
        self.answers = answers or {}
        self._last = None
        self.rowcount = 1

    def execute(self, sql, params=None):
        self.executed.append((squash(sql), params))
        self._last = squash(sql)

    def _answer(self):
        for needle, value in self.answers.items():
            if self._last and needle in self._last:
                return value(self._last, self.executed[-1][1]) if callable(value) else value
        return None

    def fetchone(self):
        got = self._answer()
        if isinstance(got, list):
            return got[0] if got else None
        return got

    def fetchall(self):
        got = self._answer()
        if got is None:
            return []
        return got if isinstance(got, list) else [got]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def sql(self, needle: str = "") -> List[str]:
        return [s for s, _ in self.executed if needle in s]


class FakeConn:
    def __init__(self, cur: FakeCursor):
        self.cur = cur
        self.committed = False
        self.rolled_back = False
        self.autocommit = True

    def cursor(self, *a, **kw):
        return self.cur

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def fake_db(monkeypatch, cur: Optional[FakeCursor] = None) -> FakeCursor:
    """Route every ``db.connect`` in the backend to one recording cursor."""
    from backend.util import db

    cur = cur or FakeCursor()
    monkeypatch.setattr(db, "connect", lambda *a, **kw: FakeConn(cur))
    return cur


class DuckCursor:
    """A psycopg2-shaped cursor over an in-process DuckDB.

    The store's own SQL runs unchanged against tables created from
    `schema.TABLES`: ``%s`` placeholders become ``?``, a psycopg2 ``Json``
    parameter becomes its text, and a JSON column comes back decoded, as
    psycopg2 returns ``jsonb``. No server, no socket.
    """

    def __init__(self, con):
        self.con = con
        self.rowcount = -1
        self._rows: List[tuple] = []
        self.executed: List[str] = []

    @staticmethod
    def _param(p):
        if hasattr(p, "adapted"):                 # psycopg2.extras.Json
            return json.dumps(p.adapted, default=str)
        return p

    def execute(self, sql, params=None):
        text = sql.replace("%s", "?")
        self.executed.append(squash(text))
        args = [self._param(p) for p in (params or ())]
        res = self.con.execute(text, args)
        try:
            rows = res.fetchall()
        except Exception:  # noqa: BLE001 - a statement with no result set
            rows = []
        desc = res.description or []
        json_cols = [i for i, d in enumerate(desc) if str(d[1]).upper() == "JSON"]
        if json_cols:
            rows = [tuple(json.loads(v) if i in json_cols and isinstance(v, str) else v
                          for i, v in enumerate(r)) for r in rows]
        head = squash(text).split(" ", 1)[0].upper()
        if head in ("UPDATE", "DELETE", "INSERT") and rows and len(rows[0]) == 1 and desc and desc[0][0] == "Count":
            self.rowcount = int(rows[0][0])
            rows = []
        self._rows = rows

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class DuckConn:
    def __init__(self, con):
        self.con = con
        self.autocommit = True

    def cursor(self, *a, **kw):
        return DuckCursor(self.con)

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


def duck_db(monkeypatch, *tables: str):
    """Create `tables` (from `schema.TABLES`) in a fresh in-memory DuckDB and
    route every ``db.connect`` to it. Returns the DuckDB connection."""
    import re

    import duckdb

    from backend.data_upsert import schema
    from backend.util import db

    con = duckdb.connect()
    # Postgres's existence probe; every table asked about here was created.
    con.execute("CREATE MACRO to_regclass(name) AS name")
    for name in tables:
        ddl = "\n".join(line.split("--", 1)[0] for line in schema.TABLES[name].splitlines())
        ddl = re.sub(r"REFERENCES\s+\w+\s*\([^)]*\)(\s+ON DELETE \w+)?", "", ddl.replace("JSONB", "JSON"))
        con.execute(ddl)
    monkeypatch.setattr(db, "connect", lambda *a, **kw: DuckConn(con))
    monkeypatch.setattr(db, "where", lambda *a, **kw: ("test-host", "test-db"))
    return con


class Raw:
    """What LangChain's ``include_raw`` puts under ``raw``."""

    def __init__(self, finish="stop", input_tokens=100, output_tokens=50, reasoning=0, cached=0):
        self.response_metadata = {"finish_reason": finish, "model_name": "fake"}
        self.usage_metadata = {
            "input_tokens": input_tokens, "output_tokens": output_tokens,
            "output_token_details": {"reasoning": reasoning},
            "input_token_details": {"cache_read": cached},
        }


class FakeStructured:
    """A structured-output client that returns scripted parsed answers.

    Each script item is either a parsed object, ``(finish_reason, parsed)``,
    or an exception instance to raise. ``prompts`` keeps every message list.
    """

    def __init__(self, script: Iterable[Any]):
        self.script = list(script)
        self.prompts: List[Any] = []

    def invoke(self, messages):
        self.prompts.append(messages)
        item = self.script.pop(0)
        if isinstance(item, BaseException):
            raise item
        finish, parsed = item if isinstance(item, tuple) else ("stop", item)
        return {"parsed": parsed, "raw": Raw(finish), "parsing_error": None}


# --- answers in the scorer's shape -------------------------------------------

def blank_answer(**questions) -> Dict[str, Any]:
    """A validated-answer dict: every question null unless given as ``Q=level``
    or ``Q=(level, [evidence])``."""
    from backend.llm import instrument

    out = {"questions": {}, "scheduled_events": [], "condition_flags": {f: False for f in instrument.CONDITION_FLAGS},
           "bullet_summary": ""}
    for qid in instrument.QUESTION_IDS:
        spec = questions.get(qid)
        if spec is None:
            out["questions"][qid] = {"level": None, "evidence": [], "quote": "", "note": ""}
        else:
            level, evidence = spec if isinstance(spec, tuple) else (spec, ["a1"])
            out["questions"][qid] = {"level": level, "evidence": list(evidence), "quote": "", "note": ""}
    return out


def raw_answer(run_date: dt.date, **over) -> Dict[str, Any]:
    """An unvalidated model answer (questions at the top level)."""
    from backend.llm import instrument

    base = {qid: {"evidence": [], "quote": "", "note": "", "level": None} for qid in instrument.QUESTION_IDS}
    base["scheduled_events"] = []
    base["condition_flags"] = {f: False for f in instrument.CONDITION_FLAGS}
    base["bullet_summary"] = ""
    base.update(over)
    return base


def calls_from(answers: List[Dict[str, Any]]) -> Callable[[int], Dict[str, Any]]:
    """A ``call_fn`` for ``combine.run_scoring`` that serves answers in order and
    records how many were asked for."""
    asked: List[int] = []

    def call(i):
        asked.append(i)
        return {"answer": answers[i], "failed": None}

    call.asked = asked
    return call

"""Shared helpers for the suite: stored fixtures, a recording cursor, a fake model.

The fakes stand in at boundaries the product already has: ``db.connect`` and the ``structured`` client.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any

import pytest

BACKEND = Path(__file__).resolve().parents[1]
#: Test-only fixtures. Copies of measurement files keep their measurement
#: folder's layout (archived at git tag `v2-research-archive`); the freeze
#: test's are under `freeze/`.
FIXTURES = Path(__file__).resolve().parent / "fixtures"
#: What the benchmark, the canary and the noise-floor loader read, one copy.
BENCHMARK_FIXTURES = BACKEND / "benchmark" / "fixtures"


@contextlib.contextmanager
def logging_restored() -> Iterator[None]:
    """Undo whatever a test does to logging (`main.main` calls `log.configure()`).

    Restores the root logger's handlers and level, and every logger the one setup quiets.
    """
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
    """Return the decoded JSON file at `path`."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    """Return one decoded object per non-blank line of the JSONL file at `path`."""
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def squash(sql: str) -> str:
    """Collapse every run of whitespace in `sql` to one space."""
    return " ".join(sql.split())


class FakeCursor:
    """Records every statement; answers from a script.

    ``answers`` maps a substring of the SQL to what ``fetchone``/``fetchall``
    return after a statement containing it (a value, or a callable of the SQL
    and its params). The first matching substring wins; an unmatched query
    fetches ``None`` / ``[]``.
    """

    def __init__(self, answers: dict[str, Any] | None = None) -> None:
        self.executed: list[tuple] = []
        self.answers = answers or {}
        self._last: str | None = None
        self.rowcount = 1

    def execute(self, sql: str, params: Any = None) -> None:
        """Record the statement, whitespace squashed, with its params."""
        self.executed.append((squash(sql), params))
        self._last = squash(sql)

    def _answer(self) -> Any:
        """Return the scripted answer for the last statement, or None."""
        for needle, value in self.answers.items():
            if self._last and needle in self._last:
                return value(self._last, self.executed[-1][1]) if callable(value) else value
        return None

    def fetchone(self) -> Any:
        """Return the first row of the scripted answer, or None."""
        got = self._answer()
        if isinstance(got, list):
            return got[0] if got else None
        return got

    def fetchall(self) -> list[Any]:
        """Return the scripted answer as a list of rows."""
        got = self._answer()
        if got is None:
            return []
        return got if isinstance(got, list) else [got]

    def __enter__(self) -> FakeCursor:
        return self

    def __exit__(self, *exc: object) -> bool:
        return False

    def sql(self, needle: str = "") -> list[str]:
        """Return every executed statement containing `needle`, in order."""
        return [s for s, _ in self.executed if needle in s]


class FakeConn:
    """A connection that hands out one `FakeCursor` and records commit and rollback."""

    def __init__(self, cur: FakeCursor) -> None:
        self.cur = cur
        self.committed = False
        self.rolled_back = False
        self.autocommit = True

    def cursor(self, *a: Any, **kw: Any) -> FakeCursor:
        """Return the one recording cursor."""
        return self.cur

    def commit(self) -> None:
        """Record a commit."""
        self.committed = True

    def rollback(self) -> None:
        """Record a rollback."""
        self.rolled_back = True

    def close(self) -> None:
        """Do nothing: there is nothing to close."""
        pass

    def __enter__(self) -> FakeConn:
        return self

    def __exit__(self, *exc: object) -> bool:
        return False


def fake_db(monkeypatch: pytest.MonkeyPatch, cur: FakeCursor | None = None) -> FakeCursor:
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

    def __init__(self, con: Any) -> None:
        self.con = con
        self.rowcount = -1
        self._rows: list[tuple] = []
        self.executed: list[str] = []

    @staticmethod
    def _param(p: Any) -> Any:
        """Return a parameter as DuckDB takes it: a psycopg2 `Json` as its text."""
        if hasattr(p, "adapted"):                 # psycopg2.extras.Json
            return json.dumps(p.adapted, default=str)
        return p

    def execute(self, sql: str, params: Any = None) -> None:
        """Run the statement, keep its rows (JSON decoded) and set `rowcount` for a write."""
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

    def fetchone(self) -> tuple | None:
        """Return the first row of the last statement, or None."""
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[tuple]:
        """Return every row of the last statement."""
        return list(self._rows)

    def __enter__(self) -> DuckCursor:
        return self

    def __exit__(self, *exc: object) -> bool:
        return False


class DuckConn:
    """A psycopg2-shaped connection over an in-process DuckDB."""

    def __init__(self, con: Any) -> None:
        self.con = con
        self.autocommit = True

    def cursor(self, *a: Any, **kw: Any) -> DuckCursor:
        """Return a fresh cursor over the shared DuckDB connection."""
        return DuckCursor(self.con)

    def commit(self) -> None:
        """Do nothing: DuckDB here autocommits."""
        pass

    def rollback(self) -> None:
        """Do nothing: DuckDB here autocommits."""
        pass

    def close(self) -> None:
        """Do nothing: the DuckDB connection outlives each use."""
        pass


def duck_db(monkeypatch: pytest.MonkeyPatch, *tables: str) -> Any:
    """Create `tables` (from `schema.TABLES`) in a fresh in-memory DuckDB and route ``db.connect`` to it.

    Returns:
        The DuckDB connection.
    """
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

    def __init__(self, finish: str = "stop", input_tokens: int = 100, output_tokens: int = 50,
                 reasoning: int = 0, cached: int = 0) -> None:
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

    def __init__(self, script: Iterable[Any]) -> None:
        self.script = list(script)
        self.prompts: list[Any] = []

    def invoke(self, messages: Any) -> dict[str, Any]:
        """Record the messages and return (or raise) the next scripted item."""
        self.prompts.append(messages)
        item = self.script.pop(0)
        if isinstance(item, BaseException):
            raise item
        finish, parsed = item if isinstance(item, tuple) else ("stop", item)
        return {"parsed": parsed, "raw": Raw(finish), "parsing_error": None}


# --- answers in the scorer's shape -------------------------------------------

def blank_answer(**questions: Any) -> dict[str, Any]:
    """Return a validated-answer dict: every question null unless given as ``Q=level`` or ``Q=(level, [evidence])``."""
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


def raw_answer(run_date: dt.date, **over: Any) -> dict[str, Any]:
    """Return an unvalidated model answer (questions at the top level), with `over` applied."""
    from backend.llm import instrument

    base = {qid: {"evidence": [], "quote": "", "note": "", "level": None} for qid in instrument.QUESTION_IDS}
    base["scheduled_events"] = []
    base["condition_flags"] = {f: False for f in instrument.CONDITION_FLAGS}
    base["bullet_summary"] = ""
    base.update(over)
    return base


def calls_from(answers: list[dict[str, Any]]) -> Callable[[int], dict[str, Any]]:
    """Return a ``call_fn`` for ``combine.run_scoring`` that serves `answers` in order.

    The returned function records each index it was asked for in its ``asked`` attribute.
    """
    asked: list[int] = []

    def call(i: int) -> dict[str, Any]:
        asked.append(i)
        return {"answer": answers[i], "failed": None}

    call.asked = asked
    return call

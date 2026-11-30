"""A local stand-in for the database: the store's own SQL against an in-process DuckDB.

`etl --dry-run` seeds one from production through read-only connections, then runs the whole week
inside `db.shadow(...)`, where every `db.connect()` returns it, so nothing the week writes reaches
production. The suite runs the store against the same shim.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
from collections.abc import Sequence
from typing import Any

logger = logging.getLogger(__name__)

__all__ = ["ShadowCursor", "ShadowConn", "create_tables", "execute_values", "seed", "squash", "SEED_WINDOWS"]

#: Postgres-only SQL, rewritten for DuckDB: each the smallest change that lets the statement run.
SQL_SHIMS: tuple[tuple[str, str], ...] = (
    ("RETURNING (xmax = 0) AS inserted", "RETURNING true AS inserted"),
)

#: Tables seeded only for their recent rows, by `created_at`, in days: caches whose older rows are rarely read.
SEED_WINDOWS: dict[str, int] = {"article": 60, "llm_artifact": 120}

#: Tables the weekly run never reads, left empty.
SEED_SKIPPED: tuple[str, ...] = ("market_price",)


def squash(sql: str) -> str:
    """Collapse every run of whitespace in `sql` to one space."""
    return " ".join(sql.split())


class ShadowCursor:
    """A psycopg2-shaped cursor over an in-process DuckDB.

    `%s` placeholders become `?`, a psycopg2 `Json` parameter becomes its text, and a JSON column comes back
    decoded, as psycopg2 returns `jsonb`.
    """

    def __init__(self, con: Any) -> None:
        self.con = con
        self.rowcount = -1
        self._rows: list[tuple] = []
        self.executed: list[str] = []

    @staticmethod
    def _param(p: Any) -> Any:
        """Return a parameter as DuckDB takes it: a psycopg2 `Json` as its text."""
        if hasattr(p, "adapted"):
            return json.dumps(p.adapted, default=str)
        return p

    def execute(self, sql: str, params: Any = None) -> None:
        """Run the statement, keep its rows (JSON decoded) and set `rowcount` for a write."""
        for old, new in SQL_SHIMS:
            sql = sql.replace(old, new)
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

    def __enter__(self) -> ShadowCursor:
        return self

    def __exit__(self, *exc: object) -> bool:
        return False


class ShadowConn:
    """A psycopg2-shaped connection over an in-process DuckDB that outlives each use."""

    def __init__(self, con: Any) -> None:
        self.con = con
        self.autocommit = True

    def cursor(self, *a: Any, **kw: Any) -> ShadowCursor:
        """Return a fresh cursor over the shared DuckDB connection."""
        return ShadowCursor(self.con)

    def commit(self) -> None:
        """Do nothing: DuckDB here autocommits."""

    def rollback(self) -> None:
        """Do nothing: DuckDB here autocommits."""

    def close(self) -> None:
        """Do nothing: the DuckDB connection outlives each use."""

    def set_session(self, **kw: Any) -> None:
        """Do nothing: the shadow has no sessions."""


def create_tables(con: Any, tables: Sequence[str] | None = None) -> None:
    """Create `tables` (every table when None) from `schema.TABLES` in a DuckDB connection.

    Comments, foreign keys and `JSONB` are rewritten for DuckDB; `to_regclass` answers every name.

    Args:
        con: A DuckDB connection.
        tables: The table names, or None for all of `schema.TABLES`.
    """
    from backend.data_upsert import schema

    con.execute("CREATE MACRO to_regclass(name) AS name")
    for name in tables or list(schema.TABLES):
        ddl = "\n".join(line.split("--", 1)[0] for line in schema.TABLES[name].splitlines())
        ddl = re.sub(r"REFERENCES\s+\w+\s*\([^)]*\)(\s+ON DELETE \w+)?", "", ddl.replace("JSONB", "JSON"))
        con.execute(ddl)


def execute_values(cur: Any, sql: str, argslist: Any, template: str | None = None, page_size: int = 100,
                   fetch: bool = False) -> list[tuple]:
    """psycopg2's `execute_values` for a `ShadowCursor`: the `VALUES %s` expanded page by page.

    Args:
        cur: The cursor.
        sql: The statement, holding one `VALUES %s`.
        argslist: The rows.
        template: One row's placeholder template, or None for plain `%s` placeholders.
        page_size: Rows per statement.
        fetch: Whether to return what the statements return.

    Returns:
        The rows returned, when `fetch`.
    """
    rows = [tuple(r) for r in argslist]
    got: list[tuple] = []
    for start in range(0, len(rows), page_size):
        page = rows[start:start + page_size]
        tmpl = template or "(" + ",".join(["%s"] * len(page[0])) + ")"
        cur.execute(sql.replace("VALUES %s", "VALUES " + ",".join([tmpl] * len(page)), 1),
                    [p for r in page for p in r])
        if fetch:
            got += cur.fetchall()
    return got


def seed(con: Any, source: Any, *, today: dt.date) -> dict[str, int]:
    """Copy production's rows into the shadow, table by table, through `source` (a read-only connection).

    Every table is copied whole except `SEED_WINDOWS` (recent rows only) and `SEED_SKIPPED` (left empty).

    Args:
        con: The shadow's DuckDB connection, its tables created.
        source: A psycopg2 connection to production, opened under `db.read_only()`.
        today: The run date the windows count back from.

    Returns:
        Rows copied per table.
    """
    from backend.data_upsert import schema

    counts: dict[str, int] = {}
    for table in schema.TABLES:
        if table in SEED_SKIPPED:
            counts[table] = 0
            continue
        where, params = "", ()
        if table in SEED_WINDOWS:
            where, params = "WHERE created_at >= %s", (today - dt.timedelta(days=SEED_WINDOWS[table]),)
        with source.cursor() as cur:
            cur.execute(f"SELECT * FROM {table} {where}", params)
            cols = [d[0] for d in cur.description]
            rows = cur.fetchall()
        if rows:
            values = [tuple(json.dumps(v, default=str) if isinstance(v, (dict, list)) else v for v in r)
                      for r in rows]
            con.executemany(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", values)
        counts[table] = len(rows)
    return counts

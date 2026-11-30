"""The one database: every connection comes through `connect()`, from `DATABASE_URL`.

Every command that touches it names the host and database first (`announce`), and
`run_ledger` stores `where()`; tools other than the weekly run write under `restricted`. Inside
`shadow(...)` (the dry run) every connection is a local stand-in and production is never reached.
"""

from __future__ import annotations

import contextvars
import logging
import os
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from functools import lru_cache
from typing import Any, NamedTuple
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

__all__ = [
    "DATABASE_VAR",
    "database_url",
    "where",
    "redact",
    "connect",
    "announce",
    "DatabaseNotConfigured",
    "PRODUCTION_TABLES",
    "WriteRefused",
    "restricted",
    "restriction",
    "refuse_production_write",
    "refuse_diagnostic",
    "read_only",
    "shadow",
    "in_shadow",
    "execute_values",
    "transaction",
    "connection",
]

#: The one variable that holds the connection string.
DATABASE_VAR = "DATABASE_URL"


class DatabaseNotConfigured(RuntimeError):
    """`DATABASE_URL` is unset or empty."""


def database_url() -> str:
    """Return the connection string from `DATABASE_URL`.

    Returns:
        The connection string, stripped of surrounding whitespace.

    Raises:
        DatabaseNotConfigured: If `DATABASE_URL` is unset or empty.
    """
    url = (os.getenv(DATABASE_VAR) or "").strip()
    if not url:
        raise DatabaseNotConfigured(
            f"{DATABASE_VAR} is not set. Set it in backend/.env (see backend/.env.example) "
            f"to the owner connection string of the database, or export it."
        )
    return url


def where(url: str | None = None) -> tuple[str, str]:
    """Return the host and database a connection string names, never its credentials.

    Args:
        url: A connection string; None reads `DATABASE_URL`.

    Returns:
        ``(host, database)``, each ``"?"`` when the string does not name it.

    Raises:
        DatabaseNotConfigured: If `url` is None and `DATABASE_URL` is unset or empty.
    """
    parsed = urlparse(url or database_url())
    return (parsed.hostname or "?", (parsed.path or "").lstrip("/") or "?")


def redact(url: str | None = None) -> str:
    """Return a connection string safe to print: scheme, user, host, port, database.

    Args:
        url: A connection string; None reads `DATABASE_URL`.

    Returns:
        The string without its password.

    Raises:
        DatabaseNotConfigured: If `url` is None and `DATABASE_URL` is unset or empty.
    """
    parsed = urlparse(url or database_url())
    user = f"{parsed.username}@" if parsed.username else ""
    port = f":{parsed.port}" if parsed.port else ""
    return f"{parsed.scheme}://{user}{parsed.hostname or '?'}{port}/{(parsed.path or '').lstrip('/')}"


@lru_cache(maxsize=1)
def announce() -> tuple[str, str]:
    """Log the host and database once per process, before anything connects.

    Returns:
        ``(host, database)``, as `where()` gives them.

    Raises:
        DatabaseNotConfigured: If `DATABASE_URL` is unset or empty.
    """
    host, database = where()
    logger.info("database %s / %s", host, database)
    logger.info(f"[db] host={host}  database={database}")
    return host, database


# --- Only the weekly run writes what production reads -------------------------
# Tools such as `replay` and the benchmark run under `restricted`; the weekly run is unrestricted.

#: Tables only the weekly run writes: what the dashboard, the outlook and the forecast ledger read.
PRODUCTION_TABLES = ("risk_snapshot", "country_outlook", "watch_item", "run_ledger",
                     "economic_calendar_event", "market_price", "news_alert")


class _Restriction(NamedTuple):
    """The restricted tool in force and the diagnostic kinds it may write."""

    name: str
    diagnostics: frozenset[str]


_RESTRICTED: contextvars.ContextVar[_Restriction | None] = contextvars.ContextVar("restricted", default=None)


class WriteRefused(RuntimeError):
    """A restricted tool tried to write what it may not."""


@contextmanager
def restricted(name: str, diagnostics: Iterable[str] = ()) -> Iterator[None]:
    """Run the enclosed block as the tool `name`, refusing its production writes.

    Args:
        name: The tool's name, quoted in every refusal.
        diagnostics: The `snapshot_diagnostic` kinds the tool may write; others are refused.

    Yields:
        None, for the length of the block.
    """
    token = _RESTRICTED.set(_Restriction(name, frozenset(diagnostics)))
    try:
        yield
    finally:
        _RESTRICTED.reset(token)


def restriction() -> str | None:
    """Return the restricted tool in force.

    Returns:
        The tool's name, or None in the weekly run.
    """
    r = _RESTRICTED.get()
    return r.name if r is not None else None


def refuse_production_write(table: str) -> None:
    """Refuse a write to a `PRODUCTION_TABLES` table inside `restricted`; every such writer calls it first.

    Args:
        table: The table about to be written, quoted in the refusal.

    Raises:
        WriteRefused: Inside `restricted(...)`.
    """
    r = _RESTRICTED.get()
    if r is not None:
        raise WriteRefused(
            f"{r.name} may not write {table}: production tables "
            f"({', '.join(PRODUCTION_TABLES)}) are written by the weekly run only."
        )


def refuse_diagnostic(kind: str) -> None:
    """Refuse a `snapshot_diagnostic` row of a kind the restricted tool did not name.

    `store.write_diagnostic` calls it before it connects.

    Args:
        kind: The diagnostic kind about to be written.

    Raises:
        WriteRefused: Inside `restricted(...)`, for a kind the tool did not name.
    """
    r = _RESTRICTED.get()
    if r is not None and kind not in r.diagnostics:
        raise WriteRefused(
            f"{r.name} may write snapshot_diagnostic rows of kind "
            f"{', '.join(sorted(r.diagnostics)) or '(none)'} only, not {kind!r}."
        )


_READ_ONLY: contextvars.ContextVar[bool] = contextvars.ContextVar("read_only", default=False)


@contextmanager
def read_only() -> Iterator[None]:
    """Make every connection opened inside the block read-only, so the server refuses any write.

    For the audit, the backup and the week report. psycopg2 applies it at each
    BEGIN, so it holds through a transaction pooler too.

    Yields:
        None, for the length of the block.
    """
    token = _READ_ONLY.set(True)
    try:
        yield
    finally:
        _READ_ONLY.reset(token)


_SHADOW: contextvars.ContextVar[Any] = contextvars.ContextVar("shadow", default=None)


@contextmanager
def shadow(con: Any) -> Iterator[None]:
    """Route every connection opened inside the block to `con`, a DuckDB stand-in (`util.shadow`).

    The dry run's whole week runs inside it: reads and writes alike reach the stand-in, never production.

    Args:
        con: A DuckDB connection holding every table.

    Yields:
        None, for the length of the block.
    """
    token = _SHADOW.set(con)
    try:
        yield
    finally:
        _SHADOW.reset(token)


def in_shadow() -> bool:
    """Return whether connections go to the dry run's stand-in."""
    return _SHADOW.get() is not None


def execute_values(cur: Any, sql: str, argslist: Any, template: str | None = None, page_size: int = 100,
                   fetch: bool = False) -> Any:
    """psycopg2's `execute_values`, or the stand-in's for a stand-in cursor; the store's one bulk insert.

    Args:
        cur: The cursor.
        sql: The statement, holding one `VALUES %s`.
        argslist: The rows.
        template: One row's placeholder template, or None.
        page_size: Rows per statement.
        fetch: Whether to return what the statements return.

    Returns:
        The rows returned, when `fetch`.
    """
    from backend.util import shadow as shadow_mod

    if isinstance(cur, shadow_mod.ShadowCursor):
        return shadow_mod.execute_values(cur, sql, argslist, template=template, page_size=page_size, fetch=fetch)
    from psycopg2 import extras

    return extras.execute_values(cur, sql, argslist, template=template, page_size=page_size, fetch=fetch)


def connect() -> Any:
    """Open a connection to the database; the one place that decides which database it is.

    Returns:
        The stand-in inside `shadow()`; otherwise a psycopg2 connection, read-only inside `read_only()`.

    Raises:
        DatabaseNotConfigured: If `DATABASE_URL` is unset or empty.
    """
    stand_in = _SHADOW.get()
    if stand_in is not None:
        from backend.util import shadow as shadow_mod

        return shadow_mod.ShadowConn(stand_in)
    import psycopg2

    conn = psycopg2.connect(database_url())
    if _READ_ONLY.get():
        conn.set_session(readonly=True)
    return conn


@contextmanager
def transaction() -> Iterator[Any]:
    """Open a connection for one write: committed if the block finishes, rolled back if it raises.

    The error is re-raised after the rollback, and the connection is closed either way.

    Yields:
        The open psycopg2 connection, autocommit off.
    """
    conn = connect()
    try:
        conn.autocommit = False
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@contextmanager
def connection() -> Iterator[Any]:
    """Open a connection for reads: never committed, closed when the block ends.

    Yields:
        The open psycopg2 connection.
    """
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()

"""
The one database, named out loud, every time.

`DATABASE_URL` is the owner connection string of the one database. A command
that needs it and finds it unset or empty fails before it connects to
anything, naming the variable and where to set it.

Every connection in the backend comes through `connect()`, and every command
that touches the database prints the host and the database it reached before
doing any work (`announce`). "Which database did this row come from" should be
a question with an answer, and the answer is in the row: `run_ledger` carries
`where()` as `db_host` and `db_name`.
"""

from __future__ import annotations

import contextvars
import logging
import os
from contextlib import contextmanager
from functools import lru_cache
from typing import Any, FrozenSet, Iterable, Iterator, NamedTuple, Optional, Tuple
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
    "transaction",
    "connection",
]

#: The one variable that holds the connection string.
DATABASE_VAR = "DATABASE_URL"


class DatabaseNotConfigured(RuntimeError):
    """`DATABASE_URL` is unset or empty."""


def database_url() -> str:
    """Return the connection string, or raise.

    Raises:
        DatabaseNotConfigured: if `DATABASE_URL` is unset or empty.
    """
    url = (os.getenv(DATABASE_VAR) or "").strip()
    if not url:
        raise DatabaseNotConfigured(
            f"{DATABASE_VAR} is not set. Set it in backend/.env (see backend/.env.example) "
            f"to the owner connection string of the database, or export it."
        )
    return url


def where(url: Optional[str] = None) -> Tuple[str, str]:
    """Return ``(host, database)`` for a connection string.

    Credentials are never returned and never logged. This is what goes on every
    ledger row, because two Neon projects with confusable names cost a day once
    and the fix is to make the answer a column rather than a memory.
    """
    parsed = urlparse(url or database_url())
    return (parsed.hostname or "?", (parsed.path or "").lstrip("/") or "?")


def redact(url: Optional[str] = None) -> str:
    """A connection string safe to print: scheme, user, host, database."""
    parsed = urlparse(url or database_url())
    user = f"{parsed.username}@" if parsed.username else ""
    port = f":{parsed.port}" if parsed.port else ""
    return f"{parsed.scheme}://{user}{parsed.hostname or '?'}{port}/{(parsed.path or '').lstrip('/')}"


@lru_cache(maxsize=1)
def announce() -> Tuple[str, str]:
    """Print the host and database once, before anything connects, and return them."""
    host, database = where()
    logger.info("database %s / %s", host, database)
    print(f"[db] host={host}  database={database}")
    return host, database


# --- Only the weekly run writes what production reads -------------------------
#
# A tool that is not the weekly run (`replay`, the benchmark) runs under
# `restricted(name, diagnostics=...)`. Inside it, every writer of a table the
# dashboard, the outlook or the forecast ledger reads as production - a score,
# a forecast, a watch item, a ledger row, the calendar, prices or alerts -
# raises before it connects, and `snapshot_diagnostic` rows may be written only
# of the kinds the tool names. The weekly run is unrestricted.

#: Tables only the weekly run writes.
PRODUCTION_TABLES = ("risk_snapshot", "country_outlook", "watch_item", "run_ledger",
                     "economic_calendar_event", "market_price", "news_alert")


class _Restriction(NamedTuple):
    name: str
    diagnostics: FrozenSet[str]


_RESTRICTED: "contextvars.ContextVar[Optional[_Restriction]]" = contextvars.ContextVar("restricted", default=None)


class WriteRefused(RuntimeError):
    """A restricted tool tried to write what it may not."""


@contextmanager
def restricted(name: str, diagnostics: Iterable[str] = ()) -> Iterator[None]:
    """Run the enclosed code as the tool `name`: production writes raise, and
    `snapshot_diagnostic` rows may be written only of the kinds in `diagnostics`."""
    token = _RESTRICTED.set(_Restriction(name, frozenset(diagnostics)))
    try:
        yield
    finally:
        _RESTRICTED.reset(token)


def restriction() -> Optional[str]:
    """The restricted tool in force, or None in the weekly run."""
    r = _RESTRICTED.get()
    return r.name if r is not None else None


def refuse_production_write(table: str) -> None:
    """Called by every writer of a `PRODUCTION_TABLES` table, before it connects.

    Raises:
        WriteRefused: inside `restricted(...)`.
    """
    r = _RESTRICTED.get()
    if r is not None:
        raise WriteRefused(
            f"{r.name} may not write {table}: production tables "
            f"({', '.join(PRODUCTION_TABLES)}) are written by the weekly run only."
        )


def refuse_diagnostic(kind: str) -> None:
    """Called by `store.write_diagnostic`, before it connects.

    Raises:
        WriteRefused: inside `restricted(...)`, for a kind the tool did not name.
    """
    r = _RESTRICTED.get()
    if r is not None and kind not in r.diagnostics:
        raise WriteRefused(
            f"{r.name} may write snapshot_diagnostic rows of kind "
            f"{', '.join(sorted(r.diagnostics)) or '(none)'} only, not {kind!r}."
        )


_READ_ONLY: "contextvars.ContextVar[bool]" = contextvars.ContextVar("read_only", default=False)


@contextmanager
def read_only() -> Iterator[None]:
    """Every connection opened inside is read-only: the server refuses any write.

    For what reads the database and must never change it - the audit, the
    backup, the week report. psycopg2 applies it at each BEGIN, so it holds
    through a transaction pooler too.
    """
    token = _READ_ONLY.set(True)
    try:
        yield
    finally:
        _READ_ONLY.reset(token)


def connect():
    """Open a connection to the database.

    Every connection in the backend comes through here, so there is exactly one
    place that decides which database is being written to.
    """
    import psycopg2

    conn = psycopg2.connect(database_url())
    if _READ_ONLY.get():
        conn.set_session(readonly=True)
    return conn


@contextmanager
def transaction() -> Iterator[Any]:
    """A connection for one write: committed if the block finishes, rolled back
    (and the error re-raised) if it raises, closed either way."""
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
    """A connection for reads: never committed, closed when the block ends."""
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()

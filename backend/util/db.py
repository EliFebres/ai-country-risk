"""
Which database, named out loud, every time.

There is no default. `RISK_DB_TARGET` must say `prod` or `dev`, and a command
that does not set it fails before it connects to anything.

That is deliberate and it is the whole point of this module. A bare
`DATABASE_URL` is the variable every tool, notebook and stray script picks up
without being told to, and on this project that bare name pointed at the
database everything had been writing to for weeks. "Which database did this row
come from" should be a question with an answer, and the answer should be in the
row.

Production does not exist yet. `PROD_DATABASE_URL` is declared and blank, so
asking for `prod` fails loudly and names the missing variable rather than
falling back to something that happens to be configured.
"""

from __future__ import annotations

import contextvars
import functools
import logging
import os
from contextlib import contextmanager
from functools import lru_cache
from typing import Any, Callable, Dict, Iterator, Optional, Tuple
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

__all__ = [
    "TARGETS",
    "resolve",
    "url_for",
    "where",
    "redact",
    "connect",
    "announce",
    "DbTargetError",
    "PRODUCTION_TABLES",
    "ProductionWriteRefused",
    "measurement",
    "measuring",
    "refuse_in_measurement",
    "measurement_entry",
]


# target -> the environment variable that holds its connection string
TARGETS: Dict[str, str] = {
    "prod": "PROD_DATABASE_URL",
    "dev": "DEV_DATABASE_URL",
}

_TARGET_VAR = "RISK_DB_TARGET"


class DbTargetError(RuntimeError):
    """The target is missing, unknown, or has no connection string."""


def resolve() -> str:
    """Return the chosen target, or raise.

    Raises:
        DbTargetError: if `RISK_DB_TARGET` is unset or is not a known target.
    """
    raw = (os.getenv(_TARGET_VAR) or "").strip().lower()
    if not raw:
        raise DbTargetError(
            f"{_TARGET_VAR} is not set. It must be one of "
            f"{', '.join(sorted(TARGETS))} — there is deliberately no default, "
            f"because the default would be whichever database happened to be "
            f"configured."
        )
    if raw not in TARGETS:
        raise DbTargetError(
            f"{_TARGET_VAR}={raw!r} is not a known target. "
            f"Expected one of {', '.join(sorted(TARGETS))}."
        )
    return raw


def url_for(target: Optional[str] = None) -> str:
    """Return the connection string for `target`, or raise.

    Raises:
        DbTargetError: if the target's variable is unset or empty.
    """
    target = target or resolve()
    var = TARGETS[target]
    url = (os.getenv(var) or "").strip()
    if not url:
        raise DbTargetError(
            f"{_TARGET_VAR}={target} but {var} is empty. "
            + (
                "There is no production database yet; set PROD_DATABASE_URL "
                "when there is one."
                if target == "prod"
                else f"Set {var} in backend/.env."
            )
        )
    return url


def where(url: Optional[str] = None) -> Tuple[str, str]:
    """Return ``(host, database)`` for a connection string.

    Credentials are never returned and never logged. This is what goes on every
    ledger row, because two Neon projects with confusable names cost a day once
    and the fix is to make the answer a column rather than a memory.
    """
    parsed = urlparse(url or url_for())
    return (parsed.hostname or "?", (parsed.path or "").lstrip("/") or "?")


def redact(url: Optional[str] = None) -> str:
    """A connection string safe to print: scheme, user, host, database."""
    parsed = urlparse(url or url_for())
    user = f"{parsed.username}@" if parsed.username else ""
    port = f":{parsed.port}" if parsed.port else ""
    return f"{parsed.scheme}://{user}{parsed.hostname or '?'}{port}/{(parsed.path or '').lstrip('/')}"


@lru_cache(maxsize=1)
def announce() -> str:
    """Log the resolved target once, before anything connects, and return it."""
    target = resolve()
    host, database = where()
    logger.info("database target %s -> %s / %s", target, host, database)
    print(f"[db] target={target}  host={host}  database={database}")
    return target


# --- Measurement never writes what production reads --------------------------
#
# A measurement (step 5e, step 6, a gate bake-off) may write the evidence it
# reads and pays for — articles, indicator series, the model-output caches —
# and its own `snapshot_diagnostic` rows. It may not write a table the
# dashboard, the outlook or the forecast ledger reads as production: a score,
# a forecast, a watch item, a ledger row, the calendar, prices or alerts. That
# was a docstring convention until 2026-11-29 (step 7b); it is now refused.

#: Tables only production writes.
PRODUCTION_TABLES = ("risk_snapshot", "country_outlook", "watch_item", "run_ledger",
                     "economic_calendar_event", "market_price", "news_alert")

_MEASURING: "contextvars.ContextVar[Optional[str]]" = contextvars.ContextVar("measuring", default=None)


class ProductionWriteRefused(RuntimeError):
    """A measurement tried to write a production table."""


@contextmanager
def measurement(name: str) -> Iterator[None]:
    """Run the enclosed code as the measurement `name`: production writes raise."""
    token = _MEASURING.set(name)
    try:
        yield
    finally:
        _MEASURING.reset(token)


def measuring() -> Optional[str]:
    """The measurement in force, or None in production."""
    return _MEASURING.get()


def refuse_in_measurement(table: str) -> None:
    """Called by every writer of a `PRODUCTION_TABLES` table, before it connects.

    Raises:
        ProductionWriteRefused: inside `measurement(...)`.
    """
    name = _MEASURING.get()
    if name is not None:
        raise ProductionWriteRefused(
            f"{name} is a measurement and may not write {table}: production tables "
            f"({', '.join(PRODUCTION_TABLES)}) are written by the weekly run only."
        )


class MeasurementOnProdRefused(RuntimeError):
    """A measurement was started with `RISK_DB_TARGET=prod`."""


def measurement_entry(name: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Mark a module's `main` as a measurement: everything it runs is under
    `measurement(name)`, and it refuses to start against prod at all (step 7c):
    the production database holds one instrument's weekly record, and nothing a
    measurement writes - evidence, caches, diagnostics - belongs in it. The
    wrapped function is `__wrapped__`."""
    def mark(fn: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(fn)
        def entry(*args: Any, **kwargs: Any) -> Any:
            if (os.getenv(_TARGET_VAR) or "").strip().lower() == "prod":
                raise MeasurementOnProdRefused(
                    f"{name} is a measurement and does not run with {_TARGET_VAR}=prod. "
                    f"Run it against dev."
                )
            with measurement(name):
                return entry.__wrapped__(*args, **kwargs)
        entry.measurement = name  # type: ignore[attr-defined]
        return entry
    return mark


_READ_ONLY: "contextvars.ContextVar[bool]" = contextvars.ContextVar("read_only", default=False)


@contextmanager
def read_only() -> Iterator[None]:
    """Every connection opened inside is read-only: the server refuses any write.

    For what reads production and must never change it - the audit, the backup,
    the week report. psycopg2 applies it at each BEGIN, so it holds through a
    transaction pooler too.
    """
    token = _READ_ONLY.set(True)
    try:
        yield
    finally:
        _READ_ONLY.reset(token)


def connect(target: Optional[str] = None):
    """Open a connection to the resolved target.

    Every connection in the backend comes through here, so there is exactly one
    place that decides which database is being written to.
    """
    import psycopg2

    conn = psycopg2.connect(url_for(target))
    if _READ_ONLY.get():
        conn.set_session(readonly=True)
    return conn

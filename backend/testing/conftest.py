"""Suite-wide guards: no test reaches the network, a database or a model.

Every test runs with `.env` unloaded, service variables scrubbed and each service boundary raising.
"""

from __future__ import annotations

import os
import socket
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, NoReturn

import pytest

# The suite must not depend on having been launched from one directory.
REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

#: Every variable that names a service or carries a credential. Retired names
#: stay scrubbed, so a leftover line in someone's shell cannot reach a test.
SERVICE_VARS = (
    "RISK_DB_TARGET", "DEV_DATABASE_URL", "PROD_DATABASE_URL", "PROD_READONLY_DATABASE_URL", "READONLY_DATABASE_URL",
    "DATABASE_URL",
    "OPENAI_API_KEY", "FMP_API_KEY", "CRAWLBASE_TOKEN", "CRAWLBASE_JS_TOKEN",
    "SERPAPI_API_KEY", "LANGSMITH_API_KEY", "LANGCHAIN_API_KEY",
)

# Modules call `env.load()` at import time, so it is disarmed before any backend module is imported.
from backend.util import env as _env  # noqa: E402

_env.load = lambda: None
for _name in SERVICE_VARS:
    os.environ.pop(_name, None)

from backend.util import db as _db  # noqa: E402

#: The real functions, before the fixture below replaces them, for a test
#: that exercises a guard inside one (the empty-URL check in `db.connect`
#: raises before psycopg2 is reached, which the guard would also refuse).
ORIGINALS = {"db.connect": _db.connect}


class NetworkForbidden(RuntimeError):
    """A test tried to reach the network, a database or a model."""


def _forbid(what: str) -> Callable[..., NoReturn]:
    """Return a stand-in that raises `NetworkForbidden` naming what was refused."""
    def refuse(*args: Any, **kwargs: Any) -> NoReturn:
        raise NetworkForbidden(f"the suite may not {what}")
    return refuse


def pytest_configure(config: pytest.Config) -> None:
    """Register the `pg` marker."""
    config.addinivalue_line("markers", "pg: needs a real Postgres; skipped unless RISK_TEST_PG=1")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip tests marked `pg` unless `RISK_TEST_PG=1`."""
    if os.getenv("RISK_TEST_PG") == "1":
        return
    skip = pytest.mark.skip(reason="needs Postgres; set RISK_TEST_PG=1 to run")
    for item in items:
        if "pg" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def _no_network_no_database_no_model(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Block every service boundary for one test; a test's own monkeypatch runs later and wins."""
    for name in SERVICE_VARS:
        monkeypatch.delenv(name, raising=False)

    monkeypatch.setattr(socket.socket, "connect", _forbid("open a socket"))
    monkeypatch.setattr(socket.socket, "connect_ex", _forbid("open a socket"))
    monkeypatch.setattr(socket, "create_connection", _forbid("open a socket"))
    monkeypatch.setattr(socket, "getaddrinfo", _forbid("resolve a host"))

    # psycopg2 connects through libpq, in C, below Python's socket module: block it by name too.
    import psycopg2
    monkeypatch.setattr(psycopg2, "connect", _forbid("connect to Postgres"))
    try:
        import asyncpg
        monkeypatch.setattr(asyncpg, "connect", _forbid("connect to Postgres"))
    except ImportError:  # pragma: no cover - asyncpg is in requirements.txt
        pass

    from backend.util import db
    monkeypatch.setattr(db, "connect", _forbid("connect to a database"))

    from langchain_openai import ChatOpenAI
    monkeypatch.setattr(ChatOpenAI, "__init__", _forbid("construct a model client"))
    from support import logging_restored

    with logging_restored():
        yield

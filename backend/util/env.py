"""The environment: backend/.env read in one place, and each command's required keys checked at launch.

`main` loads and validates before it imports a handler, so a missing key is named at startup;
modules that read a key at import also call `load()` themselves, which never overrides.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Iterable
from pathlib import Path

from dotenv import load_dotenv

from backend.util import paths

#: The .env the project uses. Named, not searched for.
ENV_FILE = paths.BACKEND_DIR / ".env"

#: Without these a command cannot do its work at all. `DATABASE_URL` is the
#: owner connection string of the one database (`util.db`).
REQUIRED = {
    "etl": ("DATABASE_URL", "OPENAI_API_KEY", "FMP_API_KEY"),
    "prices": ("DATABASE_URL", "FMP_API_KEY"),
    "run": ("DATABASE_URL", "OPENAI_API_KEY", "FMP_API_KEY"),
    "bootstrap": ("DATABASE_URL",),
    "backup": ("DATABASE_URL",),
    "report": ("DATABASE_URL",),
    "forecast-report": ("DATABASE_URL",),
    "forecast-export": ("DATABASE_URL",),
    "replay": ("DATABASE_URL", "OPENAI_API_KEY"),
    "audit": ("DATABASE_URL",),
    "week-report": ("DATABASE_URL",),
    "readonly-role": ("DATABASE_URL",),
    "benchmark": ("OPENAI_API_KEY",),
}

#: Absent, these degrade a feature rather than stopping the run. Reported, not enforced.
OPTIONAL = ("CRAWLBASE_JS_TOKEN", "CRAWLBASE_TOKEN")


def load() -> None:
    """Load backend/.env without overriding anything already exported; safe to call repeatedly."""
    load_dotenv(ENV_FILE, override=False)


def missing(names: Iterable[str]) -> list[str]:
    """Return the names whose environment variable is unset or blank.

    Args:
        names: Environment variable names.

    Returns:
        The missing names, in the order given.
    """
    return [n for n in names if not (os.getenv(n) or "").strip()]


def require(command: str) -> None:
    """Exit at launch if a key `command` needs is missing, naming every missing key at once.

    Args:
        command: A command name; one absent from `REQUIRED` needs no key.

    Raises:
        SystemExit: If any key in ``REQUIRED[command]`` is unset or blank.
    """
    absent = missing(REQUIRED.get(command, ()))
    if absent:
        raise SystemExit(
            f"{command}: missing required environment variable(s): "
            f"{', '.join(absent)}\n"
            f"Set them in {ENV_FILE} (see backend/.env.example) or export them."
        )


def describe_optional() -> str:
    """Return the optional tokens present, for the startup line.

    Returns:
        Their names, comma-separated, or ``"none"``.
    """
    present = [n for n in OPTIONAL if (os.getenv(n) or "").strip()]
    return ", ".join(present) if present else "none"


def announce(command: str, project_root: Path) -> None:
    """Print what the command resolved, before it does any work, so the run output names the database.

    Args:
        command: The command chosen.
        project_root: The resolved repository root.

    Raises:
        SystemExit: If `DATABASE_URL` is unset or empty.
    """
    from backend.util import db

    print(f"[main] command      : {command}")
    print(f"[main] project root : {project_root}")
    try:
        print(f"[main] database     : {db.redact()}")
    except db.DatabaseNotConfigured as exc:
        raise SystemExit(f"[main] {exc}")
    print(f"[main] env file     : {ENV_FILE} ({'found' if ENV_FILE.exists() else 'MISSING'})")
    print(f"[main] optional keys: {describe_optional()}")


def utf8_console() -> None:
    """Make stdout and stderr UTF-8 regardless of the platform's codepage.

    A Windows console defaults to cp1252, where one non-ASCII character in a
    progress line would raise UnicodeEncodeError and end the run.
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

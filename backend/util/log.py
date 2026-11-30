"""The backend's one logging setup, and a check that a log holds no secret.

`configure()` is called once, by `backend/main.py`, before any handler runs. It
is the only place that configures logging: no module installs a handler or sets
a level when it is imported (a test imports every module and checks).

What it sets up, and why:

* One handler on the root logger, writing to **stdout** with the bare format
  ``%(message)s`` at INFO. A logger line then reads exactly like a `print`
  line: the console looks the same, `week-report` parses the run log as it
  always has, and a `print(x)` turned into `logger.info(x)` with the same text
  changes nothing an operator or a parser sees.
* The stream is the `sys.stdout` of the moment each record is written, not the
  one that existed when `configure()` ran, so `contextlib.redirect_stdout` and
  the test runner's capture see logger lines in their place among the prints.
  Each record is flushed, so a scheduled run's log is complete if it dies.
* Every formatted record, traceback included, passes through `redact()`, which
  blanks an ``apikey=``/``token=`` query value, a password inside a URL and an
  OpenAI-style key. The FMP endpoints take their key as a query parameter, and
  `requests` puts the full URL into its error messages.
* The third-party loggers that write request lines or URLs at INFO are held at
  WARNING (`QUIETED`): httpx alone would log every request (``HTTP Request: POST
  https://...``), hundreds of lines a run.

Uncaught exceptions are not logging's business: their tracebacks still go to
stderr, which `scheduled_run.cmd` sends into the same file (``2>&1``).

The secret check, for a real log file, from the repository root (prints counts
per variable, never a value; exit 1 if any is found)::

    python -m backend.util.log backend/data/logs/run-2026-11-29.log
"""

from __future__ import annotations

import logging
import os
import re
import sys
from pathlib import Path
from typing import Dict, Iterable, Mapping, Optional

from backend.util import db

#: Third-party loggers held at a level above INFO, and why. Children inherit
#: (``langchain_core.x`` follows ``langchain_core``).
QUIETED: Dict[str, int] = {
    "httpx": logging.WARNING,             # "HTTP Request: GET <url>" for every request (Google News, OpenAI)
    "httpcore": logging.WARNING,          # connection and request traces with hosts and URLs
    "openai": logging.WARNING,            # "Retrying request to <url>"; request options at DEBUG
    "urllib3": logging.WARNING,           # "Redirecting <url> -> <url>" under requests (FMP: apikey= in the URL)
    "requests": logging.WARNING,          # nothing at INFO today; held with the library under it
    "langchain": logging.WARNING,         # the model client's wrappers
    "langchain_core": logging.WARNING,
    "langchain_openai": logging.WARNING,  # request parameters it drops or rewrites
    "langsmith": logging.WARNING,         # tracing client: endpoints and run payloads
    "htmldate": logging.WARNING,          # trafilatura's date finder: page URLs
    "courlan": logging.WARNING,           # trafilatura's URL cleaner: link counts and URLs
    "trafilatura": logging.ERROR,         # noisy extraction warnings (fetch_links set this at import before)
    "trafilatura.core": logging.ERROR,
}

#: The variables that carry a credential. `find_secrets` counts each one's value.
SECRET_VARS = ("OPENAI_API_KEY", "FMP_API_KEY", "CRAWLBASE_TOKEN", "CRAWLBASE_JS_TOKEN", db.DATABASE_VAR)

_REDACTIONS = (
    # a key or token passed as a query parameter: FMP's apikey=, Crawlbase's token=
    (re.compile(r"(?i)\b(apikey|api_key|access_token|token|password)=[^&\s'\"<>]+"), r"\1=<redacted>"),
    # the password inside a connection string or URL: scheme://user:password@host
    (re.compile(r"(\b[a-z][a-z0-9+.\-]*://[^/\s:@]*):[^@\s/]+@"), r"\1:<redacted>@"),
    # an OpenAI key quoted whole
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"), "sk-<redacted>"),
)


def redact(text: str) -> str:
    """`text` with every query-string key, URL password and OpenAI key blanked."""
    for pattern, replacement in _REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


class _Formatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


class _StdoutHandler(logging.Handler):
    """Writes each record to the `sys.stdout` current at emit time, and flushes."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            stream = sys.stdout
            stream.write(self.format(record) + "\n")
            stream.flush()
        except RecursionError:
            raise
        except Exception:  # noqa: BLE001 - logging's own contract: never raise from emit
            self.handleError(record)


def configure() -> None:
    """Install the one handler and the third-party levels. Calling it again changes nothing."""
    root = logging.getLogger()
    if not any(isinstance(h, _StdoutHandler) for h in root.handlers):
        handler = _StdoutHandler(logging.INFO)
        handler.setFormatter(_Formatter("%(message)s"))
        root.addHandler(handler)
    root.setLevel(logging.INFO)
    for name, level in QUIETED.items():
        logging.getLogger(name).setLevel(level)


# =============================================================================
# Does a log hold a secret?
# =============================================================================

def _values(env: Mapping[str, Optional[str]]) -> Dict[str, list]:
    """Each secret variable's searchable values: the value, and a URL's password."""
    from urllib.parse import urlsplit

    out: Dict[str, list] = {}
    for name in SECRET_VARS:
        value = (env.get(name) or "").strip()
        if not value:
            continue
        found = [value]
        if "://" in value:
            try:
                password = urlsplit(value).password
            except ValueError:
                password = None
            if password:
                found.append(password)
        out[name] = [v for v in found if len(v) >= 6]   # too short to search for meaningfully
    return out


def find_secrets(text: str, env: Mapping[str, Optional[str]]) -> Dict[str, int]:
    """How many times each secret variable's value (or its URL password) occurs in `text`.

    Returns only counts, keyed by variable name, for every variable that has a
    value; never a value.
    """
    return {name: sum(text.count(v) for v in values) for name, values in _values(env).items()}


def _environment(env_file: Path) -> Dict[str, Optional[str]]:
    """The process environment over backend/.env, as `env.load()` resolves it."""
    merged: Dict[str, Optional[str]] = {}
    if env_file.exists():
        from dotenv import dotenv_values

        merged.update(dotenv_values(env_file))
    merged.update({k: v for k, v in os.environ.items() if k in SECRET_VARS})
    return merged


def main(argv: Iterable[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="Count occurrences of each secret's value in log files "
                                             "(never prints a value).")
    ap.add_argument("logs", nargs="+", help="log file(s), e.g. backend/data/logs/run-2026-11-29.log")
    ap.add_argument("--env-file", default=str(Path(__file__).resolve().parents[1] / ".env"))
    args = ap.parse_args(list(argv) if argv is not None else None)
    env = _environment(Path(args.env_file))
    print(f"secrets with a value: {', '.join(_values(env)) or 'none'}")
    dirty = 0
    for path in args.logs:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
        counts = find_secrets(text, env)
        dirty += sum(counts.values())
        print(f"{path}: " + (", ".join(f"{k}={n}" for k, n in counts.items()) or "nothing to search for"))
    return 1 if dirty else 0


if __name__ == "__main__":
    sys.exit(main())

"""The backend's one logging setup (`configure()`, called once by `main.py`), and a check that a log holds no secret.

Records go to stdout, bare ``%(message)s`` at INFO, keys redacted, so a logger line reads like a print.
The secret check prints counts per variable, never a value, and exits 1 if any is found::

    python -m backend.util.log backend/data/logs/run-2026-11-29.log
"""

from __future__ import annotations

import logging
import os
import re
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path

from backend.util import db

#: Third-party loggers held above INFO, since they log request lines and URLs (httpx: every request).
#: Children inherit (``langchain_core.x`` follows ``langchain_core``).
QUIETED: dict[str, int] = {
    "httpx": logging.WARNING,             # "HTTP Request: GET <url>" for every request (Google News, OpenAI)
    "httpcore": logging.WARNING,          # connection and request traces with hosts and URLs
    "openai": logging.WARNING,            # "Retrying request to <url>"; request options at DEBUG
    "urllib3": logging.WARNING,           # "Redirecting <url> -> <url>" under requests (FMP: apikey= in the URL)
    "requests": logging.WARNING,          # held with urllib3, the library under it
    "langchain": logging.WARNING,         # the model client's wrappers
    "langchain_core": logging.WARNING,
    "langchain_openai": logging.WARNING,  # request parameters it drops or rewrites
    "langsmith": logging.WARNING,         # tracing client: endpoints and run payloads
    "htmldate": logging.WARNING,          # trafilatura's date finder: page URLs
    "courlan": logging.WARNING,           # trafilatura's URL cleaner: link counts and URLs
    "trafilatura": logging.ERROR,         # noisy extraction warnings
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
    """Return `text` with every query-string key, URL password and OpenAI key blanked.

    FMP takes its key as a query parameter and `requests` puts full URLs in its errors.

    Args:
        text: A formatted log record, traceback included.

    Returns:
        The text with each secret replaced by ``<redacted>``.
    """
    for pattern, replacement in _REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


class _Formatter(logging.Formatter):
    """Formats a record as usual, then redacts it."""

    def format(self, record: logging.LogRecord) -> str:
        """Return the formatted record, traceback included, redacted.

        Args:
            record: The record to format.

        Returns:
            The line as `redact` leaves it.
        """
        return redact(super().format(record))


class _StdoutHandler(logging.Handler):
    """Writes each record to the `sys.stdout` current at emit time, and flushes.

    Resolving stdout per record lets `redirect_stdout` and test capture see logger lines
    among the prints; flushing keeps a scheduled run's log complete if it dies.
    """

    def emit(self, record: logging.LogRecord) -> None:
        """Write one formatted record and a newline to the current stdout; never raises.

        Args:
            record: The record to write.
        """
        try:
            stream = sys.stdout
            stream.write(self.format(record) + "\n")
            stream.flush()
        except RecursionError:
            raise
        except Exception:  # noqa: BLE001 - logging's own contract: never raise from emit
            self.handleError(record)


def configure() -> None:
    """Install the one stdout handler and the third-party levels; calling it again changes nothing.

    Uncaught tracebacks still go to stderr, which `scheduled_run.cmd` sends into the same log.
    """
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

def _values(env: Mapping[str, str | None]) -> dict[str, list[str]]:
    """Return each secret variable's searchable values: the value, and a URL's password."""
    from urllib.parse import urlsplit

    out: dict[str, list[str]] = {}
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


def find_secrets(text: str, env: Mapping[str, str | None]) -> dict[str, int]:
    """Count how many times each secret variable's value (or its URL password) occurs in `text`.

    Args:
        text: The log text to search.
        env: Variable name to value, as the environment resolves them.

    Returns:
        A count per `SECRET_VARS` name that has a value; never a value.
    """
    return {name: sum(text.count(v) for v in values) for name, values in _values(env).items()}


def _environment(env_file: Path) -> dict[str, str | None]:
    """Return the process environment over backend/.env, as `env.load()` resolves it."""
    merged: dict[str, str | None] = {}
    if env_file.exists():
        from dotenv import dotenv_values

        merged.update(dotenv_values(env_file))
    merged.update({k: v for k, v in os.environ.items() if k in SECRET_VARS})
    return merged


def main(argv: Iterable[str] | None = None) -> int:
    """Check log files for secrets and print the counts per variable.

    Args:
        argv: The command-line arguments; None reads `sys.argv`.

    Returns:
        1 if any secret's value occurs in any log, else 0.
    """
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

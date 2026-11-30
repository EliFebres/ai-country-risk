"""The one logging setup (`util/log.py`), from the side of whoever reads the log.

Logger lines read like prints among them; only `main.py` configures; no key reaches the log; a run stamps its ends.
"""

from __future__ import annotations

import contextlib
import io
import json
import logging
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import NoReturn

import pytest

import support

from backend.util import log

REPO = support.BACKEND.parent
SECRET = "LEAKsecret0123456789"


@pytest.fixture
def configured() -> Iterator[logging.Logger]:
    """The root logger after `log.configure()`; the suite restores logging afterwards."""
    log.configure()
    yield logging.getLogger()


def _ours(root: logging.Logger) -> list[logging.Handler]:
    """Return the root's handlers that `log.configure()` installs."""
    return [h for h in root.handlers if isinstance(h, log._StdoutHandler)]


# =============================================================================
# The handler
# =============================================================================

def test_configure_installs_one_handler_however_often_it_is_called(configured: logging.Logger) -> None:
    log.configure()
    log.configure()
    assert len(_ours(configured)) == 1
    assert configured.level == logging.INFO


def test_a_logger_line_reads_like_a_print_and_lands_among_them(configured: logging.Logger) -> None:
    """Bare text, in order with the prints, on the stdout swapped in after
    configure() ran (the wiring test's and the runner's capture both do this)."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        print("[gate] PT: 4 relevant in 3 stories")
        logging.getLogger("backend.llm.gate").info("[gate] PT: %d relevant in %d stories", 5, 4)
        print("[run] done")
        logging.getLogger("backend.whatever").warning("ALERT: a warning, bare")
        logging.getLogger("backend.whatever").debug("not at INFO")
    assert buf.getvalue() == ("[gate] PT: 4 relevant in 3 stories\n[gate] PT: 5 relevant in 4 stories\n"
                              "[run] done\nALERT: a warning, bare\n")


def test_each_record_is_flushed_so_a_dying_run_leaves_a_complete_log(configured: logging.Logger) -> None:
    class Counting(io.StringIO):
        flushes = 0

        def flush(self) -> None:
            Counting.flushes += 1
            super().flush()

    with contextlib.redirect_stdout(Counting()):
        logging.getLogger("backend.x").info("one")
        logging.getLogger("backend.x").info("two")
    assert Counting.flushes >= 2


def test_a_logged_traceback_goes_to_stdout_with_its_key_blanked(configured: logging.Logger) -> None:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()) as err:
        try:
            raise RuntimeError(f"401 for url: https://financialmodelingprep.com/stable/quote?apikey={SECRET}")
        except RuntimeError:
            logging.getLogger("backend.x").exception("Tick failed")
    assert "Traceback" in buf.getvalue() and "apikey=<redacted>" in buf.getvalue()
    assert SECRET not in buf.getvalue() and err.getvalue() == ""


# =============================================================================
# The third-party loggers
# =============================================================================

#: The ones the decision names; `QUIETED` may hold more, never fewer.
NAMED = ("httpx", "httpcore", "openai", "urllib3", "langchain", "langchain_core", "langchain_openai", "langsmith")


def test_every_named_library_logger_is_quieted() -> None:
    assert set(NAMED) <= set(log.QUIETED)
    assert all(level >= logging.WARNING for level in log.QUIETED.values())
    assert log.QUIETED["trafilatura"] == log.QUIETED["trafilatura.core"] == logging.ERROR


@pytest.mark.parametrize("name", sorted(log.QUIETED))
def test_a_quieted_logger_writes_no_request_line(configured: logging.Logger, name: str) -> None:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()) as err:
        logging.getLogger(name).info('HTTP Request: GET https://api.example/x?apikey=%s "HTTP/1.1 200 OK"', SECRET)
        logging.getLogger(f"{name}._child").info("child of %s: https://api.example/?apikey=%s", name, SECRET)
    assert buf.getvalue() == "" and err.getvalue() == ""


@pytest.mark.parametrize("name", sorted(log.QUIETED))
def test_a_library_warning_that_does_get_through_has_its_key_blanked(configured: logging.Logger, name: str) -> None:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        logging.getLogger(name).error("Retrying after connection broken: /stable/quote?symbols=X&apikey=%s", SECRET)
    assert SECRET not in buf.getvalue()
    assert "apikey=<redacted>" in buf.getvalue()


def _httpx_get() -> None:
    """Make one real httpx request, keyed, through a mock transport."""
    import httpx

    client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, json={})))
    client.get(f"https://financialmodelingprep.com/stable/quote?apikey={SECRET}")
    client.close()


def test_httpx_really_requesting_writes_nothing(configured: logging.Logger) -> None:
    """httpx's own INFO request line, from a real request through a mock
    transport: written once the level is lifted, so the silence is the setup's."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        _httpx_get()
    assert buf.getvalue() == ""
    logging.getLogger("httpx").setLevel(logging.NOTSET)
    with contextlib.redirect_stdout(buf):
        _httpx_get()
    assert "HTTP Request: GET https://financialmodelingprep.com" in buf.getvalue()
    assert SECRET not in buf.getvalue()           # and even then, the key is blanked


def test_the_openai_client_really_calling_writes_nothing(configured: logging.Logger) -> None:
    """The OpenAI SDK over httpx, offline: a completion, then a refused key."""
    import httpx
    import openai

    answer = {"id": "x", "object": "chat.completion", "created": 0, "model": "m",
              "choices": [{"index": 0, "finish_reason": "stop",
                           "message": {"role": "assistant", "content": "ok"}}]}
    status = {"code": 200}

    def handler(request: httpx.Request) -> httpx.Response:
        if status["code"] != 200:
            return httpx.Response(401, json={"error": {"message": f"Incorrect API key provided: {SECRET}"}})
        return httpx.Response(200, json=answer)

    key = f"sk-{SECRET}abcdef"
    client = openai.OpenAI(api_key=key, max_retries=1, http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()) as err:
        client.chat.completions.create(model="m", messages=[{"role": "user", "content": "hi"}])
        status["code"] = 401
        with pytest.raises(openai.AuthenticationError):
            client.chat.completions.create(model="m", messages=[{"role": "user", "content": "hi"}])
    assert buf.getvalue() == "" and err.getvalue() == ""


# =============================================================================
# Redaction and the check for a real log
# =============================================================================

@pytest.mark.parametrize("raw, clean", [
    ("for url: https://x/stable/quote?symbols=A,B&apikey=abc123&x=1",
     "for url: https://x/stable/quote?symbols=A,B&apikey=<redacted>&x=1"),
    ("https://api.crawlbase.com/?token=tok123&url=https%3A%2F%2Fa", "https://api.crawlbase.com/?token=<redacted>&url=https%3A%2F%2Fa"),
    ("postgresql://owner:p4ss@ep-x.neon.tech/neondb", "postgresql://owner:<redacted>@ep-x.neon.tech/neondb"),
    ("key sk-proj-ABCDEFGHIJKLMNOPQRST used", "key sk-<redacted> used"),
    ("[select] PT: max_tokens=900, 12 tokens=fine", "[select] PT: max_tokens=900, 12 tokens=fine"),
    ("[gate] PT: 4 relevant in 3 stories", "[gate] PT: 4 relevant in 3 stories"),
])
def test_redact_blanks_credentials_and_nothing_else(raw: str, clean: str) -> None:
    assert log.redact(raw) == clean


def test_find_secrets_counts_each_value_and_a_url_password() -> None:
    env = {"FMP_API_KEY": "fmpkey123456", "DATABASE_URL": "postgresql://o:dbpass9876@h/db",
           "OPENAI_API_KEY": "", "CRAWLBASE_TOKEN": None}
    text = "x fmpkey123456 y fmpkey123456 password dbpass9876"
    assert log.find_secrets(text, env) == {"FMP_API_KEY": 2, "DATABASE_URL": 1}


def test_the_log_check_prints_counts_never_a_value(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("FMP_API_KEY=fmpkey123456\nDATABASE_URL=postgresql://o:dbpass9876@h/db\n", encoding="utf-8")
    clean, dirty = tmp_path / "clean.log", tmp_path / "dirty.log"
    clean.write_text("[run] done\n", encoding="utf-8")
    dirty.write_text("for url: ...apikey=fmpkey123456\n", encoding="utf-8")
    assert log.main([str(clean), "--env-file", str(env_file)]) == 0
    assert log.main([str(dirty), "--env-file", str(env_file)]) == 1
    out = capsys.readouterr().out
    assert "FMP_API_KEY=1" in out and "DATABASE_URL=0" in out
    assert "fmpkey123456" not in out and "dbpass9876" not in out


# =============================================================================
# Who configures logging
# =============================================================================

_IMPORT_EVERYTHING = r'''
import ast, json, logging, os, socket, sys
from importlib import import_module
from pathlib import Path

repo = Path(sys.argv[1])
sys.path.insert(0, str(repo))
for name in list(os.environ):
    if name.endswith(("_URL", "_KEY", "_TOKEN")) or name == "RISK_DB_TARGET":
        os.environ.pop(name)
def refuse(*a, **kw):
    raise RuntimeError("no network while importing")
socket.socket.connect = refuse
socket.create_connection = refuse
socket.getaddrinfo = refuse

files = sorted(p for p in (repo / "backend").rglob("*.py")
               if "testing" not in p.parts and "__pycache__" not in p.parts)
modules = [".".join(p.relative_to(repo).with_suffix("").parts) for p in files]

# Third-party modules first, so what a library does to its own loggers when
# imported is in the baseline, not charged to the backend.
outside = set()
for p in files:
    for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            outside |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            outside.add(node.module)
            outside |= {f"{node.module}.{a.name}" for a in node.names}
for name in sorted(n for n in outside if not n.startswith("backend")):
    try:
        import_module(name)
    except Exception:
        pass

from backend.util import env
env.load = lambda: None      # never read backend/.env here

def state():
    root = logging.getLogger()
    out = {"<root>": [root.level, [type(h).__name__ for h in root.handlers]]}
    for name, lg in sorted(logging.Logger.manager.loggerDict.items()):
        if isinstance(lg, logging.Logger) and (lg.level or lg.handlers):
            out[name] = [lg.level, [type(h).__name__ for h in lg.handlers]]
    return out

before = state()
failed = {}
for m in modules:
    try:
        import_module(m)
    except Exception as e:
        failed[m] = f"{type(e).__name__}: {e}"
after = state()
changed = {k: [before.get(k), after.get(k)] for k in set(before) | set(after) if before.get(k) != after.get(k)}
print(json.dumps({"modules": len(modules), "failed": failed, "changed": changed, "root": after["<root>"]}))
'''


def test_importing_any_module_configures_no_logging() -> None:
    """Every module under backend/ but the suite, imported in a clean interpreter, leaves no
    root handler and no level set, so the one setup in main.py is the only one."""
    got = subprocess.run([sys.executable, "-c", _IMPORT_EVERYTHING, str(REPO)], capture_output=True,
                         text=True, timeout=300, cwd=str(REPO))
    assert got.returncode == 0, got.stderr[-3000:]
    report = json.loads(got.stdout.strip().splitlines()[-1])
    assert report["modules"] > 50 and report["failed"] == {}
    assert report["changed"] == {}
    assert report["root"] == [logging.WARNING, []]


def test_main_configures_logging_once_before_the_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    from backend import main

    monkeypatch.setenv("OPENAI_API_KEY", "fake")
    calls = []
    monkeypatch.setattr(log, "configure", lambda: calls.append("configure"))
    monkeypatch.setattr(main, "_resolve", lambda c: lambda **kw: calls.append("handler"))
    main.main(["benchmark", "--model", "gpt-6-luna"])
    assert calls == ["configure", "handler"]


def test_the_scheduled_task_sends_both_streams_to_the_log() -> None:
    """Without 2>&1 a crash's traceback never reaches the file."""
    text = (support.BACKEND / "scheduled_run.cmd").read_text(encoding="utf-8")
    line = next(l for l in text.splitlines() if "-m backend.main run --once" in l)
    assert re.search(r'>>\s*"[^"]+\.log"\s+2>&1\s*$', line), line


# =============================================================================
# The run's start and end, in UTC
# =============================================================================

_STAMP = re.compile(r"^=== \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ (run|run --once): (.+) ===$")


@pytest.mark.parametrize("once", [True, False])
def test_run_stamps_its_start_and_end_in_utc(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], once: bool) -> None:
    from backend.data_upsert import week_report
    from backend.util import supervisor

    class Quiet:
        def run_once(self) -> int:
            print("[tick]")
            return 1

        def run(self) -> None:
            print("[tick]")

    monkeypatch.setattr(supervisor, "Supervisor", Quiet)
    assert supervisor.run_supervisor(once=once) == (1 if once else 0)
    lines = capsys.readouterr().out.splitlines()
    assert [_STAMP.match(lines[0]).groups(), lines[1], _STAMP.match(lines[2]).groups()] == [
        ("run --once" if once else "run", "started"), "[tick]",
        ("run --once" if once else "run", f"finished, exit {1 if once else 0}")]
    assert not any(week_report.STORY_LINE.match(l) for l in lines)


def test_a_run_that_crashes_still_stamps_its_end(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from backend.util import supervisor

    class Broken:
        def run_once(self) -> NoReturn:
            raise ValueError("boom")

    monkeypatch.setattr(supervisor, "Supervisor", Broken)
    with pytest.raises(ValueError):
        supervisor.run_supervisor(once=True)
    last = capsys.readouterr().out.splitlines()[-1]
    assert _STAMP.match(last).group(2) == "aborted by ValueError, traceback on stderr"

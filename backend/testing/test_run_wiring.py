"""The weekly run, wired: everything that crosses its boundaries, in order.

Drives the real `pipeline.run_etl` offline and holds its writes, model calls, fetches and log against `fixtures/run_wiring.json`.
Re-recording is deliberate and logged::

    python backend/testing/test_run_wiring.py --record --reason "one line"
"""

# `test_behaviour_freeze.py` pins the parts of the run; this file pins how they are put together.
# Recorded per scenario: every database write (the `store`/`feeds` function and its arguments, then the
# SQL that reached the table), every model call (role, model, schema, a sha256 of the messages), every
# fetch, and the run's stdout line by line (an operator reads it, `week-report` parses it) and stderr.
# A difference is a failure that names the first differing record.

from __future__ import annotations

import argparse
import contextlib
import copy
import datetime as dt
import decimal
import hashlib
import io
import json
import re
import sys
import tempfile
import types
from collections.abc import Callable
from pathlib import Path
from typing import Any, NoReturn

HERE = Path(__file__).resolve().parent
if __name__ == "__main__":
    # The recorder runs outside pytest: conftest's import-time hardening (no
    # .env, no service variables) must happen before any backend import.
    sys.path.insert(0, str(HERE))
    import conftest  # noqa: F401,E402

import pytest  # noqa: E402

import support  # noqa: E402

FIXTURE = HERE / "fixtures" / "run_wiring.json"
FIX = support.FIXTURES

NOW = dt.datetime(2026, 11, 30, 9, 0, tzinfo=dt.timezone.utc)
NEXT_DAY = NOW + dt.timedelta(days=1)

#: (name, clock, countries, the scorer reports a huge bill). The first run: PT the ordinary path, with a
#: headline-only drop and refill and a post-selection story round; US whose assembly raises on a database
#: read; KW a thin pool with a second page, a split vote and an outlook that raises. The same day again:
#: the same-day guard, nothing fetched, paid or written. The next day: the first country spends past the cap.
SCENARIOS = (
    ("first run", NOW, ["PT", "US", "KW"], False),
    ("the same day again", NOW, ["PT", "KW"], False),
    ("the next day, over the weekly cap", NEXT_DAY, ["PT", "KW"], True),
)

#: Faults at the database boundary: (store function, country) -> what it raises.
DB_FAULTS = {
    ("read_first_seen", "US"): "the connection to the database was reset",
    ("read_snapshot_series", "KW"): "the outlook's series read timed out",
}

_REAL_DATETIME, _REAL_DATE = dt.datetime, dt.date


# =============================================================================
# The clock
# =============================================================================

class _Clock:
    """The instant every frozen clock reads; each scenario sets it."""

    now = NOW


class _DatetimeMeta(type):
    """Makes `isinstance(x, FrozenDatetime)` true of every real datetime."""

    def __instancecheck__(cls, obj: object) -> bool:
        return isinstance(obj, _REAL_DATETIME)

    def __subclasscheck__(cls, sub: type) -> bool:
        return issubclass(sub, _REAL_DATETIME)


class _DateMeta(type):
    """Makes `isinstance(x, FrozenDate)` true of every real date."""

    def __instancecheck__(cls, obj: object) -> bool:
        return isinstance(obj, _REAL_DATE)

    def __subclasscheck__(cls, sub: type) -> bool:
        return issubclass(sub, _REAL_DATE)


class FrozenDatetime(_REAL_DATETIME, metaclass=_DatetimeMeta):
    """`datetime` whose clock reads `_Clock.now`; everything it makes is a real datetime."""

    def __new__(cls, *a: Any, **kw: Any) -> dt.datetime:
        return _REAL_DATETIME(*a, **kw)

    @classmethod
    def now(cls, tz: dt.tzinfo | None = None) -> dt.datetime:
        """Return the frozen instant, naive unless `tz` is given."""
        return _Clock.now.replace(tzinfo=None) if tz is None else _Clock.now.astimezone(tz)

    @classmethod
    def utcnow(cls) -> dt.datetime:
        """Return the frozen instant, naive."""
        return _Clock.now.replace(tzinfo=None)

    @classmethod
    def today(cls) -> dt.datetime:
        """Return the frozen instant, naive."""
        return _Clock.now.replace(tzinfo=None)


class FrozenDate(_REAL_DATE, metaclass=_DateMeta):
    """`date` whose `today()` reads `_Clock.now`; everything it makes is a real date."""

    def __new__(cls, *a: Any, **kw: Any) -> dt.date:
        return _REAL_DATE(*a, **kw)

    @classmethod
    def today(cls) -> dt.date:
        """Return the frozen instant's date."""
        return _Clock.now.date()


def _datetime_module() -> types.ModuleType:
    """Return a copy of the `datetime` module whose `datetime` and `date` are frozen."""
    fake = types.ModuleType("datetime")
    fake.__dict__.update({k: v for k, v in vars(dt).items() if not k.startswith("__")})
    fake.datetime, fake.date = FrozenDatetime, FrozenDate
    return fake


def _backend_modules() -> list[types.ModuleType]:
    """Return every imported `backend.` module, by name."""
    return [m for name, m in sorted(sys.modules.items())
            if name.startswith("backend.") and isinstance(m, types.ModuleType)]


def _patch_everywhere(mp: pytest.MonkeyPatch, original: Any, fake: Any) -> int:
    """Replace every module-level binding of `original` under `backend.`, so the
    fake holds wherever a caller looks the name up, whichever module that is."""
    n = 0
    for mod in _backend_modules():
        for attr, value in list(vars(mod).items()):
            if value is original:
                mp.setattr(mod, attr, fake)
                n += 1
    return n


def _freeze_clock(mp: pytest.MonkeyPatch) -> None:
    """Freeze `datetime`, `date` and `time.monotonic` wherever the backend binds them."""
    import time

    fake_module = _datetime_module()
    _patch_everywhere(mp, _REAL_DATETIME, FrozenDatetime)
    _patch_everywhere(mp, _REAL_DATE, FrozenDate)
    _patch_everywhere(mp, dt, fake_module)
    # Durations: every country takes no time, so the run's table is stable.
    mp.setattr(time, "monotonic", lambda: 0.0)


# =============================================================================
# The recording
# =============================================================================

class Recorder:
    """The events one scenario produced, in order, each field normalised by `_view`."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []
        self.panel_dir: str | None = None

    def add(self, kind: str, **fields: Any) -> None:
        """Record one event of `kind`."""
        self.events.append({"kind": kind, **{k: _view(v, self) for k, v in fields.items()}})


#: Placeholders for the volatile values, and nothing else: the frozen clock's timestamps, durations,
#: the temporary panel directory, and a repository path's separator (the suite also runs on Linux).
CLOCK, SECONDS = "<clock>", "<seconds>"
_DURATION = re.compile(r"(?<![\w.])\d+(?:\.\d+)?(?=s\b)")
_MINUTES = re.compile(r"(?<![\w.])\d+(?:\.\d+)?(?= min\b)")
_LONG = 160          # a string longer than this is kept as its hash
_BIG = 2400          # a list or dict whose JSON is longer than this, below the top, likewise


def _clock_strings() -> list[str]:
    """Return every way the run writes the frozen instants, longest first."""
    out = []
    for t in (NOW, NEXT_DAY):
        out += [t.isoformat(), t.isoformat(timespec="seconds"), t.strftime("%Y-%m-%dT%H:%MZ"),
                t.replace(tzinfo=None).isoformat(), t.isoformat().replace("+00:00", "Z")]
    return sorted(set(out), key=len, reverse=True)


#: A repository path as Windows prints it (the canary names its reference file).
_WIN_PATH = re.compile(r"backend(?:\\[\w.\-]+)+")


def _norm_text(s: str, rec: Recorder | None) -> str:
    """Return `s` with the panel directory, Windows separators and clock instants replaced."""
    if rec is not None and rec.panel_dir:
        s = s.replace(rec.panel_dir, "<PANEL_DIR>")
    s = _WIN_PATH.sub(lambda m: m.group(0).replace("\\", "/"), s)
    for c in _clock_strings():
        s = s.replace(c, CLOCK)
    return s


def _sha(text: str) -> str:
    """Return the sha256 hex digest of `text`."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _canon(obj: Any) -> str:
    """Return `obj` as canonical JSON (sorted keys, no spaces)."""
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def _view(o: Any, rec: Recorder | None = None, depth: int = 0) -> Any:
    """A JSON-able, order-stable view of an argument: the clock's instants and
    durations replaced, long strings and large nested blocks kept as hashes."""
    if hasattr(o, "adapted"):                                  # psycopg2 Json
        o = o.adapted
    if isinstance(o, _REAL_DATETIME):
        return CLOCK if o in (NOW, NEXT_DAY, NOW.replace(tzinfo=None), NEXT_DAY.replace(tzinfo=None)) \
            else o.isoformat()
    if isinstance(o, _REAL_DATE):
        return o.isoformat()
    if isinstance(o, decimal.Decimal):
        return str(o)
    if isinstance(o, (set, frozenset)):
        o = sorted(o, key=str)
    if isinstance(o, str):
        s = _norm_text(o, rec)
        return s if len(s) <= _LONG else {"sha256": _sha(s), "chars": len(s)}
    if isinstance(o, dict):
        out = {str(k): (SECONDS if k == "seconds" else _view(v, rec, depth + 1)) for k, v in o.items()}
        out = dict(sorted(out.items()))
    elif isinstance(o, (list, tuple)):
        out = [_view(v, rec, depth + 1) for v in o]
    else:
        return o
    if depth >= 2:
        text = _canon(out)
        if len(text) > _BIG:
            return {"sha256": _sha(text), "chars": len(text),
                    **({"keys": list(out)} if isinstance(out, dict) else {"n": len(out)})}
    return out


def _norm_line(line: str, rec: Recorder) -> str:
    """Return one log line normalised, durations replaced on the timing lines."""
    line =_norm_text(line, rec)
    if line.startswith("[time]") or line.startswith("[run] wall-clock") or line.startswith("[run] slowest"):
        line = _MINUTES.sub("<n>", _DURATION.sub("<n>", line))
    return line


# =============================================================================
# The database: the store's own SQL in DuckDB
# =============================================================================

#: Postgres-only SQL, rewritten for DuckDB. Each is the smallest change that
#: lets the statement run; the statement as the store sent it is what is recorded.
_SQL_SHIMS = (
    ("RETURNING (xmax = 0) AS inserted", "RETURNING true AS inserted"),
)

#: `indicator_series.created_at` is read back as the day a value was first held, so DuckDB's own clock
#: must not reach it: the column defaults to this sentinel, which each insert replaces with the frozen clock.
_UNSTAMPED = "TIMESTAMPTZ '1900-01-01 00:00:00+00'"


class _WiringCursor(support.DuckCursor):
    """A DuckDB cursor that records every write statement as the store sent it."""

    def __init__(self, con: Any, rec: Recorder) -> None:
        super().__init__(con)
        self.rec = rec

    def execute(self, sql: str, params: Any = None) -> None:
        """Record a write's operation, table and parameter count, then run it (shimmed) in DuckDB."""
        flat = support.squash(sql)
        head = flat.split(" ", 1)[0].upper()
        if head in ("INSERT", "UPDATE", "DELETE"):
            m = re.match(r"(?:INSERT INTO|UPDATE|DELETE FROM)\s+(\w+)", flat, re.I)
            self.rec.add("sql", op=head, table=m.group(1) if m else "?", params=len(params or ()))
        for old, new in _SQL_SHIMS:
            sql = sql.replace(old, new)
        out = super().execute(sql, params)
        if head == "INSERT" and "indicator_series" in flat.split("(", 1)[0]:
            self.con.execute(f"UPDATE indicator_series SET created_at = ? WHERE created_at = {_UNSTAMPED}",
                             [_Clock.now])
        return out


class _WiringConn(support.DuckConn):
    """A DuckDB connection whose cursors record."""

    def __init__(self, con: Any, rec: Recorder) -> None:
        super().__init__(con)
        self.rec = rec

    def cursor(self, *a: Any, **kw: Any) -> _WiringCursor:
        """Return a recording cursor."""
        return _WiringCursor(self.con, self.rec)


def _execute_values(cur: Any, sql: str, argslist: Any, template: str | None = None, page_size: int = 100,
                    fetch: bool = False) -> list[tuple]:
    """psycopg2's `execute_values`, for a cursor that is not psycopg2's."""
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


#: The writers recorded at the function: every `store` and `feeds` function
#: whose name says it writes.
_WRITER = re.compile(r"^(write_|upsert_|ensure_|resolve_|update_|mark_)")


def _database(mp: pytest.MonkeyPatch, rec: Recorder) -> Any:
    """Route the database to an in-process DuckDB holding every table, and record each writer.

    `ensure_schema`'s Postgres DDL is recorded but not run, and the `DB_FAULTS` readers raise for their country.

    Returns:
        The DuckDB connection.
    """
    import duckdb
    from psycopg2 import extras

    from backend.data_upsert import feeds, schema, store
    from backend.util import db

    con = duckdb.connect()
    con.execute("CREATE MACRO to_regclass(name) AS name")
    for name in schema.TABLES:
        ddl = "\n".join(line.split("--", 1)[0] for line in schema.TABLES[name].splitlines())
        ddl = re.sub(r"REFERENCES\s+\w+\s*\([^)]*\)(\s+ON DELETE \w+)?", "", ddl.replace("JSONB", "JSON"))
        if name == "indicator_series":
            ddl = ddl.replace("DEFAULT now()", f"DEFAULT {_UNSTAMPED}")
        con.execute(ddl)
    mp.setattr(db, "connect", lambda *a, **kw: _WiringConn(con, rec))
    mp.setattr(db, "where", lambda *a, **kw: ("test-host", "test-db"))
    mp.setattr(extras, "execute_values", _execute_values)

    for module, prefix in ((store, "store"), (feeds, "feeds")):
        for name, fn in list(vars(module).items()):
            if not callable(fn) or name.startswith("_") or getattr(fn, "__module__", None) != module.__name__:
                continue
            if name == "ensure_schema":
                # Postgres DDL (`DO $$`): the tables were created above from the
                # same schema. The call is recorded; it provisions nothing here.
                _patch_everywhere(mp, fn, _recording(rec, f"{prefix}.{name}",
                                                     lambda: {t: True for t in schema.TABLES}))
            elif _WRITER.match(name):
                _patch_everywhere(mp, fn, _recording(rec, f"{prefix}.{name}", fn))
            elif any(name == f for f, _ in DB_FAULTS):
                _patch_everywhere(mp, fn, _faulty(name, fn))
    return con


def _recording(rec: Recorder, label: str, fn: Callable) -> Callable:
    """Return `fn` wrapped to record each call, and any exception it raises, under `label`."""
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        rec.add("write", fn=label, args=list(args), kwargs=kwargs)
        try:
            return fn(*args, **kwargs)
        except Exception as e:
            rec.add("write-raised", fn=label, error=f"{type(e).__name__}: {e}")
            raise
    wrapper.__wrapped__ = fn
    return wrapper


def _faulty(name: str, fn: Callable) -> Callable:
    """Return `fn` wrapped to raise the `DB_FAULTS` error for its country, if there is one."""
    def wrapper(country_iso2: str, *args: Any, **kwargs: Any) -> Any:
        fault = DB_FAULTS.get((name, country_iso2))
        if fault:
            raise RuntimeError(fault)
        return fn(country_iso2, *args, **kwargs)
    return wrapper


# =============================================================================
# HTTP and the news: the stored fetcher samples
# =============================================================================

def _wb_fixture(iso2: str, code: str) -> bytes | None:
    """The stored World Bank answers. A country with no sample stored for an
    indicator reads Portugal's answer to it under its own codes."""
    from backend.util import roster

    iso3 = roster.ISO3_BY_ISO2.get(iso2, iso2)
    p = FIX / f"wb_{iso3}_{code}.json"
    if p.exists():
        return p.read_bytes()
    pt = FIX / f"wb_PRT_{code}.json"
    if not pt.exists():
        return None
    body = json.loads(pt.read_text(encoding="utf-8"))
    for row in body[1]:
        row["country"] = {"id": iso2, "value": iso2}
        row["countryiso3code"] = iso3
    return json.dumps(body).encode("utf-8")


def _article_html(url: str) -> bytes:
    """Return a fixed article page for `url`; every third has no lead image."""
    n =int(re.sub(r"\D", "", url.rsplit("/", 1)[-1]) or 0)
    image = "" if n % 3 == 0 else f'<meta property="og:image" content="{url}/lead.jpg">'
    paras = "".join(f"<p>Paragraph {i} of the page at {url}: officials described the decision and its "
                    f"expected effect on the budget, the courts and the regulators.</p>" for i in range(4))
    return f"<html><head><title>Page</title>{image}</head><body><article>{paras}</article></body></html>".encode()


def _http(rec: Recorder, refuse_keyed: bool = False) -> Callable:
    """Return a `requests.Session.request` that records each call and answers from the stored samples.

    With `refuse_keyed`, FMP and Crawlbase answer 401 as a revoked key does.
    """
    import requests

    def request(self: Any, method: str, url: str, params: dict[str, Any] | None = None,
                **kw: Any) -> requests.Response:
        query = "&".join(f"{k}={v}" for k, v in sorted((params or {}).items()) if k not in ("apikey", "token"))
        rec.add("http", method=method.upper(), url=url, params=query)
        status, body, ctype = 404, b"", "text/plain"
        if refuse_keyed and ("financialmodelingprep.com" in url or "api.crawlbase.com" in url):
            # The answer a revoked key gets: its error names the URL, key included.
            resp = requests.Response()
            resp.status_code, resp._content, resp.reason = 401, b"", "Unauthorized"
            resp.request = requests.Request(method, url, params=params).prepare()
            resp.url = resp.request.url
            return resp
        if "api.worldbank.org" in url:
            m = re.search(r"/country/(\w+)/indicator/([^/?]+)", url)
            got = _wb_fixture(m.group(1), m.group(2)) if m else None
            if got is not None:
                status, body, ctype = 200, got, "application/json"
        elif "financialmodelingprep.com" in url:
            status, body, ctype = 200, (FIX / "fmp_calendar.json").read_bytes(), "application/json"
        elif "imf.org" in url:
            m = re.search(r"/([A-Z]{3})\.CPI", url)
            p = FIX / f"imf_cpi_{m.group(1)}.xml" if m else None
            if p is not None and p.exists() and m.group(1) == "PRT":
                status, body, ctype = 200, p.read_bytes(), "application/xml"
            else:
                status = 500
        elif "api.crawlbase.com" in url:
            page = (params or {}).get("url", "")
            html = _article_html(page).decode().replace("<title>Page</title>", (
                f'<title>Page</title><meta property="og:image" content="{page}/crawled.jpg">'))
            status, body = 200, json.dumps({"original_status": 200, "body": html}).encode()
            ctype = "application/json"
        elif url.endswith("/robots.txt"):
            status, body = 200, b"User-agent: *\nAllow: /\n"
        elif ".example/" in url:
            status, body, ctype = 200, _article_html(url), "text/html"
        resp = requests.Response()
        resp.status_code, resp._content, resp.url = status, body, url
        resp.headers["Content-Type"] = ctype
        resp.encoding = "utf-8"
        resp.request = requests.Request(method, url).prepare()
        return resp
    return request


THEMES = ("friction", "order", "security", "information", "edge", "broad")
_WORDS = ("the ministry said the measure would take effect after weeks of talks between the coalition "
          "partners while the regulator reviewed the rules and the courts heard the appeal on the "
          "budget and prices").split()


def _body(seed: str, n: int) -> str:
    """Return `n` characters of fixed prose, marked with `seed` every eleventh word."""
    out, i = [], 0
    while len(" ".join(out)) < n:
        out.append(_WORDS[i % len(_WORDS)] if i % 11 else f"{seed}x{i}")
        i += 1
    return " ".join(out)[:n]


def _item(iso2: str, n: int, *, title: str, theme: str, source: str = "", days_ago: int = 2,
          body: str = "full", gate: dict[str, Any] | None = None, story: str = "",
          stale: bool = False) -> dict[str, Any]:
    """Return a fetched news item; the `_theme`, `_gate` and `_story` keys steer the fakes and are never served."""
    url =f"https://{(source or f'outlet{n % 7}').lower().replace(' ', '')}.example/{iso2.lower()}/{n}"
    published = (NOW - dt.timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
    text = {"full": _body(f"{iso2}{n}", 2600), "short": _body(f"{iso2}{n}", 300), "none": "",
            "partial": "PARTIALBODY " + _body(f"{iso2}{n}", 1800)}[body]
    return {"title": title, "link": url, "publisher_link": url, "published": published,
            "source": source or f"Outlet {n % 7}", "snippet": f"{title} {source}".strip(),
            "snippet_html": f"<a>{title}</a>", "text": text, "word_count": len(text.split()),
            "page_published_at": published[:10], "summary": " ".join(text.split()[:40]),
            "summary_word_count": min(len(text.split()), 40), "stale_republication": stale,
            "_theme": theme, "_gate": gate or {}, "_story": story or f"{iso2.lower()}{n}"}


def _portugal_feed() -> list[dict[str, Any]]:
    """The stored Google News sample for Portugal: titles, outlets and dates."""
    import feedparser

    parsed = feedparser.parse((FIX / "gnews_portugal.xml").read_bytes())
    out = []
    for i, e in enumerate(parsed.entries):
        if not e.get("published_parsed"):
            continue                  # the sample's undated item: the feed drops it
        title = e.title.rsplit(" - ", 1)[0]
        days = max(1, (NOW.date() - _REAL_DATE(*e.published_parsed[:3])).days)
        out.append(_item("PT", 100 + i, title=title, theme="broad", source=e.source.title, days_ago=days,
                         gate={"exclusion": "E1", "test": "none", "ledger": "none"} if "Golf" in title else None))
    return out


def _news() -> dict[str, list[dict[str, Any]]]:
    """Return every country's news pool: PT's stored feed plus fixed items, KW's thin pool, US's few."""
    pt =_portugal_feed()
    ledgers = ("friction", "order_security", "information")
    for n in range(1, 25):
        theme = THEMES[n % 5]
        pt.append(_item("PT", n, title=f"Lisbon officials weigh measure {n} on the {theme} file",
                        theme=theme, days_ago=1 + n % 20,
                        gate={"ledger": ledgers[n % 3], "high_impact_event": n == 3,
                              "test": "T5" if n == 7 else "T1"},
                        body="short" if n == 5 else ("partial" if n == 11 else "full"),
                        story="pt-budget" if n in (8, 9) else ""))
    # one story twice in the selection, only visible with its title (round 1)
    pt.append(_item("PT", 30, title="Parliament twin-vote passes the budget", theme="order", days_ago=2,
                    gate={"ledger": "order_security"}))
    pt.append(_item("PT", 31, title="Budget twin-vote approved by parliament", theme="order", days_ago=3,
                    gate={"ledger": "order_security"}))
    pt.append(_item("PT", 32, title="Benfica win the derby", theme="broad", gate={"exclusion": "E1", "test": "none",
                                                                                  "ledger": "none"}))
    pt.append(_item("PT", 33, title="A years-old feature republished", theme="edge", stale=True))
    pt.append(dict(pt[6], _theme="friction"))                       # one article under two themes

    kw = [_item("KW", n, title=f"Kuwait cabinet discusses item {n}", theme="broad", days_ago=1 + n,
                gate={"ledger": ledgers[n % 3]} if n % 4 else {"exclusion": "E3", "test": "none", "ledger": "none"})
          for n in range(1, 15)]
    kw += [_item("KW", 40 + n, title=f"Kuwait oil revenue note {n}", theme="friction", days_ago=n,
                 gate={"ledger": "friction"}) for n in range(1, 4)]
    us = [_item("US", n, title=f"Washington agency item {n}", theme=THEMES[n % 6]) for n in range(1, 8)]
    return {"PT": pt, "KW": kw, "US": us}


def _gnews(rec: Recorder, news: dict[str, list[dict[str, Any]]]) -> Callable:
    """Return a `gnews_rss` that records each query and serves its page of the country's pool for that theme."""
    from backend.news_fetching import retrieval
    from backend.util import roster

    by_query = {}
    for c in roster.COUNTRY_ROSTER:
        if c["iso2"] in news:
            name = retrieval.query_name(c["iso2"], c["name"])
            for theme, q in retrieval.build_queries(name).items():
                by_query[q] = (c["iso2"], theme)

    def gnews_rss(query: str, *, max_results: int = 10, expand: bool = True, extract_chars: int = 3000,
                  max_age_days: int = 30, skip: int = 0, **kw: Any) -> list[dict[str, Any]]:
        rec.add("gnews", query=query, max_results=max_results, skip=skip, expand=expand,
                extract_chars=extract_chars, max_age_days=max_age_days)
        iso2, theme = by_query[query]
        pool = [a for a in news[iso2] if a["_theme"] == theme]
        page = pool[skip:skip + max_results]
        return [{k: v for k, v in copy.deepcopy(a).items() if not k.startswith("_")} for a in page]

    return gnews_rss


def _gate_verdicts(news: dict[str, list[dict[str, Any]]]) -> dict[str, dict[str, Any]]:
    """Return the gate's fixed verdict for every item, by title."""
    out = {}
    for items in news.values():
        for a in items:
            v = {"exclusion": "none", "test": "T1", "high_impact_event": False, "ledger": "friction",
                 **a["_gate"]}
            out[a["title"]] = {"what_happened": f"Event story-{a['_story']} took place.",
                               "exclusion": v["exclusion"], "test": v["test"],
                               "high_impact_event": v["high_impact_event"], "ledger": v["ledger"],
                               "reason": f"fixed verdict for {a['title'][:40]}"}
    return out


# =============================================================================
# The models: stored answers, chosen by role from what was sent
# =============================================================================

class Models:
    """The model client: records each call and answers by role from what was sent.

    The `_<role>` methods take the messages and how many times these exact messages were sent.
    """

    def __init__(self, rec: Recorder, verdicts: dict[str, dict[str, Any]]) -> None:
        self.rec, self.verdicts = rec, verdicts
        self.expensive = False
        self.seen: dict[str, int] = {}

    def make_client(self, spec: Any, *, api_key: str | None = None, max_tokens: int | None = None) -> Any:
        """Stand in for `client.make_client`: a client whose structured calls reach `invoke`."""
        models = self

        class Client:
            def with_structured_output(self, schema: Any = None, strict: Any = None, include_raw: Any = None,
                                       **kw: Any) -> Any:
                class Structured:
                    def invoke(self, messages: list[Any]) -> dict[str, Any]:
                        return models.invoke(spec, max_tokens, schema, messages)
                return Structured()
        return Client()

    @staticmethod
    def _role(schema: dict[str, Any]) -> str:
        """Return the role a schema answers for: its name, or what its properties say."""
        name =schema.get("name")
        if name:
            return name
        props = (schema.get("schema") or schema).get("properties") or {}
        return "rankings" if "rankings" in props else "alerts" if "alerts" in props else "unknown"

    def invoke(self, spec: Any, max_tokens: int | None, schema: dict[str, Any], messages: list[Any]) -> dict[str, Any]:
        """Record the call and return the role's answer as LangChain's `include_raw` shapes it."""
        role =self._role(schema)
        text = "\n\n".join(f"{type(m).__name__}:{m.content}" for m in messages)
        sha = _sha(text)
        self.seen[sha] = self.seen.get(sha, 0) + 1
        self.rec.add("model", role=role, model=spec.tag(), max_tokens=max_tokens,
                     schema=_sha(_canon(schema))[:16], messages=sha, nth=self.seen[sha])
        answer = getattr(self, "_" + role.replace("-", "_"), self._unknown)(messages, self.seen[sha])
        if isinstance(answer, BaseException):
            raise answer
        big = self.expensive and role == "country_risk_checklist_v1"
        raw = support.Raw(input_tokens=2_000_000_000 if big else 1200, output_tokens=300)
        return {"parsed": copy.deepcopy(answer), "raw": raw, "parsing_error": None}

    def _unknown(self, messages: list[Any], nth: int) -> Exception:
        return RuntimeError("the wiring test has no answer for this role")

    def _article_relevance(self, messages: list[Any], nth: int) -> dict[str, Any]:
        body = messages[0].content.split("NOW THE ARTICLE TO JUDGE", 1)[1]
        title = body.split("Article:\n", 1)[1].split("\n", 1)[0].strip()
        return self.verdicts[title]

    def _story_clusters(self, messages: list[Any], nth: int) -> dict[str, Any]:
        lines = re.findall(r"^(s\d+): (.*)$", messages[0].content, re.M)
        first: dict[str, str] = {}
        out = {}
        for sid, line in lines:
            key = (re.findall(r"twin-\w+", line) or re.findall(r"story-[\w-]+", line) or [sid])[0]
            out[sid] = first.setdefault(key, sid)
        return {"same_story_as": out}

    def _article_digest(self, messages: list[Any], nth: int) -> dict[str, Any]:
        text = messages[0].content
        quality = "partial" if "PARTIALBODY" in text else "full"
        tail = text[-200:].split()
        return {"what_happened": f"The ministry acted on file {tail[-1] if tail else 'x'}.",
                "institutions": ["the ministry"], "direction": "mixed", "numbers": ["3 billion"],
                "body_quality": quality}

    def _article_digest_masked(self, messages: list[Any], nth: int) -> dict[str, Any]:
        tag = _sha(messages[0].content)[:6]
        return {"what_happened": f"Officials in the country approved measure {tag} after a long debate "
                                 f"and set a vote for 14 December 2026.",
                "institutions": ["the ministry"], "direction": "mixed", "numbers": ["3 billion"],
                "body_quality": "full", "masked_title": f"Officials approve measure {tag}"}

    def _article_rewrite_masked(self, messages: list[Any], nth: int) -> dict[str, Any]:
        tag = _sha(messages[0].content)[:6]
        return {"text": " ".join([f"Officials in the country approved measure {tag} after a long debate."] * 30)}

    def _country_risk_checklist_v1(self, messages: list[Any], nth: int) -> dict[str, Any]:
        from backend.llm import instrument

        payload = json.loads(messages[1].content)
        arts = payload.get("articles") or []
        ids = [a["id"] for a in arts]
        out = support.raw_answer(NOW.date())
        for i, qid in enumerate(instrument.QUESTION_IDS):
            if not ids or i % 3 == 2:
                continue
            a = arts[i % len(arts)]
            words = str((a.get("digest") or {}).get("what_happened") or a.get("title") or "").split()
            level = 1 + i % 3
            # the vote: a thin payload's second answer moves one question, so the vote extends
            if nth == 2 and i == 0 and len(arts) < 15:
                level += 2
            out[qid] = {"evidence": [a["id"]], "quote": " ".join(words[:6]), "note": f"read {a['id']}",
                        "level": level}
        if ids:
            out["scheduled_events"] = [{"article_id": ids[0], "date": "2026-12-14", "event": "A vote is held",
                                        "question": instrument.QUESTION_IDS[0], "direction": "up"}]
        out["bullet_summary"] = f"Fixed answer over {len(ids)} articles."
        return out

    def _country_outlook_v1(self, messages: list[Any], nth: int) -> dict[str, Any]:
        payload = json.loads(messages[1].content)
        text = json.dumps(payload)
        ids = sorted(set(re.findall(r'"(a\d+)"', text)))
        items = sorted(set(re.findall(r'"(w-[0-9a-f]+)"', text)))
        first = ids[:1]
        return {
            "drivers": [{"question": "O2", "ledger": "order", "direction": "up", "why": "A stand-off.",
                         "evidence": first}],
            "ledger_direction": {"friction": "flat", "order": "up", "information": "flat", "edge": "flat"},
            "horizon_4w": {"direction": "up", "score_low": 30, "score_high": 40,
                           "p_band": {"low": 0.1, "elevated": 0.8, "high": 0.1}},
            "horizon_12w": {"direction": "flat", "score_low": 28, "score_high": 44,
                            "p_band": {"low": 0.2, "elevated": 0.6, "high": 0.2}},
            "key_uncertainties": ["Whether the coalition holds."], "confidence": 0.5,
            "base_case": "The score holds.", "upside_risk": "A deal.", "downside_risk": "A collapse.",
            "changes_since_last": "first outlook", "headed_text": "4w: 30-40, up",
            "watch_resolutions": [{"item_id": i, "outcome": "still_open", "evidence": first, "note": ""}
                                  for i in items[:2]],
            "new_watch": [{"kind": "deadline", "title": "Budget vote in [the country] parliament",
                           "due_date": "2026-12-21", "question": "F1", "direction": "up", "evidence": first}],
        }

    def _rankings(self, messages: list[Any], nth: int) -> dict[str, Any]:
        ids = re.findall(r'"id": "(e\d+)"', messages[0].content)
        return {"rankings": [{"id": i, "importance": round(0.9 - 0.1 * k, 2), "rationale": f"event {i}"}
                             for k, i in enumerate(ids)]}

    def _alerts(self, messages: list[Any], nth: int) -> dict[str, Any]:
        ids = re.findall(r'"id": "(g\d+)"', messages[0].content)
        return {"alerts": [{"id": i, "importance": round(0.95 - 0.05 * k, 2), "topic": "Politics",
                            "severity": "Watch", "rationale": f"article {i}"} for k, i in enumerate(ids)]}


# =============================================================================
# The run
# =============================================================================

def _world(mp: pytest.MonkeyPatch, rec: Recorder, tmp: Path, secrets: dict[str, str] | None = None) -> Models:
    """Install every fake, at its boundary; everything between them runs for real.

    Faked: the clock, the git sha, the client library versions, the hostname, the token counter
    (tiktoken's cache differs per machine), HTTP, Google News, the model client and the database.

    Args:
        mp: The monkeypatch the fakes are installed with.
        rec: The recorder every boundary writes to.
        tmp: A temporary directory for the panel.
        secrets: For the key-leak test, the value of every credential variable; the key-bearing
            services then answer with an error whose message carries the full request URL.

    Returns:
        The model fake (its bill is set per scenario).
    """
    import socket

    import requests

    from backend.data_fetching import political_corruption_fetch
    from backend.llm import client, scorer_payload
    from backend.news_fetching import fetch_links
    from backend.util import pipeline, provenance

    # The suite's rule, for a module-scoped run (before conftest's per-test
    # fixture) and for the recorder: nothing below may reach a service.
    import psycopg2
    from langchain_openai import ChatOpenAI

    def refuse(what: str) -> Callable[..., NoReturn]:
        def _r(*a: Any, **kw: Any) -> NoReturn:
            raise RuntimeError(f"wiring: may not {what}")
        return _r
    mp.setattr(socket.socket, "connect", refuse("open a socket"))
    mp.setattr(socket.socket, "connect_ex", refuse("open a socket"))
    mp.setattr(socket, "create_connection", refuse("open a socket"))
    mp.setattr(socket, "getaddrinfo", refuse("resolve a host"))
    mp.setattr(psycopg2, "connect", refuse("connect to Postgres"))
    mp.setattr(ChatOpenAI, "__init__", refuse("construct a model client"))
    if secrets is None:
        for name in ("CRAWLBASE_JS_TOKEN", "DATABASE_URL"):
            mp.delenv(name, raising=False)
        for name in ("OPENAI_API_KEY", "FMP_API_KEY", "CRAWLBASE_TOKEN"):
            mp.setenv(name, "wiring-fake-key")
    else:
        for name, value in secrets.items():
            mp.setenv(name, value)
    _freeze_clock(mp)
    _patch_everywhere(mp, provenance.git_sha, lambda: "wiring-sha")
    _patch_everywhere(mp, client.library_versions, lambda: {"langchain-openai": "x", "openai": "x"})
    mp.setattr(socket, "gethostname", lambda: "wiring-host")
    _patch_everywhere(mp, scorer_payload.count_tokens,
                      lambda text, model="gpt-4o-2024-08-06": {"tokens": round(len(text) / 4),
                                                               "method": "estimate (chars/4)"})
    _database(mp, rec)
    mp.setattr(requests.Session, "request", _http(rec, refuse_keyed=secrets is not None))
    political_corruption_fetch._download_owid_df.cache_clear()
    # Once-per-process loads that print or log when they run: cleared, so the
    # run reads as a fresh process does whatever the suite ran before it.
    political_corruption_fetch.load_corruption_by_iso3.cache_clear()
    from backend.news_fetching import source_filter
    from backend.util import db
    source_filter.load_blocked_domains.cache_clear()
    db.announce.cache_clear()
    from backend.news_fetching import crawlbase
    mp.setattr(crawlbase, "_robots_cache", {})
    # tldextract downloads the public suffix list on a machine with no cache of it; the
    # list bundled with the library makes the run the same on every machine.
    import tldextract
    mp.setattr(tldextract, "extract", tldextract.TLDExtract(suffix_list_urls=(), cache_dir=None))
    news = _news()
    _patch_everywhere(mp, fetch_links.gnews_rss, _gnews(rec, news))
    models = Models(rec, _gate_verdicts(news))
    _patch_everywhere(mp, client.make_client, models.make_client)

    panel = tmp / "panel"
    rec.panel_dir = str(panel)
    mp.setattr(pipeline, "PROCESSED_DATA", panel)
    from backend.data_fetching import panel_reader
    mp.setattr(panel_reader, "DATA_DIR", panel)
    return models


def run_all(secrets: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """Every scenario, in order, against one database. Returns what each recorded.

    Logging is set up exactly as `main.py` sets it up (`log.configure()`), so
    the stdout recorded is what an operator reads, logger lines included, and
    undone afterwards. `secrets`: see `_world`.
    """
    from backend.llm import client
    from backend.util import log, pipeline

    out = []
    with tempfile.TemporaryDirectory() as tmp, pytest.MonkeyPatch.context() as mp, \
            support.logging_restored():
        log.configure()
        rec = Recorder()
        models = _world(mp, rec, Path(tmp), secrets)
        mp.setattr(client, "_ANNOUNCED", False)
        for name, clock, only, expensive in SCENARIOS:
            _Clock.now = clock
            models.expensive = expensive
            rec.events = []
            buf, err = io.StringIO(), io.StringIO()
            returned, escaped = None, None
            try:
                with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
                    returned = pipeline.run_etl(only=list(only))
            except Exception as e:      # the run lets nothing out: recorded, so it fails as a difference
                escaped = f"{type(e).__name__}: {e}"
            finally:
                _Clock.now = NOW
            out.append({"name": name, "returned": _view(returned),
                        "events": rec.events,
                        "stdout": [_norm_line(l, rec) for l in buf.getvalue().splitlines()],
                        "stderr": [_norm_line(l, rec) for l in err.getvalue().splitlines()]})
            if escaped is not None:
                out[-1]["escaped"] = _view(escaped, rec)
        from backend.data_fetching import political_corruption_fetch
        political_corruption_fetch._download_owid_df.cache_clear()
    return out


# =============================================================================
# The test
# =============================================================================

def _fixture() -> dict[str, Any]:
    """Return the recorded wiring, or fail naming how to record it."""
    if not FIXTURE.exists():
        pytest.fail(f"{FIXTURE.name} is missing: record it with "
                    f"`python backend/testing/test_run_wiring.py --record --reason \"...\"`")
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _first_difference(want: list[Any], got: list[Any]) -> str | None:
    """Return a message naming the first record that differs, or None if none does."""
    for i, (w, g) in enumerate(zip(want, got)):
        if w != g:
            return (f"record {i} differs\n  frozen:   {json.dumps(w, ensure_ascii=False)[:1500]}\n"
                    f"  produced: {json.dumps(g, ensure_ascii=False)[:1500]}")
    if len(want) != len(got):
        i = min(len(want), len(got))
        extra = want[i:i + 1] if len(want) > len(got) else got[i:i + 1]
        side = "frozen only" if len(want) > len(got) else "produced only"
        return f"{len(want)} frozen records, {len(got)} produced; the first {side}, at {i}: " \
               f"{json.dumps(extra, ensure_ascii=False)[:1500]}"
    return None


@pytest.fixture(scope="module")
def produced() -> list[dict[str, Any]]:
    """The whole offline run, once per module."""
    return run_all()


def test_every_scenario_ran(produced: list[dict[str, Any]]) -> None:
    assert [s["name"] for s in produced] == [s["name"] for s in _fixture()["scenarios"]]


@pytest.mark.parametrize("index", range(len(SCENARIOS)))
@pytest.mark.parametrize("part", ["events", "stdout", "stderr", "returned"])
def test_the_run_is_wired_as_recorded(produced: list[dict[str, Any]], index: int, part: str) -> None:
    want = _fixture()["scenarios"][index]
    got = produced[index]
    if part == "returned":
        assert got.get("escaped") == want.get("escaped"), f"{want['name']}: an exception escaped the run"
        assert got["returned"] == want["returned"]
        return
    problem = _first_difference(want[part], got[part])
    assert problem is None, f"{want['name']}: the run's {part} moved. {problem}"


def test_the_scenarios_reach_what_they_are_for(produced: list[dict[str, Any]]) -> None:
    """The net is only as good as the paths it walks: each scenario still
    reaches the branch it exists for."""
    first, again, capped = produced
    out = "\n".join(first["stdout"])
    assert "[gate] KW: thin pool" in out
    assert re.search(r"\[select\] PT: pass 1 dropped \d+ \(\d*[1-9] headline-only", out)
    assert "[select] PT: post-selection story check 1 set aside" in out
    assert "[US] ERROR: the connection to the database was reset" in out
    assert "[outlook] KW ERROR: the outlook's series read timed out" in out
    assert re.search(r"\[score\] KW: [5-7] call\(s\), split vote, extended", out)
    assert "[run] FAILED US" in out
    assert [e for e in again["events"] if e["kind"] in ("write", "model", "gnews", "http")] == []
    assert "[run] nothing left to run today" in again["stdout"]
    assert any("STOPPED at the weekly cap" in l for l in capped["stdout"])


def test_nothing_reaches_stderr(produced: list[dict[str, Any]]) -> None:
    """Logger lines go to stdout with the prints; stderr is for a crash's
    traceback, and a run that finishes writes nothing there."""
    assert [s["stderr"] for s in produced] == [[] for _ in produced]


#: A distinctive value for every credential the backend reads.
FAKE_SECRETS = {
    "OPENAI_API_KEY": "sk-wiringLEAKopenai0123456789abcdef",
    "FMP_API_KEY": "fmpLEAKkey0123456789",
    "CRAWLBASE_TOKEN": "cbLEAKtoken0123456789",
    "CRAWLBASE_JS_TOKEN": "cbjsLEAKtoken0123456789",
    "DATABASE_URL": "postgresql://owner:pgLEAKpassword0123@ep-wiring.example.neon.tech/neondb?sslmode=require",
}


def test_no_key_reaches_the_run_log() -> None:
    """Every credential set, FMP and Crawlbase refusing the key with an error naming the full URL:
    no value appears on stdout, on stderr or in what the run wrote."""
    from backend.util import log

    scenarios = run_all(secrets=FAKE_SECRETS)
    out = "\n".join(l for s in scenarios for l in s["stdout"])
    err = "\n".join(l for s in scenarios for l in s["stderr"])
    written = json.dumps([s["events"] for s in scenarios], ensure_ascii=False)
    assert "Could not fetch FMP economic calendar: 401 Client Error" in out    # the path was walked
    assert "apikey=<redacted>" in out
    for where, text in (("stdout", out), ("stderr", err), ("the run's writes", written)):
        assert log.find_secrets(text, FAKE_SECRETS) == {name: 0 for name in FAKE_SECRETS}, where


# =============================================================================
# Recording
# =============================================================================

def _record(reason: str) -> None:
    """Re-record the fixture, appending `reason` to its update log."""
    if not reason.strip():
        raise SystemExit("--reason is required: say why the wiring moved")
    old = json.loads(FIXTURE.read_text(encoding="utf-8")) if FIXTURE.exists() else {"updates": []}
    data = {
        "comment": "Recorded by backend/testing/test_run_wiring.py --record. What crosses the weekly "
                   "run's boundaries, per scenario, in order. Never edit by hand.",
        "updates": old.get("updates", []) + [{"date": _REAL_DATE.today().isoformat(), "reason": reason}],
        "scenarios": run_all(),
    }
    FIXTURE.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"recorded {FIXTURE} ({sum(len(s['events']) for s in data['scenarios'])} events, "
          f"{sum(len(s['stdout']) for s in data['scenarios'])} lines)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--record", action="store_true", required=True)
    ap.add_argument("--reason", required=True)
    _record(ap.parse_args().reason)

"""The database audit: does the stored record say what the code means? Read-only, run by hand.

Each check reads the twelve tables and returns its findings; all of them go into one JSON report,
`backend/data/reports/audit_<label>.json`, and nothing is written to the database.

    python -m backend.main audit --label before
    python -m backend.main audit --label after --only stamps,caches
"""
from __future__ import annotations

import datetime as dt
import json
import re
import subprocess
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

from backend.util import env

env.load()

from backend.data_upsert import schema, store  # noqa: E402
from backend.llm import instrument  # noqa: E402
from backend.llm.outlook import instrument as outlook_instrument  # noqa: E402
from backend.util import indicators, roster, db, paths, vintage  # noqa: E402

if TYPE_CHECKING:
    from psycopg2.extensions import cursor as PgCursor

OUT_DIR = paths.DATA_DIR / "reports"
# The first run date whose snapshots carry every stamp `check_stamps` reads.
SINCE_STAMPS = dt.date(2026, 11, 9)
# The first run date `check_run_ledger` reads.
SINCE_LEDGER = dt.date(2026, 9, 25)
CARRY_DAYS = instrument.SCORING["carry_forward_max_days"]


def _q(cur: PgCursor, sql: str, args: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    """Run one query and return all its rows."""
    cur.execute(sql, args)
    return cur.fetchall()


def _cols(cur: PgCursor, table: str) -> list[str]:
    """Return a table's column names in table order."""
    return [r[0] for r in _q(cur, "SELECT column_name FROM information_schema.columns WHERE table_name = %s "
                                  "ORDER BY ordinal_position", (table,))]


# --------------------------------------------------------------------------- schema

def _backend_source() -> str:
    """Return the text of every backend module except schema.py and the tests, for the column grep."""
    return "\n".join(p.read_text(encoding="utf-8", errors="ignore")
                     for p in paths.BACKEND_DIR.rglob("*.py")
                     if p.name != "schema.py" and "testing" not in p.parts)


def check_schema(cur: PgCursor) -> dict[str, Any]:
    """Check the tables against schema.py, and find columns always null or named nowhere in the code.

    "Never written by code" is a grep: a column whose name appears in no backend source file
    outside schema.py and the tests.

    Args:
        cur: A cursor on a read-only connection.

    Returns:
        verify, keys and drift from `schema`, always_null and never_written_by_code per table, and ok.
    """
    out: dict[str, Any] = {"verify": schema.verify(cur), "keys": schema.verify_keys(cur),
                           "drift": schema.drift(cur), "always_null": {}, "never_written_by_code": {}}
    code = _backend_source()
    for table in out["verify"]:
        cols = _cols(cur, table)
        n = _q(cur, f"SELECT count(*) FROM {table}")[0][0]
        if not n:
            continue
        nulls = []
        for c in cols:
            nn = _q(cur, f"SELECT count(*) FROM {table} WHERE {c} IS NOT NULL")[0][0]
            if nn == 0:
                nulls.append(c)
        if nulls:
            out["always_null"][table] = {"rows": n, "columns": nulls}
        unwritten = [c for c in cols if c not in ("created_at",) and not re.search(rf"\b{re.escape(c)}\b", code)]
        if unwritten:
            out["never_written_by_code"][table] = unwritten
    out["ok"] = all(out["verify"].values()) and all(out["keys"].values()) and not out["drift"]
    return out


# --------------------------------------------------------------------------- cadence

def _gaps(dates: list[dt.date]) -> list[dict[str, Any]]:
    """Return the gaps of more than 8 days between consecutive dates."""
    ds = sorted(set(dates))
    return [{"from": a.isoformat(), "to": b.isoformat(), "days": (b - a).days}
            for a, b in zip(ds, ds[1:]) if (b - a).days > 8]


def check_cadence(cur: PgCursor) -> dict[str, Any]:
    """List each country's snapshot and outlook dates with the gaps over 8 days.

    Args:
        cur: A cursor on a read-only connection.

    Returns:
        Per table and country the dates and gaps, the days since the last snapshot, and a note on the windows.
    """
    out: dict[str, Any] = {}
    for table in ("risk_snapshot", "country_outlook"):
        per: dict[str, list[dt.date]] = defaultdict(list)
        for iso2, d in _q(cur, f"SELECT country_iso2, run_date FROM {table} ORDER BY 1, 2"):
            per[iso2].append(d)
        out[table] = {iso2: {"dates": [d.isoformat() for d in ds], "gaps_over_8_days": _gaps(ds)}
                      for iso2, ds in per.items()}
    today = dt.date.today()
    last = max((d for ds in out["risk_snapshot"].values() for d in ds["dates"]), default=None)
    out["days_since_last_snapshot"] = (today - dt.date.fromisoformat(last)).days if last else None
    out["note"] = (f"carry-forward reaches back {CARRY_DAYS} days and {instrument.SCORING['carry_forward_runs']} "
                   f"runs; a forecast realizes on the first snapshot within "
                   f"{outlook_instrument.OUTLOOK_SCORING['maturity_tolerance_days']} days of its target, -late up to "
                   f"{outlook_instrument.OUTLOOK_SCORING['late_tolerance_days']}")
    return out


# --------------------------------------------------------------------------- stamps

# The stamped versions are checked against the code at each row's git_sha, read with `git show`
# from that commit: the files that define them have moved, so each known layout is listed.

#: `code_at`'s cache, by sha.
_CODE_AT: dict[str, dict[str, Any]] = {}


#: The files that define `PROMPT_VERSION`, `QUESTIONS_VERSION`, `OUTLOOK_PROMPT_VERSION` and
#: `MODELS`, newest layout first, each executed in order; a sha uses the first whose files all exist.
CODE_AT_LAYOUTS = (
    ("backend/llm/models.py", "backend/llm/instrument.py", "backend/llm/outlook/instrument.py"),
    ("backend/llm/models.py", "backend/llm/instrument.py", "backend/llm/outlook_instrument.py"),
    ("backend/llm/constants.py",),
)


def layout_at(exists: Callable[[str], bool]) -> tuple[str, ...]:
    """Return the first of `CODE_AT_LAYOUTS` whose files all exist.

    Args:
        exists: Says whether a repository path exists at the sha in question.

    Returns:
        The layout's file paths.

    Raises:
        FileNotFoundError: If no known layout exists.
    """
    for layout in CODE_AT_LAYOUTS:
        if all(exists(p) for p in layout):
            return layout
    raise FileNotFoundError("none of the known layouts of the instrument exists at this sha: "
                            + "; ".join(", ".join(layout) for layout in CODE_AT_LAYOUTS))


def _git_show(sha: str, path: str) -> str:
    """Return a file as it was at `sha`, decoded as UTF-8 with no newline translation."""
    out = subprocess.run(["git", "show", f"{sha}:{path}"], capture_output=True, cwd=paths.PROJECT_ROOT,
                         check=True).stdout
    return out.decode("utf-8")


def _exists_at(sha: str, path: str) -> bool:
    """Return whether a file exists at `sha`."""
    return subprocess.run(["git", "cat-file", "-e", f"{sha}:{path}"], capture_output=True,
                          cwd=paths.PROJECT_ROOT).returncode == 0


@contextmanager
def _modules_at(sha: str, layout: tuple[str, ...]) -> Iterator[dict[str, Any]]:
    """Execute the layout's files as they were at `sha`, importing each other and the prompts from that sha.

    While they run, each `backend.llm.<name>` is the sha's copy in `sys.modules` and on its parent
    package; afterwards the real modules are put back. Yields every name the files define, later winning.
    """
    import importlib
    import sys
    import types

    from backend.llm import prompt_files

    missing = object()
    saved: dict[str, Any] = {}

    def parent_of(name: str) -> tuple[Any, str]:
        """Return the package `backend.llm.<name>` is an attribute of, and that attribute."""
        parent, _, attr = f"backend.llm.{name}".rpartition(".")
        return importlib.import_module(parent), attr

    def install(name: str, mod: Any) -> None:
        """Put `mod` in place of `backend.llm.<name>`, saving what was there the first time."""
        full = f"backend.llm.{name}"
        package, attr = parent_of(name)
        saved.setdefault(name, (sys.modules.get(full, missing), getattr(package, attr, missing)))
        sys.modules[full] = mod
        setattr(package, attr, mod)

    def load_at(name: str) -> str:
        """Return one prompt's text as it was at `sha`, checked as `prompt_files` checks the working tree's."""
        return prompt_files.checked(
            _git_show(sha, f"backend/llm/prompts/{name}.txt"), f"{sha[:8]}:backend/llm/prompts/{name}.txt")

    files_at = types.ModuleType("backend.llm.prompt_files")
    files_at.load = load_at
    ns: dict[str, Any] = {}
    try:
        install("prompt_files", files_at)
        for path in layout:
            name = ".".join(Path(path).relative_to("backend/llm").with_suffix("").parts)
            mod = types.ModuleType(f"backend.llm.{name}")
            install(name, mod)   # @dataclass looks its module up by name
            exec(compile(_git_show(sha, path), f"{name}@{sha[:8]}", "exec"), mod.__dict__)
            ns.update(mod.__dict__)
        yield ns
    finally:
        for name, (mod, attr) in saved.items():
            full = f"backend.llm.{name}"
            if mod is missing:
                sys.modules.pop(full, None)
            else:
                sys.modules[full] = mod
            package, key = parent_of(name)
            if attr is missing:
                if hasattr(package, key):
                    delattr(package, key)
            else:
                setattr(package, key, attr)


#: A file older shas have and the working tree does not: their instrument files import the
#: calendar question map from it.
UTIL_CONSTANTS = "backend/util/constants.py"


@contextmanager
def _util_constants_at(sha: str) -> Iterator[None]:
    """Make `backend.util.constants` that file as it was at `sha` while the block runs, if it exists there."""
    import sys
    import types

    import backend.util as package

    if not _exists_at(sha, UTIL_CONSTANTS):
        yield
        return
    mod = types.ModuleType("backend.util.constants")
    exec(compile(_git_show(sha, UTIL_CONSTANTS), f"util.constants@{sha[:8]}", "exec"), mod.__dict__)
    sys.modules["backend.util.constants"] = mod
    package.constants = mod
    try:
        yield
    finally:
        sys.modules.pop("backend.util.constants", None)
        del package.constants


def _constants_namespace_at(sha: str) -> dict[str, Any]:
    """Execute the single llm/constants.py of the oldest layout as it was at `sha`; return its names."""
    src = subprocess.run(["git", "show", f"{sha}:backend/llm/constants.py"], capture_output=True,
                         text=True, encoding="utf-8", cwd=paths.PROJECT_ROOT, check=True).stdout
    import sys
    import types
    name = f"constants_at_{sha[:8]}"
    mod = types.ModuleType(name)
    sys.modules[name] = mod   # @dataclass looks its module up by name
    exec(compile(src, f"constants@{sha[:8]}", "exec"), mod.__dict__)
    return mod.__dict__


def _models_from_old_sources(sha: str, got: dict[str, Any]) -> None:
    """Fill `got`'s scorer and outlook models from a sha with no `MODELS`, by regex over its source text.

    Such a sha named them in `util/pipeline.py` and `llm/outlook.py`; a missing file or name gives None.
    """
    pipe = subprocess.run(["git", "show", f"{sha}:backend/util/pipeline.py"], capture_output=True,
                          text=True, encoding="utf-8", cwd=paths.PROJECT_ROOT).stdout
    m = re.search(r'SCORING_(?:SPEC|MODEL)\s*=\s*(?:langchain_llm\.ModelSpec\()?"([^"]+)"', pipe)
    got["scorer_model"] = m.group(1) if m else None
    out_src = subprocess.run(["git", "show", f"{sha}:backend/llm/outlook.py"], capture_output=True,
                             text=True, encoding="utf-8", cwd=paths.PROJECT_ROOT).stdout
    m = re.search(r'OUTLOOK_(?:SPEC|MODEL)\s*=\s*(?:langchain_llm\.ModelSpec\()?"([^"]+)"', out_src)
    got["outlook_model"] = m.group(1) if m else None


def code_at(sha: str) -> dict[str, Any]:
    """Return the versions and models the code at `sha` computes, by executing that commit's files alone.

    The files come from `git show` at the sha (`layout_at` picks which), never from the working tree;
    results are cached per sha.

    Args:
        sha: A git commit, as stamped on a stored row.

    Returns:
        sha, PROMPT_VERSION, QUESTIONS_VERSION, OUTLOOK_PROMPT_VERSION, scorer_model and outlook_model,
        or sha and error when the commit cannot be read or executed.
    """
    if sha in _CODE_AT:
        return _CODE_AT[sha]
    got: dict[str, Any] = {"sha": sha}
    try:
        layout = layout_at(lambda path: _exists_at(sha, path))
        with _util_constants_at(sha):
            if layout == ("backend/llm/constants.py",):
                ns = _constants_namespace_at(sha)
            else:
                with _modules_at(sha, layout) as ns:
                    pass
        got.update({k: ns.get(k) for k in ("PROMPT_VERSION", "QUESTIONS_VERSION", "OUTLOOK_PROMPT_VERSION")})
        if "MODELS" in ns:
            got["scorer_model"] = ns["MODELS"]["scorer"]["model"]
            got["outlook_model"] = ns["MODELS"]["outlook"]["model"]
        else:
            _models_from_old_sources(sha, got)
    except Exception as exc:  # an unreachable sha is itself a finding
        got["error"] = str(exc)[:200]
    _CODE_AT[sha] = got
    return got


def _snapshot_stamps(cur: PgCursor, missing: list[str], disagree: list[str]) -> list[dict[str, Any]]:
    """Return each snapshot's stamps since `SINCE_STAMPS`, adding to `missing` and `disagree`."""
    rows = _q(cur, """SELECT country_iso2, run_date, git_sha, prompt_version, scoring_model, scoring_params,
                             manifest->'scoring'->>'questions_version', scorer_input_sha256
                        FROM risk_snapshot WHERE run_date >= %s ORDER BY run_date, country_iso2""", (SINCE_STAMPS,))
    # The latest attempt per (country, date): a retry is its own row.
    costs = {(r[0], r[1]): r[2] for r in _q(cur, "SELECT DISTINCT ON (country_iso2, run_date) country_iso2, run_date, "
                                                 "spend_usd FROM run_ledger WHERE job_type = 'etl' "
                                                 "ORDER BY country_iso2, run_date, started_at DESC")}
    snaps = []
    for iso2, d, sha, pv, model, params, qv, input_sha in rows:
        rec = {"iso2": iso2, "run_date": d.isoformat(), "git_sha": (sha or "")[:8], "prompt_version": (pv or "")[:12],
               "questions_version": (qv or "")[:12], "scoring_params": params,
               "cost_usd": float(costs[(iso2, d)]) if costs.get((iso2, d)) is not None else None,
               "scorer_input_sha256": bool(input_sha)}
        for k in ("git_sha", "prompt_version", "questions_version", "scoring_params", "cost_usd"):
            if rec[k] in (None, ""):
                missing.append(f"{iso2} {d} snapshot: no {k}")
        if sha:
            at = code_at(sha)
            if at.get("error"):
                disagree.append(f"{iso2} {d}: git_sha {sha[:8]} unreadable ({at['error'][:60]})")
            else:
                if at.get("PROMPT_VERSION") and pv != at["PROMPT_VERSION"]:
                    disagree.append(f"{iso2} {d}: prompt_version {pv[:12]} but the code at {sha[:8]} computes "
                                    f"{at['PROMPT_VERSION'][:12]}")
                if at.get("QUESTIONS_VERSION") and qv and qv != at["QUESTIONS_VERSION"]:
                    disagree.append(f"{iso2} {d}: questions_version differs from the code at {sha[:8]}")
                if at.get("scorer_model") and model != at["scorer_model"]:
                    disagree.append(f"{iso2} {d}: scoring_model {model} but the code at {sha[:8]} names "
                                    f"{at['scorer_model']}")
        snaps.append(rec)
    return snaps


def _outlook_stamps(cur: PgCursor, missing: list[str], disagree: list[str]) -> list[dict[str, Any]]:
    """Return each outlook's stamps since `SINCE_STAMPS`, adding to `missing` and `disagree`."""
    outs = _q(cur, """SELECT country_iso2, run_date, git_sha, outlook_prompt_version, outlook_model,
                             manifest->>'params' FROM country_outlook WHERE run_date >= %s""", (SINCE_STAMPS,))
    outlooks = []
    for iso2, d, sha, opv, model, params in outs:
        rec = {"iso2": iso2, "run_date": d.isoformat(), "git_sha": (sha or "")[:8],
               "outlook_prompt_version": (opv or "")[:12], "outlook_model": model, "params": params}
        if not params:
            missing.append(f"{iso2} {d} outlook: no params stamp (recorded from 2026-11-28)")
        if sha:
            at = code_at(sha)
            if at.get("OUTLOOK_PROMPT_VERSION") and opv != at["OUTLOOK_PROMPT_VERSION"]:
                disagree.append(f"{iso2} {d} outlook: outlook_prompt_version {opv[:12]} but the code at "
                                f"{sha[:8]} computes {at['OUTLOOK_PROMPT_VERSION'][:12]}")
            if at.get("outlook_model") and model != at["outlook_model"]:
                disagree.append(f"{iso2} {d} outlook: model {model} but the code at {sha[:8]} names "
                                f"{at['outlook_model']}")
        outlooks.append(rec)
    return outlooks


def check_stamps(cur: PgCursor) -> dict[str, Any]:
    """Check every snapshot's and outlook's stamps are present and agree with the code at its git_sha.

    Args:
        cur: A cursor on a read-only connection.

    Returns:
        The snapshots' and outlooks' stamps, what is missing, what disagrees with `code_at`, and the
        versions computed per sha.
    """
    missing: list[str] = []
    disagree: list[str] = []
    snaps = _snapshot_stamps(cur, missing, disagree)
    outlooks = _outlook_stamps(cur, missing, disagree)
    return {"snapshots": snaps, "outlooks": outlooks, "missing": missing, "disagree_with_code_at_sha": disagree,
            "code_at": {k[:8]: {kk: (str(vv)[:12] if vv else vv) for kk, vv in v.items()} for k, v in _CODE_AT.items()}}


# --------------------------------------------------------------------------- carry

def check_carry(cur: PgCursor) -> dict[str, Any]:
    """List the answers each country's latest snapshot carried forward, with their age and model.

    Args:
        cur: A cursor on a read-only connection.

    Returns:
        Per country the run date, the carry block, each carried item, and those past `CARRY_DAYS`.
    """
    out = {}
    for iso2, d, carry, log in _q(cur, """SELECT DISTINCT ON (country_iso2) country_iso2, run_date,
                                                 manifest->'scoring'->'carry', manifest->'scoring'->'carry_log'
                                            FROM risk_snapshot ORDER BY country_iso2, run_date DESC"""):
        log = log or []
        stamps = {r[0]: r[1] for r in _q(cur, "SELECT run_date, scoring_params FROM risk_snapshot WHERE country_iso2 = %s",
                                         (iso2,))}
        items = []
        for c in log:
            src = dt.date.fromisoformat(c["from"])
            items.append({"question": c["question"], "level": c["level"], "from": c["from"],
                          "age_days": (d - src).days,
                          "model": c.get("model") or (str(stamps.get(src) or "").split(";")[0] or None),
                          "model_recorded_on_row": "model" in c})
        out[iso2] = {"run_date": d.isoformat(), "carry": carry, "carried": len(items), "items": items,
                     "past_window": [i for i in items if i["age_days"] > CARRY_DAYS]}
    return out


# --------------------------------------------------------------------------- rebuild

def check_rebuild(cur: PgCursor, run_date: dt.date | None = None) -> dict[str, Any]:
    """Rebuild each country's scorer input for one run date, from the stored input and from the parts alone.

    Args:
        cur: A cursor on a read-only connection.
        run_date: The run date; the newest snapshot date when None.

    Returns:
        Per country whether each rebuild matches the stored `scorer_input_sha256`, and all_match.
    """
    from backend.llm import scorer, reconstruct
    run_date = run_date or _q(cur, "SELECT max(run_date) FROM risk_snapshot")[0][0]
    out: dict[str, Any] = {"run_date": run_date.isoformat(), "countries": {}}
    countries = [iso2 for (iso2,) in _q(cur, "SELECT country_iso2 FROM risk_snapshot WHERE run_date = %s ORDER "
                                         "BY 1", (run_date,))]
    # The rebuilds read through their own connections and take minutes for a full week; left open, this
    # cursor's transaction idles past Neon's five-minute idle-in-transaction limit and the server closes it.
    cur.connection.rollback()
    for iso2 in countries:
        snap = store.read_snapshot(iso2, run_date)
        stored_input = reconstruct.rebuild_payload(iso2, run_date, snapshot=snap)
        # A second rebuild from the parts alone, with the stored input set aside:
        # what a future switch could do if the input artifact were lost.
        parts = dict(snap)
        parts["scorer_input_sha256"] = None
        rebuilt = reconstruct.rebuild_payload(iso2, run_date, snapshot=parts)
        sent = scorer.sent_sha256(scorer.sent_bytes(rebuilt["payload"])) if rebuilt.get("payload") else None
        out["countries"][iso2] = {
            "stored_input": stored_input.get("source"), "stored_input_ok": stored_input.get("ok"),
            "stored_input_matches_stamp": stored_input.get("sent_sha256") == snap.get("scorer_input_sha256"),
            "from_parts_ok": rebuilt.get("ok"),
            "from_parts_byte_identical": sent == snap.get("scorer_input_sha256"),
            "from_parts_failed_checks": [c for c in rebuilt.get("checks") or [] if not c.get("ok")],
        }
    out["all_match"] = all(v["stored_input_matches_stamp"] for v in out["countries"].values()) if out["countries"] else False
    return out


# --------------------------------------------------------------------------- caches

def _current_versions() -> dict[str, set[str]]:
    """Return the cache versions the working tree's code produces, per artifact kind."""
    from backend.llm import digest, masking
    from backend.llm import gate as gate_mod
    return {
        "relevance": {gate_mod.cache_version(gate_mod.DEFAULT_SPEC.tag(), m) for m in gate_mod.INPUT_MODES},
        "digest": {digest.cache_version(), masking.masked_cache_version()},
        "rewrite": {masking.rewrite_cache_version()},
        "lessons": {outlook_instrument.OUTLOOK_PROMPT_VERSION},
        "prompt": {instrument.PROMPT_VERSION},
    }


def check_caches(cur: PgCursor) -> dict[str, Any]:
    """Count the cached model output by kind, mode, version and model, and find versions no code produces.

    Args:
        cur: A cursor on a read-only connection.

    Returns:
        The counts, the dead versions and those no stored row references, and a note.
    """
    rows =_q(cur, "SELECT kind, mode, version, model, count(*), min(created_at)::date, max(created_at)::date "
                   "FROM llm_artifact GROUP BY 1, 2, 3, 4 ORDER BY 1, 2, 6")
    referenced = set()
    for (versions,) in _q(cur, "SELECT manifest->'census'->'versions' FROM risk_snapshot"):
        for k, v in (versions or {}).items():
            if isinstance(v, str) and len(v) >= 32:
                referenced.add(v)
    for (pv,) in _q(cur, "SELECT DISTINCT prompt_version FROM risk_snapshot"):
        referenced.add(pv)
    for (lv,) in _q(cur, "SELECT DISTINCT lessons_version FROM country_outlook WHERE lessons_version IS NOT NULL"):
        referenced.add(lv)
    current = _current_versions()
    table, dead = [], []
    for kind, mode, version, model, n, first, last in rows:
        live = version in current.get(kind, set()) or kind == "scorer_input"
        rec = {"kind": kind, "mode": mode, "version": version[:12], "model": model, "rows": n,
               "first": first.isoformat(), "last": last.isoformat(), "producible_now": live,
               "referenced_by_a_stored_row": version in referenced}
        table.append(rec)
        if not live:
            dead.append(rec)
    return {"by_kind_mode_version_model": table,
            "dead": {"versions": len(dead), "rows": sum(d["rows"] for d in dead),
                     "unreferenced_versions": [d for d in dead if not d["referenced_by_a_stored_row"]]},
            "note": "dead = no code path produces this version now; nothing is deleted while a stored row "
                    "references it or it holds a model's output a backtest compares against"}


# --------------------------------------------------------------------------- indicators

def check_indicators(cur: PgCursor) -> dict[str, Any]:
    """Find scored series older than their cadence, and roster countries lacking a scored series.

    Args:
        cur: A cursor on a read-only connection.

    Returns:
        The stale scored series, the missing ones per country, and the number of series.
    """
    today = dt.date.today()
    rows = _q(cur, """SELECT country_iso2, indicator_code, max(period), max(as_of), max(freq)
                        FROM indicator_series GROUP BY 1, 2 ORDER BY 1, 2""")
    stale, per_country = [], defaultdict(dict)
    for iso2, code, period, as_of, freq in rows:
        cadence = vintage.CADENCE_DAYS.get(freq or "A", 365)
        age = (today - as_of).days
        per_country[iso2][code] = {"period": period, "as_of": as_of.isoformat(), "age_days": age}
        spec = indicators.INDICATOR_REGISTRY.get(code) or {}
        if spec.get("scored") and age > cadence:
            stale.append({"iso2": iso2, "code": code, "period": period, "as_of": as_of.isoformat(),
                          "age_days": age, "cadence_days": cadence})
    scored = [c for c, s in indicators.INDICATOR_REGISTRY.items() if s.get("scored")]
    lacking = {c["iso2"]: [k for k in scored if k not in per_country.get(c["iso2"], {})]
               for c in roster.COUNTRY_ROSTER}
    return {"stale_scored_series": stale, "roster_lacking_scored_series": {k: v for k, v in lacking.items() if v},
            "series_rows": len(rows)}


# --------------------------------------------------------------------------- watch

def check_watch(cur: PgCursor) -> dict[str, Any]:
    """Find watch items open past their window, without a question, duplicated, or with masked titles.

    Args:
        cur: A cursor on a read-only connection.

    Returns:
        Counts by country and status, and each of the four findings.
    """
    today = dt.date.today()
    counts = _q(cur, "SELECT country_iso2, status, count(*) FROM watch_item GROUP BY 1, 2 ORDER BY 1, 2")
    by: dict[str, dict[str, int]] = defaultdict(dict)
    for iso2, status, n in counts:
        by[iso2][status] = n
    past = _q(cur, "SELECT country_iso2, kind, count(*) FROM watch_item WHERE status = 'open' AND window_end < %s "
                   "GROUP BY 1, 2", (today,))
    noq = _q(cur, "SELECT country_iso2, kind, count(*) FROM watch_item WHERE status = 'open' AND question IS NULL "
                  "GROUP BY 1, 2")
    items = _q(cur, "SELECT country_iso2, item_id, kind, title, due_date, status FROM watch_item")
    groups: dict[tuple[Any, ...], list[str]] = defaultdict(list)
    for iso2, item_id, kind, title, due, status in items:
        key = (iso2, kind, re.sub(r"\W+", " ", (title or "").lower()).strip(), due)
        groups[key].append(item_id)
    dupes = [{"iso2": k[0], "kind": k[1], "title": k[2][:60], "due": str(k[3]), "ids": len(v)}
             for k, v in groups.items() if len(v) > 1]
    masked_titles = _q(cur, "SELECT country_iso2, count(*) FROM watch_item WHERE title ~ '\\[(the country|a city|"
                            "a region|a person|the capital)[^]]*\\]' GROUP BY 1")
    return {"by_country_status": by,
            "open_past_window_end": [{"iso2": a, "kind": b, "n": c} for a, b, c in past],
            "open_without_question": [{"iso2": a, "kind": b, "n": c} for a, b, c in noq],
            "duplicates_same_title_and_due": dupes,
            "titles_with_mask_placeholders": {a: b for a, b in masked_titles}}


# --------------------------------------------------------------------------- forecast ledger

def check_ledger(cur: PgCursor) -> dict[str, Any]:
    """Summarise the forecast ledger: grades by variant, pending horizons, first maturation, scorer switches.

    Args:
        cur: A cursor on a read-only connection.

    Returns:
        The grades by variant and the ledger's pending and switch counts.
    """
    from backend.llm.forecast import grade as forecast_grade, report as forecast_report
    rows = _q(cur, "SELECT variant, count(*) FROM snapshot_diagnostic WHERE kind = 'outlook-eval' GROUP BY 1 ORDER BY 1")
    outlooks = store.read_all_outlooks()
    graded = {(r[0], r[1], r[2]) for r in _q(cur, "SELECT country_iso2, run_date, payload->>'horizon' "
                                                   "FROM snapshot_diagnostic WHERE kind = 'outlook-eval' "
                                                   "AND variant NOT LIKE '%%|%%'")}
    today = dt.date.today()
    first = {h: forecast_report._first_maturation(outlooks, graded, h, today) for h in forecast_grade.PRODUCTION_VARIANTS}
    pending = sum(1 for o in outlooks for h in forecast_grade.PRODUCTION_VARIANTS
                  if (o["country_iso2"], o["run_date"], h) not in graded)
    return {"by_variant": {v: n for v, n in rows}, "outlooks": len(outlooks), "pending_horizons": pending,
            "first_possible_maturation": first,
            "pending_across_switch": forecast_grade.pending_across_switch(outlooks, graded)["count"],
            "scorer_switches": forecast_grade.scorer_switches()}


# --------------------------------------------------------------------------- integrity

def check_integrity(cur: PgCursor) -> dict[str, Any]:
    """Find articles no manifest or cache references, rows without their snapshot, and bad costs.

    Args:
        cur: A cursor on a read-only connection.

    Returns:
        The orphan counts and lists, articles with many versions, and null or negative costs.
    """
    referenced_urls, referenced_hashes = set(), set()
    for (m,) in _q(cur, "SELECT manifest FROM risk_snapshot"):
        m = m or {}
        for s in m.get("selected") or []:
            referenced_urls.add(s.get("url"))
            referenced_hashes.add(s.get("content_sha256"))
        for g in ((m.get("census") or {}).get("articles") or {}).get("gate_labels") or []:
            referenced_urls.add(g.get("url"))
            referenced_hashes.add(g.get("content_sha256"))
    cache_hashes = {r[0] for r in _q(cur, "SELECT DISTINCT content_sha256 FROM llm_artifact")}
    # The empty hash of a body-less article is not a reference: it would match every title-only entry.
    referenced_hashes -= {"", None}
    cache_hashes -= {"", None}
    arts = _q(cur, "SELECT url, content_sha256, created_at::date FROM article")
    orphans = [a for a in arts if a[0] not in referenced_urls
               and not (a[1] and (a[1] in referenced_hashes or a[1] in cache_hashes))]
    by_month = Counter(a[2].strftime("%Y-%m") for a in orphans)
    snapshot_keys = {(r[0], r[1]) for r in _q(cur, "SELECT country_iso2, run_date FROM risk_snapshot")}
    tied = ("scorer-calls", "replay", "rescore", "canary")
    diag_orphans = [{"iso2": r[0], "run_date": r[1].isoformat(), "kind": r[2]}
                    for r in _q(cur, "SELECT country_iso2, run_date, kind FROM snapshot_diagnostic WHERE kind = ANY(%s)",
                                (list(tied),))
                    if (r[0], r[1]) not in snapshot_keys and r[2] != "canary"]
    outlook_orphans = [{"iso2": r[0], "run_date": r[1].isoformat()}
                       for r in _q(cur, "SELECT country_iso2, run_date FROM country_outlook")
                       if (r[0], r[1]) not in snapshot_keys]
    dup_articles = _q(cur, "SELECT url, count(*) FROM article GROUP BY 1 HAVING count(*) > 3 ORDER BY 2 DESC LIMIT 10")
    bad_cost = _q(cur, "SELECT job_type, country_iso2, run_date, spend_usd FROM run_ledger "
                       "WHERE spend_usd IS NULL OR spend_usd < 0")
    return {"articles": len(arts), "orphan_articles": len(orphans), "orphan_articles_by_month": dict(sorted(by_month.items())),
            "diagnostics_without_snapshot": diag_orphans, "outlooks_without_snapshot": outlook_orphans,
            "urls_with_more_than_3_versions": [{"url": u[:90], "versions": n} for u, n in dup_articles],
            "null_or_negative_costs": [{"job": a, "iso2": b, "run_date": str(c), "spend": d} for a, b, c, d in bad_cost]}


# --------------------------------------------------------------------------- run_ledger

def check_run_ledger(cur: PgCursor) -> dict[str, Any]:
    """List the run ledger's failed attempts since `SINCE_LEDGER`, whether each was retried, and repeats.

    Args:
        cur: A cursor on a read-only connection.

    Returns:
        Counts by job and status, the attempts not ok, those with several attempts, and the key.
    """
    rows = _q(cur, """SELECT job_type, country_iso2, run_date, status, error, started_at, finished_at
                        FROM run_ledger WHERE run_date >= %s ORDER BY started_at""", (SINCE_LEDGER,))
    bad = [r for r in rows if r[3] != "ok"]
    out = []
    for job, iso2, d, status, err, started, finished in bad:
        retried = any(r[0] == job and r[1] == iso2 and r[2] == d and r[3] == "ok" and r[5] > started for r in rows)
        out.append({"job": job, "iso2": iso2, "run_date": str(d), "status": status, "error": (err or "")[:160],
                    "retried_ok_later": retried})
    jobs = Counter((r[0], r[3]) for r in rows)
    attempts = Counter((r[0], r[1], r[2]) for r in rows)
    return {"since": SINCE_LEDGER.isoformat(), "rows": len(rows), "by_job_status": {f"{a}/{b}": n for (a, b), n in jobs.items()},
            "not_ok": out,
            "multi_attempt": {f"{a}/{b or '-'}/{c}": n for (a, b, c), n in attempts.items() if n > 1},
            "key": schema.primary_key(cur, "run_ledger"),
            "note": "since 2026-11-29 the key includes started_at: every attempt is a row, readers take the latest"}


#: Every check, in the order the report runs them.
CHECKS: dict[str, Callable[..., dict[str, Any]]] = {
    "schema": check_schema, "cadence": check_cadence, "stamps": check_stamps, "carry": check_carry,
    "rebuild": check_rebuild, "caches": check_caches, "indicators": check_indicators, "watch": check_watch,
    "ledger": check_ledger, "integrity": check_integrity, "run_ledger": check_run_ledger,
}


def run_audit(label: str = "", only: str = "") -> dict[str, Any]:
    """Run the audit into `audit_<label>.json` (`main.py audit`).

    Args:
        label: The report's label; today's UTC date when empty.
        only: A comma-separated list of check names; all of them when empty.

    Returns:
        The report, as `run` returns it.
    """
    db.announce()
    label = label or dt.datetime.now(dt.timezone.utc).date().isoformat()
    return run(label, [s.strip() for s in only.split(",") if s.strip()] or None)


def run(label: str, only: list[str] | None = None) -> dict[str, Any]:
    """Run the checks with every connection read-only, so the server itself refuses a write.

    Args:
        label: The report's label, part of its file name.
        only: The check names to run; all of them when None.

    Returns:
        The report: label, host, database, time and each check's findings (or its error).
    """
    with db.read_only():
        return _run(label, only)


def _run(label: str, only: list[str] | None) -> dict[str, Any]:
    """Run the checks on one connection, a failed check recorded as its error, and write the report."""
    host, database = db.where()
    conn = db.connect()
    out: dict[str, Any] = {"label": label, "host": host, "database": database,
                           "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                           "checks": {}}
    try:
        with conn.cursor() as cur:
            for name, fn in CHECKS.items():
                if only and name not in only:
                    continue
                try:
                    out["checks"][name] = fn(cur)
                except Exception as exc:
                    out["checks"][name] = {"error": f"{exc.__class__.__name__}: {str(exc)[:300]}"}
                # One read-only transaction per check, so no check inherits an earlier one's idle time.
                conn.rollback()
                print(f"[audit] {name}: done")
    finally:
        conn.rollback()
        conn.close()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / f"audit_{label}.json"
    path.write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    print(f"[audit] wrote {path}")
    return out

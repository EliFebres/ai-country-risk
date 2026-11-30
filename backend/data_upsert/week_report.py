"""One run date's results per country, read from the database over read-only connections.

A report after the weekly run: it pays for nothing and writes only
`backend/data/reports/week_<date>.{json,md}`.

    python -m backend.main week-report 2026-11-29 --log backend/data/logs/run-2026-11-29.log

Three numbers are not stored and are derived here:
  * the story count, from the run log's `[gate] XX: N relevant in S stories` line;
  * the data-only composite: `combine.composite_12m` over the stored ledger data halves;
  * the outlook block's calendar rows by importance, with the window and Low fallback
    `outlook.blocks._calendar_rows` uses.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from typing import Any

from backend.util import env

env.load()

from backend.data_upsert import store  # noqa: E402
from backend.llm import combine  # noqa: E402
from backend.llm.outlook import instrument as outlook_instrument  # noqa: E402
from backend.util import indicators, roster, db, paths  # noqa: E402
from backend.data_fetching import market_config  # noqa: E402

LEDGERS = ("friction", "order", "information", "edge")
OUT_DIR = paths.DATA_DIR / "reports"
# An interface with news_fetching/gather.py, which writes this line to the run log.
STORY_LINE = re.compile(r"^\[gate\] ([A-Z]{2}): (\d+) relevant in (\d+) stories")


def _ledger_rows(run_date: dt.date) -> dict[str, dict[str, Any]]:
    """Return the newest etl and outlook run_ledger row per country on `run_date`."""
    conn = db.connect()
    out: dict[str, dict[str, Any]] = {}
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT DISTINCT ON (job_type, country_iso2) job_type, country_iso2, status, spend_usd, "
                "started_at, finished_at, error, detail FROM run_ledger "
                "WHERE run_date = %s AND job_type IN ('etl', 'outlook') "
                "ORDER BY job_type, country_iso2, started_at DESC", (run_date,))
            for job, iso2, status, spend, started, finished, err, detail in cur.fetchall():
                out.setdefault(iso2, {})[job] = {
                    "status": status, "usd": float(spend) if spend is not None else None,
                    "seconds": (detail or {}).get("seconds")
                    or (round((finished - started).total_seconds()) if finished and started else None),
                    "error": err}
    finally:
        conn.close()
    return out


def _calendar(iso2: str, run_date: dt.date) -> dict[str, Any]:
    """Return the outlook block's calendar rows by importance, as `outlook.blocks._calendar_rows` picks them."""
    if iso2 not in market_config.FMP_CALENDAR_COUNTRIES:
        return {"H": 0, "M": 0, "L": 0, "status": "not in the FMP allowlist"}
    S = outlook_instrument.OUTLOOK_SCORING
    window = dict(start=run_date, end=run_date + dt.timedelta(days=S["calendar_horizon_days"]),
                  created_before=run_date)
    h = len(store.read_calendar_events(iso2, importance=("h",), **window))
    m = len(store.read_calendar_events(iso2, importance=("m",), **window))
    if h or m:
        return {"H": h, "M": m, "L": 0, "status": "available"}
    low = len(store.read_calendar_events(iso2, importance=("l",), **window)) if S["calendar_low_fallback"] else 0
    return {"H": 0, "M": 0, "L": low, "status": "low only" if low else "none"}


def _log(path: str | None) -> dict[str, dict[str, Any]]:
    """Return each country's story count and MaskLeak lines from the run log at `path`, if any."""
    out: dict[str, dict[str, Any]] = {}
    if not path:
        return out
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            m = STORY_LINE.match(line)
            if m:
                out.setdefault(m.group(1), {})["stories"] = int(m.group(3))
            if "MaskLeak" in line:
                iso2 = (re.search(r"\b([A-Z]{2})\b", line) or [None, "?"])[1]
                out.setdefault(iso2, {}).setdefault("mask_leak_lines", []).append(line.strip()[:200])
    return out


def _scorer_call_counts(iso2: str, run_date: dt.date) -> tuple[dict[str, Any], dict[str, int], int]:
    """Return the country's last scorer-calls payload, its summed counts and its failed calls."""
    calls = store.read_diagnostics(kind="scorer-calls", country_iso2=iso2, run_date=run_date)
    cp = (calls[-1]["payload"] if calls else {}) or {}
    counts: dict[str, int] = {}
    failed_calls = 0
    for c in cp.get("calls") or []:
        for k, v in (c.get("counts") or {}).items():
            counts[k] = counts.get(k, 0) + (v or 0)
        failed_calls += 1 if c.get("failed") else 0
    return cp, counts, failed_calls


def country(iso2: str, run_date: dt.date, ledger: dict[str, Any],
            logged: dict[str, Any]) -> dict[str, Any] | None:
    """Return one country's report row, from its snapshot, diagnostics, outlook and ledger rows.

    Args:
        iso2: The country's ISO2 code.
        run_date: The run date to report.
        ledger: The country's run_ledger rows by job type, from `_ledger_rows`.
        logged: The country's entry from the run log, from `_log`.

    Returns:
        The report row, or None if the country has no snapshot on `run_date`.
    """
    s = store.read_snapshot(iso2, run_date)
    if not s:
        return None
    m = s.get("manifest") or {}
    sc = m.get("scoring") or {}
    census = m.get("census") or {}
    art = census.get("articles") or {}
    sel = art.get("selection") or {}
    thin = sel.get("thin_pool") or {}
    mask = census.get("mask") or {}
    ind = census.get("indicators") or {}
    versions = census.get("versions") or {}
    qs = sc.get("questions") or {}
    led = sc.get("ledgers") or {}

    data_only = None
    data_halves = {k: {"score": (led.get(k) or {}).get("data")} for k in LEDGERS}
    try:
        data_only = combine.composite_12m(data_halves)["raw"]
    except ValueError:
        pass

    cp, counts, failed_calls = _scorer_call_counts(iso2, run_date)
    merge = cp.get("merge") or sc.get("merge") or {}

    o = store.read_outlook(iso2, run_date) or {}
    om = o.get("manifest") or {}
    scored_codes = [c for c, spec in indicators.INDICATOR_REGISTRY.items() if spec.get("scored")]

    return {
        "score_12m": s["score_12m"], "score_3m": s["score_3m"],
        "ledgers": {k: {"score": s.get(f"{k}_score"), "data": (led.get(k) or {}).get("data"),
                        "news": (led.get(k) or {}).get("news"), "mode": (led.get(k) or {}).get("mode")}
                    for k in LEDGERS},
        "data_only": data_only,
        "gap_12m_minus_data_only": round(s["score_12m"] - data_only, 1) if data_only is not None else None,
        "fetched": art.get("fetched"), "after_dedupe": art.get("after_dedupe"),
        "passed_gate": art.get("passed_gate"), "stories": logged.get("stories"),
        "selected": art.get("selected"), "budget": art.get("budget"), "shortfall": sel.get("shortfall"),
        "thin_pool": bool(thin.get("triggered")),
        "thin_pool_detail": {k: thin.get(k) for k in ("selected_before", "extra_new", "extra_relevant",
                                                      "stories_after", "final_selected")} if thin.get("triggered") else None,
        "answered_of_16": sum(1 for q in qs.values() if (q or {}).get("level") is not None and not (q or {}).get("carried")),
        "carried": sum(1 for q in qs.values() if (q or {}).get("carried")),
        "questions": {k: (q or {}).get("level") for k, q in sorted(qs.items())},
        "calls": merge.get("k") or len(cp.get("calls") or []),
        "merge_extended": bool(merge.get("extended") or versions.get("merge_extended")),
        "quote_null": counts.get("levels_nulled_quote_not_found", 0),
        "title_only_null": counts.get("levels_nulled_title_only", 0),
        "title_only_dropped": sel.get("title_only_dropped"), "wall_override": sel.get("wall_override"),
        "mask": {k: mask.get(k) for k in ("hits", "regenerated", "replaced_by_code", "payload_leaks",
                                          "fallback_digests", "fallback_texts", "publisher_mentions")},
        "mask_leak_lines": logged.get("mask_leak_lines") or [],
        "schema_violations_repaired": versions.get("schema_violations", 0),
        "violation_problems": sorted({v.get("problem") for v in versions.get("violations") or []}),
        "failed_scorer_calls": failed_calls,
        "outlook_violations": om.get("schema_violations"),
        "indicators_resolved": len(sc.get("indicators") or {}), "indicators_scored_of": len(scored_codes),
        "unscored_indicators": sc.get("unscored_indicators") or [],
        "dropped_series": [{"code": d.get("code"), "reason": d.get("reason")} for d in ind.get("dropped") or []],
        "empty_ledgers": ind.get("empty_ledgers") or [],
        "calendar": _calendar(iso2, run_date),
        "outlook_calendar_rows": ((om.get("blocks") or {}).get("dated_items") or {}).get("calendar_rows"),
        "legal_badge": s.get("restricted_badge"),
        "cost_usd": round(sum(v.get("usd") or 0 for v in ledger.values()), 4),
        "etl_usd": (ledger.get("etl") or {}).get("usd"), "outlook_usd": (ledger.get("outlook") or {}).get("usd"),
        "seconds": (ledger.get("etl") or {}).get("seconds"),
        "git_sha": (s.get("git_sha") or "")[:7], "scoring_params": s.get("scoring_params"),
        "selected_urls": [x.get("url") for x in m.get("selected") or []],
    }


def week(run_date: dt.date, log_path: str | None) -> dict[str, Any]:
    """Return every roster country's report row for `run_date`, read-only.

    Args:
        run_date: The run date to report.
        log_path: The run log to read story counts from, or None.

    Returns:
        `run_date`, the scored `countries` by ISO2, and the `unscored` countries with their etl row.
    """
    with db.read_only():
        ledgers = _ledger_rows(run_date)
        logged = _log(log_path)
        rows: dict[str, Any] = {}
        missing: list[dict[str, Any]] = []
        for c in roster.COUNTRY_ROSTER:
            iso2 = c["iso2"]
            row = country(iso2, run_date, ledgers.get(iso2, {}), logged.get(iso2, {}))
            if row is None:
                missing.append({"iso2": iso2, "etl": ledgers.get(iso2, {}).get("etl")})
            else:
                row["ran_this_log"] = iso2 in logged
                rows[iso2] = row
    return {"run_date": run_date.isoformat(), "countries": rows, "unscored": missing}


def _fmt(v: Any) -> str:
    """Format one table cell: a dash for None, `:g` for a float."""
    return "—" if v is None else (f"{v:g}" if isinstance(v, float) else str(v))


def markdown(got: dict[str, Any]) -> str:
    """Return the week as a Markdown table, highest 12m score first, with per-country notes.

    Args:
        got: The week, as `week` returns it.

    Returns:
        The Markdown text, ending in a newline.
    """
    rows =sorted(got["countries"].items(), key=lambda kv: kv[1]["score_12m"], reverse=True)
    head = ("| # | iso2 | 12m | 3m | friction d/n | order d/n | info d/n | edge d/n | data-only | gap | "
            "fetched | gate | stories | sel | short | thin | ans/16 | ext | qnull | t-only | wall | "
            "mask h/r/c | ind/13 | cal H/M/L | badge | $ | s |")
    lines = [f"# {got['run_date']}: {len(rows)} scored, {len(got['unscored'])} unscored", "",
             head, "|" + "---|" * (head.count("|") - 1)]
    for i, (iso2, c) in enumerate(rows, 1):
        L = c["ledgers"]
        led = " | ".join(f"{_fmt(L[k]['score'])} ({_fmt(L[k]['data'])}/{_fmt(L[k]['news'])})" for k in LEDGERS)
        mk = c["mask"]
        cal = c["calendar"]
        lines.append(
            f"| {i} | {iso2}{'' if c['ran_this_log'] else '*'} | {c['score_12m']} | {c['score_3m']} | {led} | "
            f"{_fmt(c['data_only'])} | {_fmt(c['gap_12m_minus_data_only'])} | {_fmt(c['fetched'])} | "
            f"{_fmt(c['passed_gate'])} | {_fmt(c['stories'])} | {_fmt(c['selected'])} | {_fmt(c['shortfall'])} | "
            f"{'2nd page' if c['thin_pool'] else ''} | {c['answered_of_16']} | {'yes' if c['merge_extended'] else ''} | "
            f"{c['quote_null']} | {_fmt(c['title_only_dropped'])} | {_fmt(c['wall_override'])} | "
            f"{_fmt(mk['hits'])}/{_fmt(mk['regenerated'])}/{_fmt(mk['replaced_by_code'])} | "
            f"{c['indicators_resolved']} | {cal['H']}/{cal['M']}/{cal['L']} | "
            f"{(c['legal_badge'] or {}).get('label', 'yes') if c['legal_badge'] else ''} | "
            f"{c['cost_usd']:.3f} | {_fmt(c['seconds'])} |")
    lines.append("")
    lines.append("`*` scored earlier on this date, skipped by the same-day guard in this log.")
    for iso2, c in rows:
        extra = []
        if c["unscored_indicators"] or c["dropped_series"]:
            extra.append(f"unscored {c['unscored_indicators']} dropped {c['dropped_series']}")
        if c["empty_ledgers"]:
            extra.append(f"empty ledgers {c['empty_ledgers']}")
        if extra:
            lines.append(f"- {iso2}: " + "; ".join(extra))
    for u in got["unscored"]:
        lines.append(f"- UNSCORED {u['iso2']}: {u['etl']}")
    return "\n".join(lines) + "\n"


def run_week_report(run_date: str, log: str = "") -> dict[str, Any]:
    """Write the week as JSON and Markdown under `backend/data/reports/` (`main.py week-report`).

    Args:
        run_date: The run date, `YYYY-MM-DD`.
        log: The run log to read story counts from; empty for none.

    Returns:
        The week, as `week` returns it.

    Raises:
        ValueError: If `run_date` is not an ISO date.
    """
    db.announce()
    rd = dt.date.fromisoformat(run_date)
    got = week(rd, log or None)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stem = OUT_DIR / f"week_{rd.isoformat()}"
    stem.with_suffix(".json").write_text(json.dumps(got, indent=1, default=str), encoding="utf-8")
    stem.with_suffix(".md").write_text(markdown(got), encoding="utf-8")
    print(f"[week-report] {rd}: {len(got['countries'])} scored, {len(got['unscored'])} unscored")
    print(f"[week-report] wrote {stem}.json and .md")
    return got

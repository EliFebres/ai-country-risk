"""Step 7c: one week, all 48 countries, per country, from the database. Read-only.

    RISK_DB_TARGET=dev  python -m backend.llm.step7c_week 2026-11-29 --log backend/data/logs/2026-11-29-dev-etl.log
    RISK_DB_TARGET=prod python -m backend.llm.step7c_week 2026-11-29 --log backend/data/logs/2026-11-29-prod-etl.log

Every connection is read-only (`db.read_only`), so this runs against prod. It
is a report, not a measurement: it pays for nothing and writes only
`backend/measurements/step7c/week_<target>_<date>.{json,md}`.

Three numbers are not stored and are derived here:
  * the story count, from the run log's `[gate] XX: N relevant in S stories`
    line (the thin pool's second count is stored, as `thin_pool.stories_after`);
  * the data-only composite: `combine.composite_12m` over the stored ledger
    data halves, the same weights and renormalisation as `score_12m`;
  * the outlook block's calendar rows by importance, re-read with the window
    and the Low fallback `outlook._calendar_rows` uses.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
from typing import Any, Dict, List, Optional

from backend.util import env

env.load()

from backend.data_upsert import store  # noqa: E402
from backend.llm import combine  # noqa: E402
from backend.llm import constants as ai_constants  # noqa: E402
from backend.util import constants, db, paths  # noqa: E402

LEDGERS = ("friction", "order", "information", "edge")
OUT_DIR = paths.BACKEND_DIR / "measurements" / "step7c"
STORY_LINE = re.compile(r"^\[gate\] ([A-Z]{2}): (\d+) relevant in (\d+) stories")


def _ledger_rows(run_date: dt.date) -> Dict[str, Dict[str, Any]]:
    """The newest etl and outlook row per country on `run_date`."""
    conn = db.connect()
    out: Dict[str, Dict[str, Any]] = {}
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


def _calendar(iso2: str, run_date: dt.date) -> Dict[str, Any]:
    """The outlook block's calendar rows by importance, as `outlook._calendar_rows` picks them."""
    if iso2 not in constants.FMP_CALENDAR_COUNTRIES:
        return {"H": 0, "M": 0, "L": 0, "status": "not in the FMP allowlist"}
    S = ai_constants.OUTLOOK_SCORING
    window = dict(start=run_date, end=run_date + dt.timedelta(days=S["calendar_horizon_days"]),
                  created_before=run_date)
    h = len(store.read_calendar_events(iso2, importance=("h",), **window))
    m = len(store.read_calendar_events(iso2, importance=("m",), **window))
    if h or m:
        return {"H": h, "M": m, "L": 0, "status": "available"}
    low = len(store.read_calendar_events(iso2, importance=("l",), **window)) if S["calendar_low_fallback"] else 0
    return {"H": 0, "M": 0, "L": low, "status": "low only" if low else "none"}


def _log(path: Optional[str]) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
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


def country(iso2: str, run_date: dt.date, ledger: Dict[str, Any], logged: Dict[str, Any]) -> Optional[Dict[str, Any]]:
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

    calls = store.read_diagnostics(kind="scorer-calls", country_iso2=iso2, run_date=run_date)
    cp = (calls[-1]["payload"] if calls else {}) or {}
    counts: Dict[str, int] = {}
    failed_calls = 0
    for c in cp.get("calls") or []:
        for k, v in (c.get("counts") or {}).items():
            counts[k] = counts.get(k, 0) + (v or 0)
        failed_calls += 1 if c.get("failed") else 0
    merge = cp.get("merge") or sc.get("merge") or {}

    o = store.read_outlook(iso2, run_date) or {}
    om = o.get("manifest") or {}
    scored_codes = [c for c, spec in constants.INDICATOR_REGISTRY.items() if spec.get("scored")]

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


def week(run_date: dt.date, log_path: Optional[str]) -> Dict[str, Any]:
    with db.read_only():
        ledgers = _ledger_rows(run_date)
        logged = _log(log_path)
        rows: Dict[str, Any] = {}
        missing: List[Dict[str, Any]] = []
        for c in constants.COUNTRY_ROSTER:
            iso2 = c["iso2"]
            row = country(iso2, run_date, ledgers.get(iso2, {}), logged.get(iso2, {}))
            if row is None:
                missing.append({"iso2": iso2, "etl": ledgers.get(iso2, {}).get("etl")})
            else:
                row["ran_this_log"] = iso2 in logged
                rows[iso2] = row
    return {"target": db.resolve(), "run_date": run_date.isoformat(), "countries": rows, "unscored": missing}


def _fmt(v: Any) -> str:
    return "—" if v is None else (f"{v:g}" if isinstance(v, float) else str(v))


def markdown(got: Dict[str, Any]) -> str:
    rows = sorted(got["countries"].items(), key=lambda kv: kv[1]["score_12m"], reverse=True)
    head = ("| # | iso2 | 12m | 3m | friction d/n | order d/n | info d/n | edge d/n | data-only | gap | "
            "fetched | gate | stories | sel | short | thin | ans/16 | ext | qnull | t-only | wall | "
            "mask h/r/c | ind/13 | cal H/M/L | badge | $ | s |")
    lines = [f"# {got['target']} {got['run_date']}: {len(rows)} scored, {len(got['unscored'])} unscored", "",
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


def compare(run_date: dt.date, threshold: int = 3) -> Dict[str, Any]:
    """prod minus dev per country, from the two week files: no database.

    For a country more than `threshold` points apart, the reason: how many of
    the selected articles the two runs share, and which questions answered
    differently. Different articles with the same answers is retrieval; the
    same articles with different answers is the vote.
    """
    a = json.loads((OUT_DIR / f"week_prod_{run_date}.json").read_text(encoding="utf-8"))["countries"]
    b = json.loads((OUT_DIR / f"week_dev_{run_date}.json").read_text(encoding="utf-8"))["countries"]
    rows = []
    for iso2 in sorted(set(a) | set(b)):
        p, d = a.get(iso2), b.get(iso2)
        if not p or not d:
            rows.append({"iso2": iso2, "prod": p and p["score_12m"], "dev": d and d["score_12m"], "diff": None})
            continue
        su, du = set(filter(None, p["selected_urls"])), set(filter(None, d["selected_urls"]))
        shared = len(su & du)
        moved = {q: (d["questions"].get(q), lv) for q, lv in p["questions"].items() if d["questions"].get(q) != lv}
        diff = p["score_12m"] - d["score_12m"]
        led = {k: round((p["ledgers"][k]["news"] or 0) - (d["ledgers"][k]["news"] or 0), 1) for k in LEDGERS}
        reason = None
        if abs(diff) > threshold:
            overlap = shared / max(len(su | du), 1)
            reason = ("different articles" if overlap < 0.6 else "a different vote on largely the same articles")
        rows.append({"iso2": iso2, "prod": p["score_12m"], "dev": d["score_12m"], "diff": diff,
                     "shared_selected": shared, "prod_selected": len(su), "dev_selected": len(du),
                     "questions_moved (dev, prod)": moved, "news_diff_by_ledger": led,
                     "data_only_diff": round((p["data_only"] or 0) - (d["data_only"] or 0), 2),
                     "same_code": p["git_sha"] == d["git_sha"], "reason": reason})
    out = {"run_date": run_date.isoformat(), "threshold": threshold, "rows": rows,
           "over_threshold": [r for r in rows if r["diff"] is not None and abs(r["diff"]) > threshold]}
    (OUT_DIR / f"compare_{run_date}.json").write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run_date")
    ap.add_argument("--log", default="")
    ap.add_argument("--compare", action="store_true", help="prod minus dev from the two week files")
    args = ap.parse_args()
    rd = dt.date.fromisoformat(args.run_date)
    if args.compare:
        out = compare(rd)
        for r in out["rows"]:
            print(f"{r['iso2']}: prod {r['prod']} dev {r['dev']} diff {r['diff']}"
                  + (f" | shared {r['shared_selected']}/{r['prod_selected']} | moved {r['questions_moved (dev, prod)']}"
                     f" | {r['reason']}" if r.get("reason") else ""))
        return
    got = week(rd, args.log or None)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stem = OUT_DIR / f"week_{got['target']}_{rd.isoformat()}"
    stem.with_suffix(".json").write_text(json.dumps(got, indent=1, default=str), encoding="utf-8")
    stem.with_suffix(".md").write_text(markdown(got), encoding="utf-8")
    print(f"[step7c] {got['target']} {rd}: {len(got['countries'])} scored, {len(got['unscored'])} unscored")
    print(f"[step7c] wrote {stem}.json and .md")


if __name__ == "__main__":
    main()

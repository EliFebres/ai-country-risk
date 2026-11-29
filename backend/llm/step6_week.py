"""Step 6, Part 5: the first gpt-6-luna week, per country, from the database.

    RISK_DB_TARGET=dev python -m backend.llm.step6_week 2026-11-29 2026-11-10
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from typing import Any, Dict

from backend.util import env

env.load()

from backend.data_upsert import store  # noqa: E402
from backend.util import constants, db, paths  # noqa: E402

LEDGERS = ("friction", "order", "information", "edge")


def _cost(iso2: str, run_date: dt.date) -> Any:
    conn = db.connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT spend_usd, input_tokens, output_tokens FROM run_ledger "
                        "WHERE job_type = 'etl' AND country_iso2 = %s AND run_date = %s "
                        "ORDER BY started_at DESC LIMIT 1", (iso2, run_date))
            r = cur.fetchone()
            return {"usd": float(r[0]) if r and r[0] is not None else None,
                    "input_tokens": r[1] if r else None, "output_tokens": r[2] if r else None}
    finally:
        conn.close()


def week(run_date: dt.date, previous: dt.date) -> Dict[str, Any]:
    out: Dict[str, Any] = {"run_date": run_date.isoformat(), "previous": previous.isoformat(), "countries": {}}
    for iso2 in constants.TEST_SET:
        s = store.read_snapshot(iso2, run_date)
        p = store.read_snapshot(iso2, previous)
        if not s:
            continue
        m = s.get("manifest") or {}
        sc = m.get("scoring") or {}
        census = m.get("census") or {}
        art = census.get("articles") or {}
        sel = art.get("selection") or {}
        mask = census.get("mask") or {}
        qs = sc.get("questions") or {}
        answered = sum(1 for q in qs.values() if (q or {}).get("level") is not None and not (q or {}).get("carried"))
        carried = sum(1 for q in qs.values() if (q or {}).get("carried"))
        led = sc.get("ledgers") or {}
        calls = store.read_diagnostics(kind="scorer-calls", country_iso2=iso2, run_date=run_date)
        cp = (calls[-1]["payload"] if calls else {}) or {}
        counts: Dict[str, int] = {}
        reasoning = 0
        for c in cp.get("calls") or []:
            for k, v in (c.get("counts") or {}).items():
                counts[k] = counts.get(k, 0) + (v or 0)
            reasoning += int(((c.get("meta") or {}).get("reasoning_tokens")) or 0)
        merge = cp.get("merge") or {}
        o = store.read_outlook(iso2, run_date) or {}
        watch = store.read_watch_items(iso2, status="open")[:5]
        ledgers = {}
        for name in LEDGERS:
            entry = led.get(name) or {}
            ledgers[name] = {"score": s.get(f"{name}_score"), "data": entry.get("data"), "news": entry.get("news"),
                             "change": (s.get(f"{name}_score") - p.get(f"{name}_score"))
                             if p and s.get(f"{name}_score") is not None and p.get(f"{name}_score") is not None else None}
        out["countries"][iso2] = {
            "score_12m": s["score_12m"], "score_3m": s["score_3m"],
            "change_12m": s["score_12m"] - p["score_12m"] if p else None,
            "ledgers": ledgers,
            "answered_of_16": answered, "carried": carried,
            "calls": merge.get("k") or len(cp.get("calls") or []), "extended": merge.get("extended"),
            "quote_null": counts.get("levels_nulled_quote_not_found", 0),
            "no_evidence_null": counts.get("levels_nulled_no_evidence", 0),
            "title_only_null": counts.get("levels_nulled_title_only", 0),
            "title_only_dropped": sel.get("title_only_dropped"), "wall_override": sel.get("wall_override"),
            "t5_selected": sel.get("t5_selected"), "selected": art.get("selected"),
            "mask": {k: mask.get(k) for k in ("hits", "regenerated", "replaced_by_code", "fallback_digests",
                                              "fallback_texts", "payload_leaks")},
            "headed_text": o.get("headed_text"),
            "outlook": {"4w": o.get("horizon_4w"), "12w": o.get("horizon_12w"), "confidence": o.get("confidence"),
                        "model": o.get("outlook_model"), "params": (o.get("manifest") or {}).get("params")},
            "top_watch": [{"kind": w["kind"], "title": w["title"], "importance": w.get("importance"),
                           "due": str(w.get("due_date") or "")} for w in watch],
            "cost": _cost(iso2, run_date), "reasoning_tokens": reasoning,
            "scoring_params": s.get("scoring_params"), "prompt_version": (s.get("prompt_version") or "")[:12],
        }
    return out


if __name__ == "__main__":
    rd = dt.date.fromisoformat(sys.argv[1])
    prev = dt.date.fromisoformat(sys.argv[2])
    got = week(rd, prev)
    path = paths.BACKEND_DIR / "measurements" / "step6" / f"week_{rd.isoformat()}.json"
    path.write_text(json.dumps(got, indent=1, default=str), encoding="utf-8")
    for iso2, c in got["countries"].items():
        led = " ".join(f"{k[:3]} {v['score']} ({v['data']}/{v['news']}, {v['change']:+d})" if v['change'] is not None
                       else f"{k[:3]} {v['score']}" for k, v in c["ledgers"].items())
        print(f"{iso2}: 12m {c['score_12m']} ({c['change_12m']:+d}) 3m {c['score_3m']} | {led} | answered "
              f"{c['answered_of_16']}/16 (+{c['carried']} carried) k={c['calls']} ext={c['extended']} | quote-null "
              f"{c['quote_null']} title-only {c['title_only_dropped']} wall {c['wall_override']} | T5 {c['t5_selected']} "
              f"| mask {c['mask']} | ${c['cost']['usd']} reasoning {c['reasoning_tokens']}")
        print(f"   outlook: {c['headed_text']}")
        for w in c["top_watch"]:
            print(f"   watch: {w['kind']} {w['importance']} {w['due']} {w['title'][:80]}")
    print(f"wrote {path}")

"""Step 7a: the measurements behind Eli's calls on deferred.md section 26.

2a ``twins``: the six step 5e twins (masked, named) scored on the production
scorer, 3 production-mode merges each. The masked arm is sent as production
sends it since 2026-11-28 (no publisher key); the named twin keeps its
publishers, as production's named twin does. ``twins-compare`` writes
masked-minus-named per country, per ledger and per question.

2b ``story``: the story check on the stored 2026-11-29 candidates, no
retrieval. Luna's links are read from each snapshot's manifest; gpt-4o-mini's
come from one fresh call per country on the same relevant list (the story
check is never cached). Writes the Luna-only pairs for hand classification.

    RISK_DB_TARGET=dev python -m backend.llm.step7a twins
    RISK_DB_TARGET=dev python -m backend.llm.step7a twins-compare
    RISK_DB_TARGET=dev python -m backend.llm.step7a story
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import itertools
import json
import os
import statistics as st
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

os.environ.setdefault("RISK_DB_TARGET", "dev")

from backend.util import env  # noqa: E402
env.load()

from backend.llm import constants as ai_constants  # noqa: E402
from backend.llm import langchain_llm, relevance, step5e  # noqa: E402
from backend.util import usage  # noqa: E402
from backend.util.db import measurement_entry  # noqa: E402

OUT_DIR = Path(__file__).resolve().parents[1] / "measurements" / "step7a"
TWINS_DIR = OUT_DIR / "twins"
TEST_SET = ["US", "PT", "KW", "HK", "TW"]
RUN_DATE = dt.date(2026, 11, 29)
#: The story check as it ran before the switch; served until 2027-01-14.
MINI_SPEC = langchain_llm.ModelSpec("gpt-4o-mini-2024-07-18", seed=42)


def _write(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, ensure_ascii=False, default=str), encoding="utf-8")


# --- 2a ----------------------------------------------------------------------

_orig_arm = step5e._arm


def _arm_production(arm: str, iso2: str):
    frozen, payload, data, masked = _orig_arm(arm, iso2)
    if masked:
        payload = step5e._blank_publishers(payload, drop=True)
    return frozen, payload, data, masked


def twins(merges: int, cap_usd: float, project_only: bool) -> None:
    step5e.configure(out_dir=str(TWINS_DIR))
    step5e._arm = _arm_production
    for arm in ("new_masked", "new_named"):
        step5e.score(arm, merges, step5e.COUNTRIES, cap_usd=cap_usd, project_only=project_only)


def twins_compare() -> Dict[str, Any]:
    step5e.configure(out_dir=str(TWINS_DIR))
    med = step5e._median
    out: Dict[str, Any] = {"countries": {}, "rule": "every country within 3 points and no ledger more than 5 apart"}
    for c in step5e.COUNTRIES:
        mk, nm = step5e.read_merges("new_masked", c), step5e.read_merges("new_named", c)
        if not mk or not nm:
            continue
        ledgers = {}
        for led in mk[0]["scoring"]["ledger_ints"]:
            a = med([m["scoring"]["ledger_ints"].get(led) for m in mk])
            b = med([m["scoring"]["ledger_ints"].get(led) for m in nm])
            ledgers[led] = {"masked": a, "named": b, "masked_minus_named": None if a is None or b is None else a - b}
        ml, nl = step5e._modal_levels(mk), step5e._modal_levels(nm)
        diffs = []
        for qid in ai_constants.QUESTION_IDS:
            if ml[qid] != nl[qid]:
                mq = next((m["answer"]["questions"][qid] for m in mk
                           if m["answer"]["questions"][qid]["level"] == ml[qid]), {})
                nq = next((m["answer"]["questions"][qid] for m in nm
                           if m["answer"]["questions"][qid]["level"] == nl[qid]), {})
                diffs.append({"question": qid, "ledger": ai_constants.LEDGER_OF_QUESTION[qid],
                              "masked": ml[qid], "named": nl[qid],
                              "masked_votes": [m["answer"]["questions"][qid]["level"] for m in mk],
                              "named_votes": [m["answer"]["questions"][qid]["level"] for m in nm],
                              "masked_quote": mq.get("quote"), "named_quote": nq.get("quote")})
        a = med([m["scoring"]["score_12m"] for m in mk])
        b = med([m["scoring"]["score_12m"] for m in nm])
        out["countries"][c] = {
            "masked_12m": [m["scoring"]["score_12m"] for m in mk], "named_12m": [m["scoring"]["score_12m"] for m in nm],
            "masked_minus_named_12m": a - b, "ledgers": ledgers, "differing_questions": diffs,
            "k_masked": [m["k"] for m in mk], "k_named": [m["k"] for m in nm]}
    cs = out["countries"]
    over_12m = [c for c, v in cs.items() if abs(v["masked_minus_named_12m"]) > 3]
    over_led = [f"{c}:{l}" for c, v in cs.items() for l, d in v["ledgers"].items()
                if d["masked_minus_named"] is not None and abs(d["masked_minus_named"]) > 5]
    out["over_3_points"], out["ledgers_over_5"] = over_12m, over_led
    out["decision"] = ("same: Luna knows the country but scores the evidence the same"
                       if not over_12m and not over_led else "differs: section 27")
    _write(OUT_DIR / "twins_compare.json", out)
    for c, v in cs.items():
        print(f"{c}: 12m {v['masked_minus_named_12m']:+} | "
              + " ".join(f"{l} {d['masked_minus_named']:+}" for l, d in v["ledgers"].items())
              + f" | {len(v['differing_questions'])} q differ")
    print(out["decision"])
    return out


# --- 2b ----------------------------------------------------------------------

def _relevant(iso2: str, run_date: dt.date):
    """The gate's relevant set as it ran, in candidate order, ready for the story check."""
    from backend.data_upsert import store
    snap = store.read_snapshot(iso2, run_date)
    man = snap["manifest"]
    labels = man["census"]["articles"]["gate_labels"]
    rel = [g for g in labels if g.get("label") == "relevant"]
    rows = store.read_articles([g["url"] for g in rel])
    items = []
    for g in rel:
        r = rows.get(g["url"]) or {}
        items.append({"url": g["url"], "title": r.get("title") or g.get("title") or "",
                      "what_happened": g.get("what_happened") or "", "publisher": r.get("publisher")})
    return man, items


def _clusters_from_links(urls: List[str], links: Dict[str, str]) -> List[List[str]]:
    parent = {u: u for u in urls}

    def find(u):
        while parent[u] != u:
            parent[u] = parent[parent[u]]
            u = parent[u]
        return u
    for a, b in links.items():
        if a in parent and b in parent:
            parent[find(a)] = find(b)
    groups: Dict[str, List[str]] = {}
    for u in urls:
        groups.setdefault(find(u), []).append(u)
    return list(groups.values())


def _pairs(clusters: List[List[str]]) -> set:
    return {tuple(sorted(p)) for g in clusters for p in itertools.combinations(g, 2)}


def _line(a: Dict[str, Any]) -> str:
    return a.get("what_happened") or a.get("title") or ""


def story(cap_usd: float, *, luna_fresh: bool = False, tag: str = "") -> Dict[str, Any]:
    meter = usage.Meter()
    out: Dict[str, Any] = {"run_date": RUN_DATE.isoformat(), "countries": {}, "pairs": []}
    for iso2 in TEST_SET:
        man, items = _relevant(iso2, RUN_DATE)
        name = ai_constants_name(iso2)
        urls = [a["url"] for a in items]
        stored = (man.get("same_story") or {}).get("articles") or []
        pre = {e["url"]: e["same_story_as"] for e in stored if e.get("pass") != "post_selection"}
        post = {e["url"]: e["same_story_as"] for e in stored if e.get("pass") == "post_selection"}
        if luna_fresh:
            got = relevance.story_clusters(items, name, spec=relevance.STORY_SPEC, meter=meter, line_of=_line)
            luna_cl = [[urls[i] for i in g] for g in got["clusters"]]
            luna_pre_cl = luna_cl
        else:
            luna_pre_cl = _clusters_from_links(urls, pre)
            luna_cl = _clusters_from_links(urls, {**pre, **post})
        mini = relevance.story_clusters(items, name, spec=MINI_SPEC, meter=meter, line_of=_line)
        meter.check(cap_usd)
        mini_cl = [[urls[i] for i in g] for g in mini["clusters"]]
        lp, mp = _pairs(luna_cl), _pairs(mini_cl)
        only = sorted(lp - mp)
        by = {a["url"]: a for a in items}
        out["countries"][iso2] = {
            "relevant": len(items), "luna_stories_pre_selection": len(luna_pre_cl),
            "luna_stories_with_post": len(luna_cl), "mini_stories": len(mini_cl),
            "mini_method": mini["method"], "mini_problem": mini["problem"],
            "luna_pairs": len(lp), "mini_pairs": len(mp), "luna_only_pairs": len(only),
            "mini_only_pairs": len(mp - lp)}
        for a, b in only:
            out["pairs"].append({"iso2": iso2, "a": {k: by[a][k] for k in ("url", "title", "what_happened")},
                                 "b": {k: by[b][k] for k in ("url", "title", "what_happened")},
                                 "luna_post_selection": a in post or b in post})
        print(f"{iso2}: relevant {len(items)}, luna stories {len(luna_pre_cl)} (+post {len(luna_cl)}), "
              f"mini {len(mini_cl)} [{mini['method']}], luna-only pairs {len(only)}")
    out["spend_usd"] = round(meter.spend_usd, 4)
    _write(OUT_DIR / f"story_pairs{tag}.json", out)
    print(meter.summary())
    return out


def _iso(v: Any) -> Optional[str]:
    """Dates as the fetcher writes them (ISO, Z), so stored and fresh candidates sort together."""
    if v is None:
        return None
    if isinstance(v, (dt.datetime, dt.date)):
        return v.isoformat().replace("+00:00", "Z")
    return str(v)


def _stored_candidates(iso2: str, run_date: dt.date) -> List[Dict[str, Any]]:
    """The 11-29 candidate pool as fetched, rebuilt from the census and the
    article table (as `replay._replay_gate` does)."""
    from backend.data_upsert import store
    labels = store.read_snapshot(iso2, run_date)["manifest"]["census"]["articles"]["gate_labels"]
    rows = store.read_articles(g.get("url") for g in labels)
    items = []
    for g in labels:
        a = rows.get(g.get("url")) or {}
        items.append({"publisher_link": g["url"], "link": g["url"], "title": a.get("title") or "",
                      "source": a.get("publisher") or "", "text": a.get("body") or "",
                      "snippet": a.get("abstract") or "", "themes": list(g.get("themes") or []),
                      "published": _iso(a.get("published_at")),
                      "page_published_at": _iso(a.get("page_published_at") or a.get("published_at"))})
    return items


def thin_pool(iso2: str, cap_usd: float) -> Dict[str, Any]:
    """What the thin-pool rule would have done on 11-29: the stored candidates
    selected again, then (if under the line) results 11-20 fetched now, the
    new candidates gated, and selection run again. Nothing reaches
    risk_snapshot or run_ledger; gate and digest verdicts go to their caches."""
    from backend.util import pipeline
    meter = usage.Meter()
    name = ai_constants_name(iso2)
    cands = _stored_candidates(iso2, RUN_DATE)
    labels = relevance.classify(cands, name, iso2, meter=meter)
    first_gate_calls = meter.calls
    stories = relevance.dedupe_stories(cands, labels, name, iso2, meter=meter)
    gate = relevance.select(cands, labels, iso2, same_story_as=stories["same_story_as"])
    settled = pipeline.settle_selection(gate, country_name=name, iso2=iso2, run_meter=meter)
    meter.check(cap_usd)
    out: Dict[str, Any] = {"iso2": iso2, "run_date": RUN_DATE.isoformat(),
                           "replayed_first": {"candidates": len(cands), "gate_calls": first_gate_calls,
                                              "stories": stories["counts"]["stories"],
                                              "selected": settled["selection"]["selected"]},
                           "stored_selected": 10 if iso2 == "TW" else None}
    if settled["selection"]["selected"] < pipeline.THIN_POOL_MIN:
        more = pipeline.thin_pool_extra(name, iso2, cands, labels, meter)
        stories2 = relevance.dedupe_stories(more["candidates"], more["labels"], name, iso2, meter=meter)
        gate2 = relevance.select(more["candidates"], more["labels"], iso2, same_story_as=stories2["same_story_as"])
        settled2 = pipeline.settle_selection(gate2, country_name=name, iso2=iso2, run_meter=meter)
        out["thin_pool"] = {**more["report"], "stories_after": stories2["counts"]["stories"],
                            "relevant_after": stories2["counts"]["eligible"],
                            "final_selected": settled2["selection"]["selected"],
                            "selection_after": {k: v for k, v in settled2["selection"].items()
                                                if not k.endswith("_articles")}}
    out["spend_usd"] = round(meter.spend_usd, 4)
    out["meter"] = meter.summary()
    _write(OUT_DIR / f"thin_pool_{iso2}.json", out)
    print(json.dumps({k: v for k, v in out.items() if k != "meter"}, indent=1, default=str))
    return out


def calendar_check() -> Dict[str, Any]:
    """3a and 3e on today's (2026-11-29) FMP fetch, held in memory: the US top
    five under the question map, and the outlook calendar block for PT and KW
    with the Low fallback. Writes nothing to the database."""
    from backend.data_fetching import fmp_calendar_fetch
    from backend.data_upsert import data_push, store
    from backend.llm import outlook, watch
    events = fmp_calendar_fetch.fetch_economic_calendar()
    for ev in events:
        ev["event_id"] = data_push._event_id(ev["event_time"], ev["country_code"], ev["event"])
    out: Dict[str, Any] = {"fetched": len(events), "by_importance": {}}
    for ev in events:
        out["by_importance"][ev["importance"]] = out["by_importance"].get(ev["importance"], 0) + 1

    real_read = store.read_calendar_events

    def fake_read(code, *, start, end, importance=("h", "m"), created_before=None):
        s, e = dt.date.fromisoformat(str(start)[:10]), dt.date.fromisoformat(str(end)[:10])
        return [ev for ev in events if ev["country_code"] == code and ev["importance"] in importance
                and s <= ev["event_time"].date() <= e]
    store.read_calendar_events = fake_read
    try:
        # 3a: US. Open items as stored, with the question map applied as the
        # upsert's COALESCE would, plus this fetch's ingested calendar rows.
        rows, status = outlook._calendar_rows("US", RUN_DATE)
        open_items = store.read_watch_items("US", status="open")
        for i in open_items:
            if i["kind"] == "calendar" and not i.get("question"):
                from backend.util import constants
                i["question"] = constants.calendar_question(i.get("title_masked") or i["title"])
        ingested = watch.ingest("US", RUN_DATE, calendar_rows=rows)
        by_id = {i["item_id"]: i for i in open_items}
        for r in ingested:
            if r["item_id"] in by_id:
                old = by_id[r["item_id"]]
                old["source"] = r["source"]
                old["question"] = old.get("question") or r.get("question")
            else:
                by_id[r["item_id"]] = r
        items = list(by_id.values())
        for i in items:
            i["importance"] = watch.importance(i, RUN_DATE)
        top = watch.top_items(items)
        cal = sorted([i for i in items if i["kind"] == "calendar"], key=lambda i: -i["importance"])
        out["US"] = {
            "calendar_status": status, "calendar_rows": len(rows),
            "top_five": [{"kind": i["kind"], "title": i["title"], "question": i.get("question"),
                          "due": str(i.get("due_date")), "importance": i["importance"],
                          "impact": (i.get("source") or {}).get("importance")} for i in top],
            "best_calendar": [{"title": i["title"], "question": i.get("question"), "due": str(i.get("due_date")),
                               "impact": (i.get("source") or {}).get("importance"), "importance": i["importance"]}
                              for i in cal[:12]],
        }
        # 3e: PT and KW (and HK, TW for the record).
        for iso2 in ("PT", "KW", "HK", "TW"):
            rows, status = outlook._calendar_rows(iso2, RUN_DATE)
            block = outlook._block_dated({}, [], rows, status, RUN_DATE)
            out[iso2] = {"calendar_status": status,
                         "calendar_next_90_days": block["calendar_next_90_days"],
                         "watch_rows_from_calendar": len(watch.ingest(iso2, RUN_DATE, calendar_rows=rows))}
    finally:
        store.read_calendar_events = real_read
    _write(OUT_DIR / "calendar_check.json", out)
    print(json.dumps({k: v for k, v in out.items()}, indent=1, default=str)[:6000])
    return out


def ai_constants_name(iso2: str) -> str:
    from backend.util import constants
    return next(c["name"] for c in constants.COUNTRY_ROSTER if c["iso2"] == iso2)


@measurement_entry("step7a")
def main(argv: Optional[Sequence[str]] = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("twins")
    p.add_argument("--merges", type=int, default=3)
    p.add_argument("--cap-usd", type=float, default=2.0)
    p.add_argument("--project-only", action="store_true")
    sub.add_parser("twins-compare")
    p = sub.add_parser("story")
    p.add_argument("--cap-usd", type=float, default=0.5)
    p.add_argument("--luna-fresh", action="store_true", help="re-ask Luna instead of reading the manifest")
    p.add_argument("--tag", default="")
    p = sub.add_parser("thin-pool")
    p.add_argument("--country", default="TW")
    p.add_argument("--cap-usd", type=float, default=0.5)
    sub.add_parser("calendar")
    args = ap.parse_args(argv)
    if args.cmd == "calendar":
        calendar_check()
    if args.cmd == "thin-pool":
        thin_pool(args.country.upper(), args.cap_usd)
    if args.cmd == "twins":
        twins(args.merges, args.cap_usd, args.project_only)
    elif args.cmd == "twins-compare":
        twins_compare()
    elif args.cmd == "story":
        story(args.cap_usd, luna_fresh=args.luna_fresh, tag=args.tag)


if __name__ == "__main__":
    main()

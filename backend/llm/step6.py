"""Step 6, Part 1: one smoke call per production role on gpt-6-luna.

Each role is called through its production function with its real strict
schema. The client is wrapped so that every call is first attempted with
`temperature=0` and `seed=42` regardless of what the spec would send; if the
API refuses one of them, the refusal is recorded and the call is retried
without it. What is recorded per role: the parameters accepted and refused,
whether the answer decoded and validated, the `usage` block (input, output,
reasoning, cached), the API's reported `model` and `system_fingerprint`, and
the seconds. A role that cannot produce schema-valid output at its effort is
retried once at the other effort (`none` <-> `low`).

    RISK_DB_TARGET=dev python -m backend.llm.step6 smoke
"""
from __future__ import annotations

import datetime as dt
import json
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

os.environ.setdefault("RISK_DB_TARGET", "dev")

from backend.util import env  # noqa: E402
env.load()

from langchain_openai import ChatOpenAI  # noqa: E402

from backend.llm import constants as ai_constants  # noqa: E402
from backend.llm import langchain_llm  # noqa: E402
from backend.util import usage  # noqa: E402
from backend.util.db import measurement_entry  # noqa: E402

OUT_DIR = Path(__file__).resolve().parents[1] / "measurements" / "step6"
OUT = OUT_DIR / "smoke.json"
STEP5E = Path(__file__).resolve().parents[1] / "measurements" / "step5e"

#: What the wrapper forces onto every attempt, and what it has learned to drop.
FORCE: Dict[str, Any] = {}
LOG: List[Dict[str, Any]] = []


class ProbingChat(ChatOpenAI):
    """A ChatOpenAI that records its request and the provider's answer."""

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):  # type: ignore[override]
        t0 = time.time()
        try:
            out = super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)
        except Exception as exc:
            LOG.append({"error": str(exc)[:500], "seconds": round(time.time() - t0, 1),
                        "sent": {"temperature": self.temperature, "seed": self.seed,
                                 "reasoning_effort": self.reasoning_effort, "max_tokens": self.max_tokens}})
            raise
        gen = out.generations[0]
        msg = gen.message
        LOG.append({
            "seconds": round(time.time() - t0, 1),
            "sent": {"temperature": self.temperature, "seed": self.seed,
                     "reasoning_effort": self.reasoning_effort, "max_tokens": self.max_tokens},
            "usage_metadata": getattr(msg, "usage_metadata", None),
            "token_usage": (out.llm_output or {}).get("token_usage"),
            "response_model": (out.llm_output or {}).get("model_name"),
            "system_fingerprint": (out.llm_output or {}).get("system_fingerprint"),
            "finish_reason": (gen.generation_info or {}).get("finish_reason"),
        })
        return out


def _patched_init(**kw):
    kw = dict(kw)
    for k, v in FORCE.items():
        if v is None:
            kw.pop(k, None)
        else:
            kw[k] = v
    return ProbingChat(**kw)


def _install_probe() -> None:
    """Route every production client through the recording wrapper (smoke only)."""
    langchain_llm.ChatOpenAI = _patched_init  # every production client is built through make_client


# --------------------------------------------------------------------------
# One call per role, through the production function
# --------------------------------------------------------------------------

def _payload(iso2: str = "KW") -> Dict[str, Any]:
    return json.loads((STEP5E / f"payload_{iso2}.json").read_text(encoding="utf-8"))


def _articles_from_db(n: int = 2) -> List[Dict[str, Any]]:
    from backend.util import db
    conn = db.connect()
    try:
        with conn.cursor() as cur:
            cur.execute("""SELECT url, title, publisher, body, abstract, published_at FROM article
                            WHERE body IS NOT NULL AND length(body) BETWEEN 2500 AND 6000
                            ORDER BY published_at DESC NULLS LAST LIMIT %s""", (n,))
            rows = cur.fetchall()
    finally:
        conn.rollback(); conn.close()
    return [{"publisher_link": r[0], "link": r[0], "title": r[1], "source": r[2], "text": r[3],
             "snippet": r[4] or "", "page_published_at": r[5]} for r in rows]


def role_scorer(spec, meter):
    frozen = _payload("KW")
    payload = frozen["payload"]
    ids = [a["id"] for a in payload["articles"]]
    got = langchain_llm.score_country(iso2="KW", payload=payload, article_ids=ids, spec=spec, meter=meter,
                                      run_date=dt.date.fromisoformat(frozen["run_date"]), masked=True,
                                      country_label=ai_constants.MASKED_COUNTRY_LABEL)
    ok = got["failed"] is None and got["answer"] is not None
    return ok, {"failed": got["failed"], "violations": len(got["violations"]),
                "events": len((got["answer"] or {}).get("scheduled_events") or []),
                "counts": got["counts"]}


def role_outlook(spec, meter):
    from backend.llm import outlook, outlook_validate
    run_date = dt.date(2026, 11, 10)
    assembled = outlook.assemble_outlook_payload("KW", run_date)
    res = langchain_llm.structured_call(
        system=outlook._system_prompt(run_date, assembled["noise"], outlook.PRODUCTION_VARIANT),
        user=assembled["serialized"], schema=ai_constants.build_outlook_schema(assembled["open_item_ids"]),
        spec=spec, meter=meter, max_tokens=langchain_llm.max_tokens_for("outlook"))
    if res["failed"]:
        return False, {"failed": res["failed"]}
    checked = outlook_validate.validate_outlook(res["parsed"], run_date=run_date,
                                                open_item_ids=assembled["open_item_ids"],
                                                article_ids=assembled["article_ids"], iso2="KW")
    return checked["answer"] is not None, {"violations": len(checked["violations"])}


def role_gate(spec, meter):
    from backend.llm import relevance
    arts = _articles_from_db(1)
    got = relevance.classify(arts, "Kuwait", "KW", spec=spec, meter=meter, use_cache=False)
    v = next(iter(got.values()), None)
    return bool(v), {"label": (v or {}).get("label")}


def role_story(spec, meter):
    from backend.llm import relevance
    items = [{"what_happened": "The central bank held its policy rate at 4%.", "title": "Rates held"},
             {"what_happened": "Policy rate left unchanged at 4 percent by the central bank.", "title": "CB holds"},
             {"what_happened": "Parliament passed the budget for next year.", "title": "Budget passed"}]
    got = relevance.story_clusters(items, "Kuwait", spec=spec, meter=meter)
    return got["method"] == "llm" and not got["problem"], {"clusters": got["clusters"], "problem": got["problem"]}


def role_digest(spec, meter):
    from backend.llm import digest_engine
    arts = _articles_from_db(1)
    got = digest_engine.digest_text(arts[0]["text"], spec=spec, meter=meter)
    return got is not None, {"body_quality": (got or {}).get("body_quality"),
                             "chars": len((got or {}).get("what_happened") or "")}


def role_masked_digest(spec, meter):
    from backend.llm import mask_engine
    arts = _articles_from_db(1)
    got = mask_engine.masked_digest_articles(arts, iso2="KW", country_name="Kuwait", spec=spec,
                                             meter=meter, use_cache=False)
    return got["counts"]["generated"] == 1 and got["counts"]["failed"] == 0, {"counts": got["counts"]}


def role_rewrite(spec, meter):
    from backend.llm import mask_engine
    arts = _articles_from_db(1)
    got = mask_engine.rewrite_full_texts(arts, iso2="KW", country_name="Kuwait", spec=spec,
                                         meter=meter, use_cache=False)
    return got["counts"]["generated"] == 1 and got["counts"]["failed"] == 0, {"counts": got["counts"]}


def role_calendar_ranker(spec, meter):
    from backend.llm import calendar_ranker
    base = dt.datetime(2026, 12, 1, 13, 30, tzinfo=dt.timezone.utc)
    events = [{"_rank_id": f"e{i}", "event_time": base + dt.timedelta(days=i), "country_name": c,
               "event": ev, "importance": imp}
              for i, (c, ev, imp) in enumerate([("United States", "Nonfarm Payrolls", "High"),
                                                ("Japan", "Tankan Large Manufacturers Index", "Medium"),
                                                ("Germany", "Factory Orders MoM", "Medium"),
                                                ("United States", "Fed Governor speech", "Medium")])]
    got = calendar_ranker.rank_calendar_events(events, spec=spec, meter=meter)
    return len(got) == len(events), {"ranked": len(got)}


def role_alert_ranker(spec, meter):
    from backend.llm import alerts_ranker
    arts = _articles_from_db(2)
    pool = [{"_rank_id": f"a{i}", "country_name": "Kuwait", "source": a["source"], "published_at": a["page_published_at"],
             "title": a["title"], "summary": a["snippet"] or a["text"][:300], "url": a["link"], "country_iso2": "KW"}
            for i, a in enumerate(arts)]
    got = alerts_ranker.rank_global_alerts(pool, top_n=2, spec=spec, meter=meter)
    return len(got) >= 1, {"ranked": len(got)}


def role_probe(spec, meter):
    frozen = _payload("KW")
    res = langchain_llm.structured_call(system=ai_constants.PROBE_PROMPT,
                                        user=langchain_llm.sent_bytes(frozen["payload"]),
                                        schema=ai_constants.PROBE_SCHEMA, spec=spec, meter=meter,
                                        max_tokens=langchain_llm.max_tokens_for("probe"))
    return res["failed"] is None and res["parsed"] is not None, {"failed": res["failed"]}


ROLES = {"scorer": role_scorer, "outlook": role_outlook, "gate": role_gate, "story": role_story,
         "digest": role_digest, "masked_digest": role_masked_digest, "rewrite": role_rewrite,
         "calendar_ranker": role_calendar_ranker, "alert_ranker": role_alert_ranker, "probe": role_probe}


def _attempt(role: str, spec, meter) -> Dict[str, Any]:
    """Call once forcing temperature 0 and seed 42; drop what the API refuses, once each."""
    FORCE.clear()
    FORCE.update({"temperature": 0.0, "seed": 42})
    refused: List[str] = []
    for _ in range(3):
        LOG.clear()
        try:
            ok, detail = ROLES[role](spec, meter)
        except Exception as exc:  # a role function that raises is a failed smoke
            ok, detail = False, {"raised": str(exc)[:300]}
        errors = [e["error"] for e in LOG if "error" in e]
        bad = None
        for err in errors:
            low = err.lower()
            for p in ("temperature", "seed"):
                if p in low and ("unsupported" in low or "not supported" in low or "only the default" in low
                                 or "does not support" in low):
                    bad = p
        if bad and bad not in refused:
            refused.append(bad)
            FORCE[bad] = None
            continue
        calls = [e for e in LOG if "error" not in e]
        return {"ok": ok, "detail": detail, "refused": refused,
                "accepted": [p for p in ("temperature", "seed") if p not in refused],
                "errors": errors[:3], "calls": calls}
    return {"ok": False, "detail": {"reason": "kept refusing"}, "refused": refused, "calls": [], "errors": []}


def smoke() -> None:
    _install_probe()
    meter = usage.Meter()
    out: Dict[str, Any] = {"at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                           "libraries": langchain_llm.library_versions(), "roles": {}}
    for role in ROLES:
        spec = langchain_llm.spec_for(role)
        rec = {"effort": spec.reasoning_effort, **_attempt(role, spec, meter)}
        if not rec["ok"]:
            other = "low" if spec.reasoning_effort == "none" else "none"
            rec["retry_at_other_effort"] = {"effort": other, **_attempt(role, spec.with_effort(other), meter)}
        out["roles"][role] = rec
        u = [c.get("usage_metadata") or {} for c in rec["calls"]]
        print(f"{role:16s} effort={spec.reasoning_effort:4s} ok={rec['ok']} refused={rec['refused']} "
              f"calls={len(rec['calls'])} out={[x.get('output_tokens') for x in u]} "
              f"reasoning={[(x.get('output_token_details') or {}).get('reasoning') for x in u]} "
              f"model={[c.get('response_model') for c in rec['calls']][:1]} "
              f"fp={[c.get('system_fingerprint') for c in rec['calls']][:1]}")
    out["meter"] = {"spend_usd": round(meter.spend_usd, 4), "calls": meter.calls,
                    "unmetered": meter.unmetered_calls}
    OUT.write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    print(f"spend ${meter.spend_usd:.4f}; wrote {OUT}")


# --------------------------------------------------------------------------
# 2d: the outlook on the stored payloads, measured, never written
# --------------------------------------------------------------------------

OUTLOOK_WEEKS = (dt.date(2026, 9, 25), dt.date(2026, 11, 7), dt.date(2026, 11, 9))


def _calendar_ids(payload: Dict[str, Any]) -> set:
    d = payload.get("dated_items") or {}
    ids = {c.get("event_id") for c in d.get("calendar_next_90_days") or [] if c.get("event_id")}
    ids |= {i.get("item_id") for i in d.get("open_watch_items") or [] if i.get("kind") == "calendar"}
    return {i for i in ids if i}


def _not_calendar_class(v: Dict[str, Any], cal: set) -> bool:
    """Drop the calendar-speech class fixed on 2026-11-09 (e499e48): an
    unaddressed calendar item counted as a violation."""
    text = f"{v.get('field')} {v.get('problem')} {v.get('raw')}"
    return not (("unaddressed" in text or "not addressed" in text) and any(c in text for c in cal))


def outlook_measure() -> None:
    from collections import Counter
    from backend.data_upsert import store
    from backend.llm import outlook, outlook_validate
    meter = usage.Meter()
    spec = langchain_llm.spec_for("outlook")
    rows: List[Dict[str, Any]] = []
    for when in OUTLOOK_WEEKS:
        for iso2 in ("US", "PT", "KW", "HK", "TW"):
            stored = store.read_outlook(iso2, when)
            if not stored:
                continue
            m = stored["manifest"] or {}
            payload = m["payload"]
            cal = _calendar_ids(payload)
            open_ids = [i["item_id"] for i in (payload.get("dated_items") or {}).get("open_watch_items") or []
                        if i.get("kind") != "calendar"]
            art_ids = [a.get("id") for a in (payload.get("reading") or {}).get("articles") or [] if a.get("id")]
            t0 = time.time()
            res = langchain_llm.structured_call(
                system=outlook._system_prompt(when, m.get("noise_floor") or {}, m.get("variant") or "memo"),
                user=outlook._serialize(payload), schema=ai_constants.build_outlook_schema(open_ids),
                spec=spec, meter=meter, max_tokens=langchain_llm.max_tokens_for("outlook"))
            secs = round(time.time() - t0, 1)
            if res["failed"]:
                rows.append({"iso2": iso2, "run_date": when.isoformat(), "failed": res["failed"]})
                print(f"[2d] {iso2} {when}: FAILED {res['failed'][:120]}")
                continue
            checked = outlook_validate.validate_outlook(res["parsed"], run_date=when, open_item_ids=open_ids,
                                                        article_ids=art_ids, iso2=iso2)
            ans = checked["answer"] or {}
            old_v = [v for v in m.get("violations") or [] if _not_calendar_class(v, cal)]
            row = {
                "iso2": iso2, "run_date": when.isoformat(), "seconds": secs, "meta": res["meta"],
                "gpt4o": {"violations_by_type": dict(Counter(v["problem"].split(":")[0][:60] for v in old_v)),
                          "violations": len(old_v),
                          "4w": stored["horizon_4w"], "12w": stored["horizon_12w"],
                          "confidence": stored.get("confidence"), "headed_text": stored.get("headed_text")},
                "luna": {"violations_by_type": dict(Counter(v["problem"].split(":")[0][:60]
                                                            for v in checked["violations"])),
                         "violations": len(checked["violations"]), "counts": checked["counts"],
                         "4w": ans.get("horizon_4w"), "12w": ans.get("horizon_12w"),
                         "confidence": ans.get("confidence"), "headed_text": ans.get("headed_text")},
            }
            rows.append(row)
            g, l = row["gpt4o"], row["luna"]
            print(f"[2d] {iso2} {when}: 4w {g['4w']['direction']} {g['4w']['score_low']}-{g['4w']['score_high']} | "
                  f"luna {l['4w']['direction']} {l['4w']['score_low']}-{l['4w']['score_high']}; 12w "
                  f"{g['12w']['direction']} {g['12w']['score_low']}-{g['12w']['score_high']} | luna "
                  f"{l['12w']['direction']} {l['12w']['score_low']}-{l['12w']['score_high']}; violations "
                  f"{g['violations']} vs {l['violations']}; {secs}s")
    out = {"spec": spec.params(), "rows": rows, "spend_usd": round(meter.spend_usd, 4),
           "tokens": {"input": meter.input_tokens, "output": meter.output_tokens,
                      "reasoning": meter.reasoning_tokens}}
    path = OUT_DIR / "outlook.json"
    path.write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    print(f"[2d] spend ${meter.spend_usd:.4f}; wrote {path}")


COMMANDS = {"smoke": smoke, "outlook": outlook_measure}


@measurement_entry("step6")
def main(argv: Optional[Sequence[str]] = None) -> None:
    import sys
    argv = sys.argv[1:] if argv is None else list(argv)
    COMMANDS[argv[0] if argv else "smoke"]()


if __name__ == "__main__":
    main()

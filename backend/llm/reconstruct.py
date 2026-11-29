"""
Rebuild a scored week from its manifest alone, and see whether it still holds.

This is the test the record exists to pass. A score is worth keeping only if
someone can come back later and establish what it was made from — which
articles, which numbers, which versions — without the run that produced it still
being around. If the manifest cannot be turned back into the payload, the row is
a number with a story attached rather than evidence.

The rule the check enforces: **everything comes from the manifest and the
tables**. Nothing is re-fetched, nothing is recomputed from today's registry,
and no value is taken from the run. Where the manifest says an article was read
with a body, a body with that content hash must be in `article`; where it names
an indicator at a period and an
`as_of`, that exact row must be in `indicator_series`.

    python -m backend.llm.reconstruct --country PT
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
from typing import Any, Dict, List, Optional, Tuple

from backend.data_fetching import structural_facts
from backend.data_upsert import data_push, store
from backend.llm import constants as ai_constants, digest_engine, langchain_llm, mask_engine, relevance
from backend.llm import payload as payload_builder
from backend.llm.payload import count_tokens
from backend.news_fetching import core
from backend.util import constants, db, gazetteer
from backend.util.hashing import content_hash

__all__ = ["reconstruct", "rebuild_payload", "report"]


def _check(name: str, ok: bool, detail: str = "") -> Dict[str, Any]:
    return {"check": name, "ok": bool(ok), "detail": detail}


def reconstruct(iso2: str, run_date: dt.date) -> Dict[str, Any]:
    """Rebuild one country's payload from its stored manifest.

    Returns:
        ``{"checks": [...], "ok": bool, "rebuilt": {...}}``.
    """
    snapshot = store.read_snapshot(iso2, run_date)
    if not snapshot:
        return {"ok": False, "checks": [_check("snapshot exists", False,
                                               f"no row for {iso2} {run_date}")],
                "rebuilt": {}}

    manifest = snapshot.get("manifest") or {}
    census = manifest.get("census") or {}
    checks: List[Dict[str, Any]] = [_check("snapshot exists", True)]

    checks.append(_check(
        "manifest present and non-empty",
        bool(manifest), f"{len(manifest)} top-level keys"
    ))

    # --- the articles ------------------------------------------------------
    # The manifest is the record of what was read: each entry names the hash
    # of the body the model saw and how it was read. The article table is only
    # asked whether that text still exists. It is not asked which country the
    # story belongs to, or how it was read, because neither is a fact about
    # the article.
    selected = manifest.get("selected") or []
    unhashed = [s.get("url") for s in selected
                if s.get("body_status") != "title-only" and not s.get("content_sha256")]
    checks.append(_check(
        "every article read with a body names its hash",
        not unhashed,
        f"{len(unhashed)} without one" + (f"; {unhashed[:3]}" if unhashed else ""),
    ))

    bodies = store.read_articles_by_hash(s.get("content_sha256") for s in selected)
    needs_body = [s for s in selected if s.get("body_status") != "title-only"]
    missing = [s.get("url") for s in needs_body
               if not (bodies.get(s.get("content_sha256") or "") or {}).get("body")]
    checks.append(_check(
        "a stored body exists for every article the manifest says was read",
        not missing,
        f"{len(needs_body) - len(missing)}/{len(needs_body)} found "
        f"({len(selected) - len(needs_body)} title-only)"
        + (f"; missing {missing[:3]}" if missing else ""),
    ))
    by_url = store.read_articles(s.get("url") for s in selected)

    # --- the indicators ----------------------------------------------------
    wanted = manifest.get("indicators") or []
    series = store.read_indicator_series(iso2)
    have = {(r["indicator_code"], r["as_of"].isoformat()) for r in series}
    absent = [
        f"{w['code']}@{w['as_of']}" for w in wanted
        if (w["code"], str(w["as_of"])[:10]) not in have
    ]
    checks.append(_check(
        "every manifest indicator is in `indicator_series` at its own vintage",
        not absent,
        f"{len(wanted) - len(absent)}/{len(wanted)} found"
        + (f"; missing {absent[:3]}" if absent else ""),
    ))

    # --- the versions ------------------------------------------------------
    checks.append(_check(
        "prompt hash recorded",
        bool(snapshot.get("prompt_version")),
        str(snapshot.get("prompt_version"))[:16],
    ))
    checks.append(_check(
        "prompt hash still matches the prompt in the tree",
        snapshot.get("prompt_version") == ai_constants.PROMPT_VERSION,
        "unchanged since the run" if snapshot.get("prompt_version") ==
        ai_constants.PROMPT_VERSION else
        "THE PROMPT HAS CHANGED — this week is a step in the series",
    ))
    for field in ("scoring_model", "digest_model", "gate_model", "git_sha",
                  "payload_fingerprint", "seed", "payload_tokens"):
        checks.append(_check(f"{field} recorded", snapshot.get(field) is not None,
                            str(snapshot.get(field))[:40]))

    # --- does the reconstruction agree with the census? --------------------
    c_articles = census.get("articles") or {}
    c_indicators = census.get("indicators") or {}
    checks.append(_check(
        "manifest article count matches the census",
        len(selected) == (c_articles.get("selected") or 0),
        f"manifest {len(selected)} vs census {c_articles.get('selected')}",
    ))
    resolved_total = sum((c_indicators.get("resolved_by_ledger") or {}).values())
    checks.append(_check(
        "manifest indicator count matches the census",
        len(wanted) == resolved_total,
        f"manifest {len(wanted)} vs census {resolved_total}",
    ))
    checks.append(_check(
        "coverage column matches the census",
        snapshot.get("evidence_coverage") == census.get("evidence_coverage"),
        f"column {snapshot.get('evidence_coverage')} vs census "
        f"{census.get('evidence_coverage')}",
    ))
    checks.append(_check(
        "rejected articles kept with labels and reasons",
        all(r.get("label") and r.get("reason") for r in (manifest.get("rejected") or [])),
        f"{len(manifest.get('rejected') or [])} rejections recorded",
    ))

    # --- can the scorer's input itself be put back together? ---------------
    if (manifest.get("scoring") or {}).get("questions"):
        built = rebuild_payload(iso2, run_date, snapshot=snapshot)
        checks += built["checks"]
    else:
        checks.append(_check("payload rebuilt", False, "an older instrument: no manifest.scoring"))

    rebuilt = {
        "country": iso2,
        "run_date": str(run_date),
        "articles": [
            {"id": s.get("id"), "title": by_url.get(s.get("url"), {}).get("title"),
             "publisher": by_url.get(s.get("url"), {}).get("publisher"),
             "content_sha256": s.get("content_sha256"),
             "body_status": s.get("body_status")}
            for s in selected
        ],
        "indicators": wanted,
        "versions": {
            f: snapshot.get(f) for f in
            ("prompt_version", "scoring_model", "digest_model", "gate_model",
             "git_sha", "seed", "payload_tokens", "payload_fingerprint")
        },
    }
    return {"ok": all(c["ok"] for c in checks), "checks": checks, "rebuilt": rebuilt}


def _fingerprint_from_manifest(manifest: Dict[str, Any]) -> str:
    """`payload_health.payload_fingerprint` recomputed from the manifest alone."""
    parts = [f"{i['code']}@{i['period']}~{str(i['as_of'])[:10]}" for i in manifest.get("indicators") or []]
    parts.append("|")
    parts += [s.get("url") or "" for s in manifest.get("selected") or []]
    return content_hash("\n".join(parts))


def rebuild_payload(iso2: str, run_date: dt.date, *, snapshot: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The payload a stored week sent to the scorer, from the record alone.

    A row stamped with `scorer_input_sha256` gives back the exact bytes (kind
    `scorer_input` in `llm_artifact`). An older row is rebuilt the way the run
    built it: the selected articles in manifest order, their bodies by hash,
    the digests, masked digests and rewrites at the versions the census
    stamped, the coverage counts from the census, today's structural facts.
    A masked digest or text the cache does not hold is redacted by code, as
    the run would have done. The rebuilt bytes are checked against the stamps
    the row carries (fingerprint, token count, leaks) and reported as such,
    never claimed to be what was sent.

    Returns:
        ``{"ok", "source": "stored" | "rebuilt", "payload", "mode",
        "country_label", "article_ids", "sent_sha256", "checks", "versions"}``.
        `payload` is None when the rebuild failed.
    """
    snapshot = snapshot or store.read_snapshot(iso2, run_date)
    if not snapshot:
        return {"ok": False, "payload": None, "checks": [_check("snapshot exists", False)]}
    manifest = snapshot.get("manifest") or {}
    census = manifest.get("census") or {}
    versions = census.get("versions") or {}
    mode = versions.get("scorer_input") or "named"
    name = constants.COUNTRY_NAME_BY_ISO2.get(iso2, iso2)
    label = ai_constants.MASKED_COUNTRY_LABEL if mode == "masked" else name
    checks: List[Dict[str, Any]] = []

    sha = snapshot.get("scorer_input_sha256")
    if sha:
        stored = store.read_artifacts([sha], kind="scorer_input", version=snapshot.get("prompt_version") or "",
                                      mode=mode, country_iso2=iso2)
        if sha in stored:
            sent = stored[sha]["sent"]
            assert langchain_llm.sent_sha256(sent) == sha, "the stored scorer input does not match its hash"
            payload = json.loads(sent)
            checks.append(_check("scorer input stored byte for byte", True, sha[:16]))
            return {"ok": True, "source": "stored", "payload": payload, "mode": mode, "country_label": label,
                    "article_ids": [a["id"] for a in payload["articles"]], "sent_sha256": sha,
                    "checks": checks, "versions": versions}
        checks.append(_check("scorer input stored byte for byte", False, f"stamped {sha[:16]} but no artifact; rebuilding"))

    selected = manifest.get("selected") or []
    labels = {g.get("url"): g for g in (census.get("articles") or {}).get("gate_labels") or []}
    by_hash = store.read_articles_by_hash(s.get("content_sha256") for s in selected)
    by_url = store.read_articles(s.get("url") for s in selected)
    hashes = [s["content_sha256"] for s in selected if s.get("content_sha256")]
    # The digests were cached under `*_cache_version` from 2026-11-09 (the
    # version hashes the model); before that under the prompt version.
    digests = store.read_artifacts(hashes, kind="digest", version=versions.get("digest_cache_version")
                                   or versions.get("digest_prompt_version") or "", mode="named")
    masked_digests: Dict[str, Any] = {}
    rewrites: Dict[str, Any] = {}
    if mode == "masked":
        cap = digest_engine.BODY_CAP_CHARS
        keys = {}
        for s in selected:
            row = by_hash.get(s.get("content_sha256") or "") or {}
            if row.get("body"):
                # The title as the run read it, where the manifest kept it
                # (from 2026-11-28); the article row's may have been rewritten.
                title = s.get("title") if s.get("title") is not None else row.get("title")
                keys[s["url"]] = mask_engine._masked_key((title or "").strip(), row["body"][:cap])
        masked_digests = {u: d for u, k in keys.items() for h, d in store.read_artifacts(
            [k], kind="digest", version=versions.get("masked_digest_cache_version")
            or versions.get("masked_digest_prompt_version") or "",
            mode="masked", country_iso2=iso2).items()}
        rewrites = store.read_artifacts(hashes, kind="rewrite", version=versions.get("rewrite_cache_version")
                                        or versions.get("rewrite_prompt_version") or "",
                                        mode="masked", country_iso2=iso2)

    articles, fallback_digests, fallback_texts, missing_digests = [], 0, 0, 0
    for s in selected:
        row = by_hash.get(s.get("content_sha256") or "") or by_url.get(s.get("url")) or {}
        body = (row.get("body") or "")[:digest_engine.BODY_CAP_CHARS]
        g = labels.get(s.get("url")) or {}
        a: Dict[str, Any] = {
            "publisher_link": s.get("url"), "source": row.get("publisher"),
            "title": s.get("title") if s.get("title") is not None else row.get("title"),
            "page_published_at": str(row.get("page_published_at") or row.get("published_at") or "")[:10],
            "themes": s.get("themes") or [], "relevance": {"ledgers": g.get("ledgers") or []},
            "body_status": s.get("body_status"), "body_quality": s.get("body_quality"),
            "text": body, "body_chars_original": row.get("body_chars_original"),
            "digest": digests.get(s.get("content_sha256") or ""),
        }
        if body and a["digest"] is None and s.get("body_status") != "title-only":
            missing_digests += 1
        if mode == "masked":
            md = masked_digests.get(s.get("url"))
            if md is None and a["digest"]:
                md = mask_engine._redact_digest(iso2, {**a["digest"], "masked_title": a["title"] or ""})
                fallback_digests += 1
            a["masked_digest"] = md
            a["masked_title"] = (md or {}).get("masked_title") or gazetteer.redact(iso2, a["title"] or "")[0]
            text = (rewrites.get(s.get("content_sha256") or "") or {}).get("text")
            if not text and body and s.get("body_status") in ("full", "clipped"):
                text, _ = gazetteer.redact(iso2, body)
                fallback_texts += 1
            a["masked_text"] = text
        articles.append(a)

    art = census.get("articles") or {}
    gate = {"selected": articles, "per_theme": art.get("per_theme_selected") or {},
            "per_ledger": art.get("per_ledger_selected") or {},
            "counts": {"eligible": art.get("passed_gate", 0), "selected": art.get("selected", 0),
                       "budget": art.get("budget", 0)}}
    pool_report = {"per_theme": art.get("per_theme_fetched") or {}, "fetched": art.get("fetched", 0)}
    try:
        payload = payload_builder.build_scoring_payload(
            iso2, name, structural=structural_facts.for_country(iso2), economics={}, pool_report=pool_report,
            gate=gate, coverage=snapshot.get("coverage_components") or {}, full_text_k=relevance.FULL_TEXT_K,
            body_cap_chars=digest_engine.BODY_CAP_CHARS, as_of=run_date, mode=mode, window_days=core.WINDOW_DAYS,
            masked_publishers=versions.get("masked_publishers", True),
        )
    except ValueError as exc:
        checks.append(_check("payload rebuilt", False, str(exc)[:160]))
        return {"ok": False, "source": "rebuilt", "payload": None, "mode": mode, "checks": checks, "versions": versions}

    sent = langchain_llm.sent_bytes(payload)
    ids = [a["id"] for a in payload["articles"]]
    tokens = count_tokens(sent)["tokens"]
    stamped_tokens = snapshot.get("payload_tokens") or 0
    fp = _fingerprint_from_manifest(manifest)
    leaks = gazetteer.payload_leaks(iso2, payload) if mode == "masked" else []
    run_mask = census.get("mask") or {}
    checks += [
        _check("payload rebuilt", True, f"{mode}, {len(ids)} articles, {len(payload['full_texts'])} full texts"),
        _check("article ids match the manifest", ids == [s.get("id") for s in selected]),
        _check("fingerprint recomputed from the manifest matches the stamp", fp == snapshot.get("payload_fingerprint"),
               f"{fp[:16]} vs {str(snapshot.get('payload_fingerprint'))[:16]}"),
        _check("every digest found at the stamped version", missing_digests == 0, f"{missing_digests} missing"),
        _check("token count within 3% of the stamp", abs(tokens - stamped_tokens) <= 0.03 * max(stamped_tokens, 1),
               f"rebuilt {tokens} vs stamped {stamped_tokens}"),
    ]
    if mode == "masked":
        checks += [
            _check("masked digests and texts from the cache, fallbacks as the run had",
                   fallback_digests == run_mask.get("fallback_digests", 0) and fallback_texts == run_mask.get("fallback_texts", 0),
                   f"fallback digests {fallback_digests} (run {run_mask.get('fallback_digests')}), "
                   f"texts {fallback_texts} (run {run_mask.get('fallback_texts')})"),
            _check("no gazetteer leak in the rebuilt payload", not leaks, f"{len(leaks)} leak(s)"),
        ]
    facts_version = versions.get("structural_facts_version")
    if facts_version:
        now = content_hash(json.dumps(structural_facts.for_country(iso2), sort_keys=True, default=str))
        checks.append(_check("structural facts unchanged since the run", now == facts_version))
    return {"ok": all(c["ok"] for c in checks), "source": "rebuilt", "payload": payload, "mode": mode,
            "country_label": label, "article_ids": ids, "sent_sha256": langchain_llm.sent_sha256(sent),
            "checks": checks, "versions": versions}


def report(iso2: str, run_date: Optional[dt.date] = None) -> Dict[str, Any]:
    """Run the reconstruction and print it."""
    db.announce()
    run_date = run_date or data_push.read_latest_snapshot_date()
    if run_date is None:
        print("no scored runs to reconstruct")
        return {}

    name = constants.COUNTRY_NAME_BY_ISO2.get(iso2, iso2)
    got = reconstruct(iso2, run_date)

    print("")
    print(f"=== Reconstruction — {name} ({iso2}), run {run_date} ===")
    print("")
    for c in got["checks"]:
        mark = "ok  " if c["ok"] else "FAIL"
        print(f"  [{mark}] {c['check']}" + (f"  — {c['detail']}" if c["detail"] else ""))
    print("")
    rebuilt = got.get("rebuilt") or {}
    if rebuilt:
        print(f"  rebuilt from the manifest alone: {len(rebuilt['articles'])} articles, "
              f"{len(rebuilt['indicators'])} indicators")
        for a in rebuilt["articles"][:5]:
            print(f"    {a['id']:<4} [{a['body_status']:<11}] "
                  f"{(a['publisher'] or '')[:22]:<22} {(a['title'] or '')[:64]}")
        if len(rebuilt["articles"]) > 5:
            print(f"    ... and {len(rebuilt['articles']) - 5} more")
    print("")
    print(f"  => {'PASS' if got['ok'] else 'FAIL'}")
    return got


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--country", default="PT")
    ap.add_argument("--date", default="")
    args = ap.parse_args()
    report(args.country.upper(),
           dt.date.fromisoformat(args.date) if args.date else None)


if __name__ == "__main__":
    main()

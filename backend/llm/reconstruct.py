"""Rebuild a scored week from its manifest and the tables alone, and check that it still holds.

Nothing is re-fetched or recomputed from today's registry: each body must be in `article` by
its hash, each indicator in `indicator_series` at its vintage. `replay` and `audit` use it.

    python -m backend.llm.reconstruct --country PT
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
from collections.abc import Sequence
from typing import Any

from backend.data_fetching import structural_facts
from backend.data_upsert import feeds, store
from backend.llm import instrument, digest, scorer, masking
from backend.llm import gate as gate_mod
from backend.llm import scorer_payload as payload_builder
from backend.llm.scorer_payload import count_tokens
from backend.news_fetching import retrieval
from backend.util import roster, db, gazetteer
from backend.util.hashing import content_hash
from backend.util.shapes import Article, Census, Manifest, ManifestArticle, ManifestIndicator, ScorerPayload

__all__ = ["reconstruct", "rebuild_payload", "report"]


def _check(name: str, ok: bool, detail: str = "") -> dict[str, Any]:
    """One check's result, as printed and returned."""
    return {"check": name, "ok": bool(ok), "detail": detail}


def reconstruct(iso2: str, run_date: dt.date) -> dict[str, Any]:
    """Rebuild one country's week from its stored manifest and check every part of it.

    Args:
        iso2: The country.
        run_date: The stored week.

    Returns:
        ``{"ok", "checks", "rebuilt"}``: `ok` when every check passed, and the
        articles, indicators and versions the manifest names.
    """
    snapshot = store.read_snapshot(iso2, run_date)
    if not snapshot:
        return {"ok": False, "checks": [_check("snapshot exists", False,
                                               f"no row for {iso2} {run_date}")],
                "rebuilt": {}}

    manifest = snapshot.get("manifest") or {}
    census = manifest.get("census") or {}
    checks: list[dict[str, Any]] = [_check("snapshot exists", True)]

    checks.append(_check(
        "manifest present and non-empty",
        bool(manifest), f"{len(manifest)} top-level keys"
    ))

    selected = manifest.get("selected") or []
    article_checks, by_url = _article_checks(selected)
    checks += article_checks

    wanted = manifest.get("indicators") or []
    checks += _indicator_checks(iso2, wanted)
    checks += _version_checks(snapshot)
    checks += _census_checks(snapshot, manifest, census, selected, wanted)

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


def _article_checks(selected: Sequence[ManifestArticle]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Every read body names its hash and is stored; returns the checks and the article rows by URL."""
    checks: list[dict[str, Any]] = []
    # The manifest records what was read; `article` is only asked whether that text still exists.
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
    return checks, by_url


def _indicator_checks(iso2: str, wanted: Sequence[ManifestIndicator]) -> list[dict[str, Any]]:
    """Every manifest indicator is in `indicator_series` at its own vintage."""
    checks: list[dict[str, Any]] = []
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
    return checks


def _version_checks(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    """The prompt hash is recorded and still the tree's, and every model and stamp is recorded."""
    checks: list[dict[str, Any]] = []
    checks.append(_check(
        "prompt hash recorded",
        bool(snapshot.get("prompt_version")),
        str(snapshot.get("prompt_version"))[:16],
    ))
    checks.append(_check(
        "prompt hash still matches the prompt in the tree",
        snapshot.get("prompt_version") == instrument.PROMPT_VERSION,
        "unchanged since the run" if snapshot.get("prompt_version") ==
        instrument.PROMPT_VERSION else
        "THE PROMPT HAS CHANGED — this week is a step in the series",
    ))
    for field in ("scoring_model", "digest_model", "gate_model", "git_sha",
                  "payload_fingerprint", "seed", "payload_tokens"):
        checks.append(_check(f"{field} recorded", snapshot.get(field) is not None,
                            str(snapshot.get(field))[:40]))
    return checks


def _census_checks(snapshot: dict[str, Any], manifest: Manifest, census: Census,
                   selected: Sequence[ManifestArticle],
                   wanted: Sequence[ManifestIndicator]) -> list[dict[str, Any]]:
    """The manifest's counts and the coverage column agree with the census; rejections are kept."""
    checks: list[dict[str, Any]] = []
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
    return checks


def _fingerprint_from_manifest(manifest: Manifest) -> str:
    """`census.payload_fingerprint` recomputed from the manifest alone."""
    parts = [f"{i['code']}@{i['period']}~{str(i['as_of'])[:10]}" for i in manifest.get("indicators") or []]
    parts.append("|")
    parts += [s.get("url") or "" for s in manifest.get("selected") or []]
    return content_hash("\n".join(parts))


def rebuild_payload(iso2: str, run_date: dt.date, *, snapshot: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return the payload a stored week sent to the scorer, from the record alone.

    A row stamped with `scorer_input_sha256` gives back the stored bytes; any other is rebuilt
    the way the run built it and checked against the row's stamps, never claimed to be what was sent.

    Args:
        iso2: The country.
        run_date: The stored week.
        snapshot: The week's row (or a copy with stamps set aside), default read from the store.

    Returns:
        ``{"ok", "source": "stored" | "rebuilt", "payload", "mode", "country_label",
        "article_ids", "sent_sha256", "checks", "versions"}``; `payload` is None when the
        rebuild failed.

    Raises:
        RuntimeError: If the stored scorer input does not hash to the row's stamp.
    """
    snapshot = snapshot or store.read_snapshot(iso2, run_date)
    if not snapshot:
        return {"ok": False, "payload": None, "checks": [_check("snapshot exists", False)]}
    manifest = snapshot.get("manifest") or {}
    census = manifest.get("census") or {}
    versions = census.get("versions") or {}
    mode = versions.get("scorer_input") or "named"
    name = roster.COUNTRY_NAME_BY_ISO2.get(iso2, iso2)
    label = instrument.MASKED_COUNTRY_LABEL if mode == "masked" else name
    checks: list[dict[str, Any]] = []

    sha = snapshot.get("scorer_input_sha256")
    if sha:
        stored = store.read_artifacts([sha], kind="scorer_input", version=snapshot.get("prompt_version") or "",
                                      mode=mode, country_iso2=iso2)
        if sha in stored:
            sent = stored[sha]["sent"]
            if scorer.sent_sha256(sent) != sha:
                raise RuntimeError(f"the stored scorer input does not match its hash "
                                   f"({iso2} {run_date}: stamped {sha[:16]})")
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
    digests, masked_digests, rewrites = _cached_texts(iso2, selected, by_hash, versions, mode)
    articles, fallback_digests, fallback_texts, missing_digests = _payload_articles(
        iso2, selected, labels, by_hash, by_url, digests, masked_digests, rewrites, mode)

    art = census.get("articles") or {}
    gate = {"selected": articles, "per_theme": art.get("per_theme_selected") or {},
            "per_ledger": art.get("per_ledger_selected") or {},
            "counts": {"eligible": art.get("passed_gate", 0), "selected": art.get("selected", 0),
                       "budget": art.get("budget", 0)}}
    pool_report = {"per_theme": art.get("per_theme_fetched") or {}, "fetched": art.get("fetched", 0)}
    try:
        payload = payload_builder.build_scoring_payload(
            iso2, name, structural=structural_facts.for_country(iso2), economics={}, pool_report=pool_report,
            gate=gate, coverage=snapshot.get("coverage_components") or {}, full_text_k=gate_mod.FULL_TEXT_K,
            body_cap_chars=digest.BODY_CAP_CHARS, as_of=run_date, mode=mode, window_days=retrieval.WINDOW_DAYS,
            masked_publishers=versions.get("masked_publishers", True),
        )
    except ValueError as exc:
        checks.append(_check("payload rebuilt", False, str(exc)[:160]))
        return {"ok": False, "source": "rebuilt", "payload": None, "mode": mode, "checks": checks, "versions": versions}

    sent = scorer.sent_bytes(payload)
    ids = [a["id"] for a in payload["articles"]]
    checks += _rebuilt_checks(iso2, payload, sent, ids, snapshot, manifest, census, selected, mode,
                              missing_digests, fallback_digests, fallback_texts)
    facts_version = versions.get("structural_facts_version")
    if facts_version:
        now = content_hash(json.dumps(structural_facts.for_country(iso2), sort_keys=True, default=str))
        checks.append(_check("structural facts unchanged since the run", now == facts_version))
    return {"ok": all(c["ok"] for c in checks), "source": "rebuilt", "payload": payload, "mode": mode,
            "country_label": label, "article_ids": ids, "sent_sha256": scorer.sent_sha256(sent),
            "checks": checks, "versions": versions}


def _cached_texts(iso2: str, selected: Sequence[ManifestArticle], by_hash: dict[str, Any],
                  versions: dict[str, Any], mode: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """The digests, masked digests and rewrites the cache holds at the versions the census stamped."""
    hashes = [s["content_sha256"] for s in selected if s.get("content_sha256")]
    # Digests are cached under `*_cache_version` (it hashes the model); older weeks under the prompt version.
    digests = store.read_artifacts(hashes, kind="digest", version=versions.get("digest_cache_version")
                                   or versions.get("digest_prompt_version") or "", mode="named")
    masked_digests: dict[str, Any] = {}
    rewrites: dict[str, Any] = {}
    if mode == "masked":
        cap = digest.BODY_CAP_CHARS
        keys = {}
        for s in selected:
            row = by_hash.get(s.get("content_sha256") or "") or {}
            if row.get("body"):
                # The title as the run read it, where the manifest kept it; the article row's may since differ.
                title = s.get("title") if s.get("title") is not None else row.get("title")
                keys[s["url"]] = masking._masked_key((title or "").strip(), row["body"][:cap])
        masked_digests = {u: d for u, k in keys.items() for _, d in store.read_artifacts(
            [k], kind="digest", version=versions.get("masked_digest_cache_version")
            or versions.get("masked_digest_prompt_version") or "",
            mode="masked", country_iso2=iso2).items()}
        rewrites = store.read_artifacts(hashes, kind="rewrite", version=versions.get("rewrite_cache_version")
                                        or versions.get("rewrite_prompt_version") or "",
                                        mode="masked", country_iso2=iso2)
    return digests, masked_digests, rewrites


def _article_row(s: ManifestArticle, by_hash: dict[str, Any], by_url: dict[str, Any]) -> dict[str, Any]:
    """The stored row the run read for one selected article: its own URL's row while that holds the same text.

    One text can sit under several URLs (a page under two regional paths), each stored with its own date and
    publisher, so a lookup by text alone can return another URL's row.
    """
    own = by_url.get(s.get("url")) or {}
    text_hash = s.get("content_sha256") or ""
    if own and (not text_hash or own.get("content_sha256") == text_hash):
        return own
    return by_hash.get(text_hash) or own


def _payload_articles(iso2: str, selected: Sequence[ManifestArticle], labels: dict[str, Any],
                      by_hash: dict[str, Any], by_url: dict[str, Any], digests: dict[str, Any],
                      masked_digests: dict[str, Any], rewrites: dict[str, Any],
                      mode: str) -> tuple[list[Article], int, int, int]:
    """The selected articles as the run handed them to the payload, and the fallback counts.

    A masked digest or text the cache does not hold is redacted by code, as the run would have.
    """
    articles, fallback_digests, fallback_texts, missing_digests = [], 0, 0, 0
    for s in selected:
        row = _article_row(s, by_hash, by_url)
        body = (row.get("body") or "")[:digest.BODY_CAP_CHARS]
        g = labels.get(s.get("url")) or {}
        a: Article = {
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
                md = masking._redact_digest(iso2, {**a["digest"], "masked_title": a["title"] or ""})
                fallback_digests += 1
            a["masked_digest"] = md
            a["masked_title"] = (md or {}).get("masked_title") or gazetteer.redact(iso2, a["title"] or "")[0]
            text = (rewrites.get(s.get("content_sha256") or "") or {}).get("text")
            if not text and body and s.get("body_status") in ("full", "clipped"):
                text, _ = gazetteer.redact(iso2, body)
                fallback_texts += 1
            a["masked_text"] = text
        articles.append(a)
    return articles, fallback_digests, fallback_texts, missing_digests


def _rebuilt_checks(iso2: str, payload: ScorerPayload, sent: str, ids: list[str], snapshot: dict[str, Any],
                    manifest: Manifest, census: Census, selected: Sequence[ManifestArticle],
                    mode: str, missing_digests: int, fallback_digests: int,
                    fallback_texts: int) -> list[dict[str, Any]]:
    """The rebuilt payload against the row's stamps: ids, fingerprint, digests, tokens, masking."""
    checks: list[dict[str, Any]] = []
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
    return checks


def report(iso2: str, run_date: dt.date | None = None) -> dict[str, Any]:
    """Reconstruct one country's week and print every check (the module's command).

    Args:
        iso2: The country.
        run_date: The stored week, default the latest scored.

    Returns:
        What `reconstruct` returns, or ``{}`` when nothing is scored.
    """
    db.announce()
    run_date = run_date or feeds.read_latest_snapshot_date()
    if run_date is None:
        print("no scored runs to reconstruct")
        return {}

    name = roster.COUNTRY_NAME_BY_ISO2.get(iso2, iso2)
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
    """The module's own command line: `--country` and `--date` pick the week."""
    from backend.util import log

    log.configure()
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--country", default="PT")
    ap.add_argument("--date", default="")
    args = ap.parse_args()
    report(args.country.upper(),
           dt.date.fromisoformat(args.date) if args.date else None)


if __name__ == "__main__":
    main()

"""Replay, from the side of whoever re-reads a stored week.

The contract: what a run sent the scorer rebuilds byte for byte from the parts
its manifest names — the article rows by body hash, the digest, masked-digest
and rewrite caches at the stamped versions, and the census counts.

The test plays both sides with the product's own code. The run side
assembles a week the way `assemble_country` leaves it (from a stored step 6
payload's real titles, masked digests and masked full texts), builds the
payload with `build_scoring_payload` and writes its rows with the run's own
row builders. The replay side is `reconstruct.rebuild_payload`, reading those
rows at the `store` boundary.

The step 6 files themselves predate two serialisation changes (sorted
coverage blocks, 285076f; full-text titles from the masked digest), so their
stored bytes are not today's bytes; they are the data source, not the
expected output.
"""

import datetime as dt

import pytest

import support
from backend.data_fetching import structural_facts
from backend.data_upsert import store
from backend.llm import digest as digest_mod, langchain_llm, masking, reconstruct, relevance
from backend.llm import scorer_payload as payload_builder
from backend.news_fetching import retrieval
from backend.util import constants, pipeline

STEP6 = support.FIXTURES / "freeze" / "step6" / "digest_none"
COUNTRIES = ("HK", "KW", "PT", "RU", "TW", "US")
VERSIONS = {"scorer_input": "masked", "masked_publishers": False, "digest_cache_version": "dv",
            "masked_digest_cache_version": "mv", "rewrite_cache_version": "rv"}


def _week(iso2):
    """Run side: the settled items, the payload sent, and the rows stored."""
    stored = support.load_json(STEP6 / f"payload_{iso2}.json")
    p = stored["payload"]
    run_date = dt.date.fromisoformat(stored["run_date"])
    meta = {m["id"]: m for m in stored["articles_meta"]}
    full = {f["id"]: f for f in p["full_texts"]}

    items = []
    for a in p["articles"]:
        m = meta[a["id"]]
        length = full[a["id"]]["chars_read"] if a["id"] in full else 800
        digest = {**a["digest"], "body_quality": m.get("body_quality")}
        items.append({
            "publisher_link": m["url"], "link": m["url"], "title": m["title"], "source": m["publisher"],
            "published": a["published"], "page_published_at": a["published"], "themes": a["themes"],
            "relevance": {"ledgers": a["ledgers"]}, "body_status": a["body_status"],
            "body_quality": m.get("body_quality"),
            # The body was not kept with the measurement: a stand-in of the length read.
            "text": (f"stand-in body for {a['id']} " * 400)[:length],
            "body_chars_original": full[a["id"]]["chars_original"] if a["id"] in full else length,
            "digest": digest,
            "masked_digest": {**a["digest"], "masked_title": a["title"]},
            "masked_title": a["title"],
            **({"masked_text": full[a["id"]]["text"]} if a["id"] in full else {}),
        })
    cov = p["article_coverage"]
    gate = {"selected": items, "per_theme": cov["selected_per_theme"], "per_ledger": cov["selected_per_ledger"],
            "counts": {"eligible": cov["passed_the_gate"], "selected": cov["selected"], "budget": cov["budget"]}}
    pool_report = {"per_theme": {k: 0 for k in cov["selected_per_theme"]}, "fetched": cov["candidates_fetched"]}
    coverage = {k: v for k, v in p["evidence_coverage_components"].items() if k != "note"}

    sent_payload = payload_builder.build_scoring_payload(
        iso2, constants.COUNTRY_NAME_BY_ISO2[iso2], mode="masked",
        structural=structural_facts.for_country(iso2), economics={}, pool_report=pool_report, gate=gate,
        coverage=coverage, full_text_k=relevance.FULL_TEXT_K, body_cap_chars=digest_mod.BODY_CAP_CHARS,
        as_of=run_date, window_days=retrieval.WINDOW_DAYS)
    sent = langchain_llm.sent_bytes(sent_payload)

    # What the run stores.
    rows = {r["content_sha256"]: r for r in pipeline._article_rows(items)}
    cap = digest_mod.BODY_CAP_CHARS
    caches = {
        ("digest", "named"): {pipeline._body_hash(a): a["digest"] for a in items},
        ("digest", "masked"): {masking._masked_key(a["title"].strip(), a["text"][:cap]): a["masked_digest"]
                               for a in items},
        ("rewrite", "masked"): {pipeline._body_hash(a): {"text": a["masked_text"]} for a in items if "masked_text" in a},
    }
    manifest = {
        "selected": [{"id": a["id"], "url": a["publisher_link"], "content_sha256": pipeline._body_hash(a),
                      "body_status": a["body_status"], "body_quality": a["body_quality"], "title": a["title"],
                      "themes": a["themes"]} for a in items],
        "indicators": [],
        "census": {"versions": VERSIONS, "mask": {"fallback_digests": 0, "fallback_texts": 0},
                   "articles": {"gate_labels": [{"url": a["publisher_link"], "ledgers": a["relevance"]["ledgers"]}
                                                for a in items],
                                "per_theme_selected": gate["per_theme"], "per_ledger_selected": gate["per_ledger"],
                                "per_theme_fetched": pool_report["per_theme"], "fetched": pool_report["fetched"],
                                "passed_gate": gate["counts"]["eligible"], "selected": gate["counts"]["selected"],
                                "budget": gate["counts"]["budget"]}},
    }
    snapshot = {"manifest": manifest, "prompt_version": "pv",
                "payload_tokens": payload_builder.count_tokens(sent)["tokens"],
                "payload_fingerprint": reconstruct._fingerprint_from_manifest(manifest),
                "coverage_components": coverage, "scorer_input_sha256": langchain_llm.sent_sha256(sent)}
    return run_date, sent, snapshot, rows, caches


def _serve(monkeypatch, rows, caches):
    by_url = {r["url"]: r for r in rows.values()}
    monkeypatch.setattr(store, "read_articles_by_hash", lambda hashes: {h: rows[h] for h in hashes if h in rows})
    monkeypatch.setattr(store, "read_articles", lambda urls: {u: by_url[u] for u in urls if u in by_url})

    def read_artifacts(hashes, *, kind, version, mode="named", country_iso2=""):
        table = caches.get((kind, mode), {})
        return {h: table[h] for h in hashes if h in table}

    monkeypatch.setattr(store, "read_artifacts", read_artifacts)


@pytest.mark.parametrize("iso2", COUNTRIES)
def test_a_stored_week_rebuilds_byte_for_byte_from_its_manifest(monkeypatch, iso2):
    run_date, sent, snapshot, rows, caches = _week(iso2)
    _serve(monkeypatch, rows, caches)
    built = reconstruct.rebuild_payload(iso2, run_date, snapshot=snapshot)
    assert built["source"] == "rebuilt"
    assert langchain_llm.sent_bytes(built["payload"]) == sent
    assert built["sent_sha256"] == snapshot["scorer_input_sha256"]
    assert '"publisher":' not in sent and '"country":' not in sent
    # Every check holds but one: a row stamped with a scorer input whose
    # artifact is not stored is never reported as verified, even when the
    # rebuild matches it.
    failed = [c["check"] for c in built["checks"] if not c["ok"]]
    assert failed == ["scorer input stored byte for byte"]
    assert built["ok"] is False


@pytest.mark.parametrize("tamper", ["masked digest", "rewrite", "article title"])
def test_a_rebuild_that_differs_from_what_was_sent_is_not_reported_as_verified(monkeypatch, tamper):
    run_date, sent, snapshot, rows, caches = _week("KW")
    if tamper == "masked digest":
        k = next(iter(caches[("digest", "masked")]))
        caches[("digest", "masked")][k] = {**caches[("digest", "masked")][k], "what_happened": "edited later"}
    elif tamper == "rewrite":
        k = next(iter(caches[("rewrite", "masked")]))
        caches[("rewrite", "masked")][k] = {"text": caches[("rewrite", "masked")][k]["text"] + " An added line."}
    else:
        snapshot["manifest"]["selected"][0]["title"] = "A title the run never read"
    _serve(monkeypatch, rows, caches)
    built = reconstruct.rebuild_payload("KW", run_date, snapshot=snapshot)
    assert built["sent_sha256"] != snapshot["scorer_input_sha256"]
    assert built["ok"] is False


def test_a_stored_scorer_input_is_served_as_sent(monkeypatch):
    run_date, sent, snapshot, rows, caches = _week("PT")
    caches[("scorer_input", "masked")] = {snapshot["scorer_input_sha256"]: {"sent": sent}}
    _serve(monkeypatch, {}, caches)
    built = reconstruct.rebuild_payload("PT", run_date, snapshot=snapshot)
    assert built["source"] == "stored" and built["ok"]
    assert langchain_llm.sent_bytes(built["payload"]) == sent

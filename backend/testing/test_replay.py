"""Replay, from the side of whoever re-reads a stored week.

What a run sent the scorer rebuilds byte for byte from the parts its manifest names: article rows, caches, census.
"""

# Both sides run the product's own code: the run side assembles a week as `assemble_country` leaves it
# (from a stored step 6 payload's titles, masked digests and full texts) and builds the payload and rows;
# the replay side is `reconstruct.rebuild_payload`, reading those rows at the `store` boundary. The stored
# step 6 bytes are the data source, not the expected output: today's serialisation differs from theirs.

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest

import support
from backend.data_fetching import structural_facts
from backend.data_upsert import store
from backend.llm import digest as digest_mod, scorer, masking, reconstruct
from backend.llm import gate as gate_mod
from backend.llm import scorer_payload as payload_builder
from backend.news_fetching import gather, retrieval
from backend.util import roster

STEP6 = support.FIXTURES / "freeze" / "step6" / "digest_none"
COUNTRIES = ("HK", "KW", "PT", "RU", "TW", "US")
VERSIONS = {"scorer_input": "masked", "masked_publishers": False, "digest_cache_version": "dv",
            "masked_digest_cache_version": "mv", "rewrite_cache_version": "rv"}


def _week(iso2: str) -> tuple[dt.date, str, dict[str, Any], dict[str, dict[str, Any]],
                              dict[tuple[str, str], dict[str, Any]]]:
    """Return the run side of a stored week: run date, bytes sent, snapshot, article rows, caches."""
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
        iso2, roster.COUNTRY_NAME_BY_ISO2[iso2], mode="masked",
        structural=structural_facts.for_country(iso2), economics={}, pool_report=pool_report, gate=gate,
        coverage=coverage, full_text_k=gate_mod.FULL_TEXT_K, body_cap_chars=digest_mod.BODY_CAP_CHARS,
        as_of=run_date, window_days=retrieval.WINDOW_DAYS)
    sent = scorer.sent_bytes(sent_payload)

    # What the run stores.
    rows = {r["content_sha256"]: r for r in gather.article_rows(items)}
    cap = digest_mod.BODY_CAP_CHARS
    caches = {
        ("digest", "named"): {gather.body_hash(a): a["digest"] for a in items},
        ("digest", "masked"): {masking._masked_key(a["title"].strip(), a["text"][:cap]): a["masked_digest"]
                               for a in items},
        ("rewrite", "masked"): {gather.body_hash(a): {"text": a["masked_text"]} for a in items if "masked_text" in a},
    }
    manifest = {
        "selected": [{"id": a["id"], "url": a["publisher_link"], "content_sha256": gather.body_hash(a),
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
                "coverage_components": coverage, "scorer_input_sha256": scorer.sent_sha256(sent)}
    return run_date, sent, snapshot, rows, caches


def _serve(monkeypatch: pytest.MonkeyPatch, rows: dict[str, dict[str, Any]],
           caches: dict[tuple[str, str], dict[str, Any]]) -> None:
    """Serve the store's article and artifact reads from `rows` and `caches`."""
    by_url = {r["url"]: r for r in rows.values()}
    monkeypatch.setattr(store, "read_articles_by_hash", lambda hashes: {h: rows[h] for h in hashes if h in rows})
    monkeypatch.setattr(store, "read_articles", lambda urls: {u: by_url[u] for u in urls if u in by_url})

    def read_artifacts(hashes: Any, *, kind: str, version: str, mode: str = "named",
                       country_iso2: str = "") -> dict[str, Any]:
        table = caches.get((kind, mode), {})
        return {h: table[h] for h in hashes if h in table}

    monkeypatch.setattr(store, "read_artifacts", read_artifacts)


@pytest.mark.parametrize("iso2", COUNTRIES)
def test_a_stored_week_rebuilds_byte_for_byte_from_its_manifest(monkeypatch: pytest.MonkeyPatch, iso2: str) -> None:
    run_date, sent, snapshot, rows, caches = _week(iso2)
    _serve(monkeypatch, rows, caches)
    built = reconstruct.rebuild_payload(iso2, run_date, snapshot=snapshot)
    assert built["source"] == "rebuilt"
    assert scorer.sent_bytes(built["payload"]) == sent
    assert built["sent_sha256"] == snapshot["scorer_input_sha256"]
    assert '"publisher":' not in sent and '"country":' not in sent
    # Every check holds but one: a row stamped with a scorer input whose
    # artifact is not stored is never reported as verified, even when the
    # rebuild matches it.
    failed = [c["check"] for c in built["checks"] if not c["ok"]]
    assert failed == ["scorer input stored byte for byte"]
    assert built["ok"] is False


@pytest.mark.parametrize("tamper", ["masked digest", "rewrite", "article title"])
def test_a_rebuild_that_differs_from_what_was_sent_is_not_reported_as_verified(monkeypatch: pytest.MonkeyPatch, tamper: str) -> None:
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


def test_a_rebuild_reads_each_articles_own_url_when_another_url_holds_the_same_text(monkeypatch: pytest.MonkeyPatch) -> None:
    """Week one: Canada read a page's /en/ copy, Britain later stored the /en-gb/ copy of the same text with another date."""
    run_date, sent, snapshot, rows, caches = _week("KW")
    h = snapshot["manifest"]["selected"][0]["content_sha256"]
    own = rows[h]
    twin = {**own, "url": own["url"] + "-en-gb", "published_at": "2001-01-01T00:00:00+00:00",
            "page_published_at": "2001-01-01", "publisher": "Another copy"}
    by_url = {r["url"]: r for r in rows.values()} | {twin["url"]: twin}
    _serve(monkeypatch, rows, caches)
    # The text lookup answers with the twin, as a hash shared by two URLs can.
    monkeypatch.setattr(store, "read_articles_by_hash",
                        lambda hashes: {k: (twin if k == h else rows[k]) for k in hashes if k in rows})
    monkeypatch.setattr(store, "read_articles", lambda urls: {u: by_url[u] for u in urls if u in by_url})
    built = reconstruct.rebuild_payload("KW", run_date, snapshot=snapshot)
    assert scorer.sent_bytes(built["payload"]) == sent


def test_a_stored_scorer_input_is_served_as_sent(monkeypatch: pytest.MonkeyPatch) -> None:
    run_date, sent, snapshot, rows, caches = _week("PT")
    caches[("scorer_input", "masked")] = {snapshot["scorer_input_sha256"]: {"sent": sent}}
    _serve(monkeypatch, {}, caches)
    built = reconstruct.rebuild_payload("PT", run_date, snapshot=snapshot)
    assert built["source"] == "stored" and built["ok"]
    assert scorer.sent_bytes(built["payload"]) == sent

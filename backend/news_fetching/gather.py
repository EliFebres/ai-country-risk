"""One country's candidate pool, everything before selection: the economics block,
retrieval, the relevance gate and the first story check; the thin pool's second
page; and the `article` rows the evidence store keeps. Called by `llm/assemble.py`.
"""

from __future__ import annotations

import datetime as dt
import logging
from typing import Any

from backend.data_fetching import curated_loader, panel_reader, panel_writer
from backend.data_upsert import store
from backend.llm import digest, gate, scorer_payload
from backend.llm import stories as stories_mod
from backend.news_fetching import retrieval
from backend.util import indicators, hashing, usage
from backend.util.shapes import Article, Economics, Gathered, PoolReport

logger = logging.getLogger(__name__)


def fetch_candidate_pool(country_name: str, iso2: str, *, skip: int = 0) -> tuple[list[Article], PoolReport]:
    """Fetch one country's candidate pool and log its pool report line.

    No ranking and no filtering: what gets scored is decided afterwards by the
    gate, so a keyword heuristic never decides what the model may read.

    Args:
        country_name: The roster display name.
        iso2: The roster ISO-2 code.
        skip: Results to pass over per theme (``retrieval.DEPTH`` for the second page).

    Returns:
        ``(candidates, pool_report)``.
    """
    pool = retrieval.fetch_candidates(country_name, iso2, skip=skip)
    logger.info(retrieval.format_pool_report(pool["report"]))
    return pool["items"], pool["report"]


def body_hash(a: Article) -> str:
    """Return the hash of the body as read (capped at ``digest.BODY_CAP_CHARS``), or '' when there was none.

    It keys the article beside its URL, and the manifest records it so a week can
    find the exact text it read.

    Args:
        a: The article.

    Returns:
        The content hash, or '' for an article with no body.
    """
    body = (a.get("text") or "")[:digest.BODY_CAP_CHARS]
    return hashing.content_hash(body) if body else ""


def article_rows(articles: list[Article]) -> list[dict[str, Any]]:
    """Build the `article` rows for the evidence store.

    Only facts about the article: the country, how it was read and which theme
    query found it belong to the run, and go in the manifest.

    Args:
        articles: The candidates; one without a publisher link or link is skipped.

    Returns:
        One row per article, in the columns `store.upsert_articles` writes.
    """
    rows = []
    for a in articles:
        url = a.get("publisher_link") or a.get("link")
        if not url:
            continue
        body = a.get("text") or ""
        rows.append({
            "url": url,
            "content_sha256": body_hash(a),
            "wrapper_url": a.get("link"),
            "source_system": "google-news",
            "publisher": a.get("source"),
            "published_at": a.get("published"),
            "page_published_at": a.get("page_published_at"),
            "title": a.get("title"),
            "abstract": a.get("snippet"),
            "body": (body[:digest.BODY_CAP_CHARS] or None),
            "body_chars_original": a.get("body_chars_original", len(body)) or None,
            "body_clipped": bool(a.get("body_clipped", len(body) > digest.BODY_CAP_CHARS)),
        })
    return rows


def _economics(iso2: str, run_as_of: dt.date) -> Economics:
    """Build the economics block and log what it resolved, and any ledger left empty."""
    # Its result is unused; the call raises FileNotFoundError when the country has no panel.
    panel_reader.prepare_llm_payload_pretty(
        country_iso=iso2,
        indicators=indicators.ALL_INDICATORS,
        since=2015,
        lookback=10,
        deltas=(1, 5),
    )

    # Grouped by ledger, five years of history each, dated by when a value became knowable.
    econ = scorer_payload.build_economics_block(
        panel_reader.panel_values(iso2, lookback=10),
        curated_loader.load_for_country(iso2),
        today=run_as_of,
        first_seen=store.read_first_seen(iso2),
        panel_fetched=panel_writer.read_fetched(panel_reader.DATA_DIR, iso2),
        recent=store.read_indicator_series(iso2, code=indicators.INFLATION_SOURCE_RULE["code"]),
    )
    res = econ["resolution"]
    logger.info(
        f"[econ] {iso2}: resolved {res['resolved_by_ledger']} of "
        f"{res['expected_by_ledger']} | dates {res['as_of_schemes']}"
    )
    if res["empty_ledgers"]:
        logger.info(
            f"[econ] {iso2}: LEDGER WITH NO INDICATORS: "
            f"{', '.join(res['empty_ledgers'])} — "
            f"dropped: {[d['code'] + ' (' + d['reason'] + ')' for d in res['dropped']]}"
        )
    return econ


def gather_candidates(
    country_name: str,
    iso2: str,
    run_as_of: dt.date,
    run_meter: usage.Meter,
) -> Gathered:
    """Return everything before selection: economics, retrieval, the gate and the first story check.

    Args:
        country_name: The roster display name (the ISO code stands in when empty).
        iso2: The roster ISO-2 code.
        run_as_of: The run's date, which dates the economics block.
        run_meter: The run's meter, charged for the gate and story calls.

    Returns:
        The economics block, the candidates, the pool report, the gate's labels and the story check.
    """
    econ = _economics(iso2, run_as_of)

    candidates, pool_report = fetch_candidate_pool(country_name or iso2, iso2)

    # Every candidate is classified once, before anything expensive touches it.
    # In `body` mode a body an earlier digest called `not_article` is read as a
    # snippet; the cache is the only digest available this early.
    if gate.DEFAULT_INPUT_MODE == "body":
        known = digest.cached_body_quality(candidates)
        for c in candidates:
            q = known.get(c.get("publisher_link") or c.get("link"))
            if q:
                c["body_quality"] = q
    labels = gate.classify(
        candidates, country_name or iso2, iso2, meter=run_meter
    )
    # One story, one article, before the budget is filled: five outlets' copies
    # of one event would read as a trend.
    stories = stories_mod.dedupe_stories(
        candidates, labels, country_name or iso2, iso2, meter=run_meter
    )
    sc = stories["counts"]
    logger.info(
        f"[gate] {iso2}: {sc['eligible']} relevant in {sc['stories']} stories, "
        f"{sc['dropped']} set aside as the same story"
        + (f" (title fallback: {stories['problem']})" if stories["method"] != "llm" else "")
    )
    return {
        "econ": econ,
        "candidates": candidates,
        "pool_report": pool_report,
        "labels": labels,
        "stories": stories,
    }


def _link(a: Article) -> str:
    """The article's publisher link, else its feed link, stripped."""
    return (a.get("publisher_link") or a.get("link") or "").strip()


def thin_pool_extra(country_name: str, iso2: str, candidates: list[Article], labels: dict[str, dict[str, Any]],
                    run_meter: usage.Meter) -> dict[str, Any]:
    """Fetch the second page (results 11-20 per theme) for a thin country and gate only what is new.

    The gate cache answers for the candidates page one already held.

    Args:
        country_name: The roster display name (the ISO code stands in when empty).
        iso2: The roster ISO-2 code.
        candidates: Page one's candidates.
        labels: Page one's gate labels.
        run_meter: The run's meter, charged for the gate calls.

    Returns:
        ``{"candidates", "labels", "report"}``: the merged pool and labels, and what
        the second page fetched, added and cost in gate calls.
    """
    extra, extra_report = fetch_candidate_pool(country_name or iso2, iso2, skip=retrieval.DEPTH)
    known = {_link(c) for c in candidates}
    merged = retrieval.dedupe(candidates + extra)
    new = [c for c in merged if _link(c) not in known]
    if gate.DEFAULT_INPUT_MODE == "body":
        q = digest.cached_body_quality(new)
        for c in new:
            if q.get(_link(c)):
                c["body_quality"] = q[_link(c)]
    before = run_meter.calls
    new_labels = gate.classify(new, country_name or iso2, iso2, meter=run_meter)
    gate_calls = run_meter.calls - before
    return {
        "candidates": merged,
        "labels": {**labels, **new_labels},
        "report": {"triggered": True, "per_theme_page2": extra_report["per_theme"],
                   "extra_fetched": extra_report["fetched"], "extra_new": len(new),
                   "extra_gated": len(new), "extra_gate_calls": gate_calls,
                   "extra_relevant": sum(1 for v in new_labels.values() if v.get("label") == "relevant")},
    }

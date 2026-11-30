"""The candidate pool: everything about one country that comes before selection.

The economics block, the retrieved articles, the relevance gate and the first
story check (`gather_candidates`); the thin-pool rule's second page
(`thin_pool_extra`); and the article rows the evidence store keeps, keyed by
the hash of the body as read (`article_rows`, `body_hash`).
"""

from typing import Dict, List, Tuple

from backend.data_fetching import curated_loader, panel_reader
from backend.data_upsert import store
from backend.llm import digest, gate, scorer_payload
from backend.llm import stories as stories_mod
from backend.news_fetching import retrieval
from backend.util import indicators, hashing, usage
from backend.util.shapes import Gathered


def fetch_candidate_pool(country_name: str, iso2: str, *, skip: int = 0) -> Tuple[List[Dict], Dict]:
    """Fetch one country's candidate pool. No ranking, no budget, no filtering.

    Retrieval lives in ``news_fetching.retrieval``: six theme queries that match the
    ledgers the score is built from, ten deep, deduplicated on the resolved
    publisher link. What gets scored is decided afterwards, by the relevance
    gate — keeping the two apart is the point, because a keyword heuristic
    deciding what the model was allowed to read is the failure being removed.

    Returns:
        ``(candidates, pool_report)``.
    """
    pool = retrieval.fetch_candidates(country_name, iso2, skip=skip)
    print(retrieval.format_pool_report(pool["report"]))
    return pool["items"], pool["report"]


def body_hash(a: Dict) -> str:
    """The hash of the body as read, or '' when there was none.

    The article's key alongside its URL, and what the manifest records so a
    week can find the exact text it read.
    """
    body = (a.get("text") or "")[:digest.BODY_CAP_CHARS]
    return hashing.content_hash(body) if body else ""


def article_rows(articles: List[Dict]) -> List[Dict]:
    """Build `article` rows for the evidence store.

    Only facts about the article. The country, how it was read and which theme
    query found it belong to the run, and go in the manifest.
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


def gather_candidates(
    country_name: str,
    iso2: str,
    run_as_of,
    run_meter: usage.Meter,
) -> Gathered:
    """Everything before selection: the economics block, retrieval, the gate
    and the first story check. Returns ``{"econ", "candidates", "pool_report",
    "labels", "stories"}``. Shared by the weekly run and by the step 5e
    selection check, which runs old and new selection on the same candidates.
    """
    # 1) Macro payload (pretty, JSON-serializable). ALL_INDICATORS adds
    #    the merged non-WB indicators (Political Corruption Index) so they
    #    reach both the LLM payload and the DB upsert.
    panel_reader.prepare_llm_payload_pretty(
        country_iso=iso2,
        indicators=indicators.ALL_INDICATORS,
        since=2015,
        lookback=10,
        deltas=(1, 5),
    )

    # 1b) The economics block: the same numbers, grouped by ledger, each
    #     carrying five years of history with the direction stated in
    #     words, and the date it became knowable rather than the date we
    #     fetched it. A ledger that resolved nothing says so here and is
    #     counted below.
    econ = scorer_payload.build_economics_block(
        panel_reader.panel_values(iso2, lookback=10),
        curated_loader.load_for_country(iso2),
        today=run_as_of,
        first_seen=store.read_first_seen(iso2),
    )
    res = econ["resolution"]
    print(
        f"[econ] {iso2}: resolved {res['resolved_by_ledger']} of "
        f"{res['expected_by_ledger']} | dates {res['as_of_schemes']}"
    )
    if res["empty_ledgers"]:
        print(
            f"[econ] {iso2}: LEDGER WITH NO INDICATORS: "
            f"{', '.join(res['empty_ledgers'])} — "
            f"dropped: {[d['code'] + ' (' + d['reason'] + ')' for d in res['dropped']]}"
        )

    # 2) Fetch relevant news using multi-query strategy with relevance filtering (+ BROAD query)
    candidates, pool_report = fetch_candidate_pool(country_name or iso2, iso2)

    # 2b) The relevance gate. Every candidate is classified once, for
    #     this country, before anything expensive touches it. Only
    #     `relevant` articles are eligible, and nothing tops up from
    #     the rest: if six qualify, six are scored. In `body` mode a
    #     body a previous digest called `not_article` is read as a
    #     snippet; the cache is the only digest available this early.
    if gate.DEFAULT_INPUT_MODE == "body":
        known = digest.cached_body_quality(candidates)
        for c in candidates:
            q = known.get(c.get("publisher_link") or c.get("link"))
            if q:
                c["body_quality"] = q
    labels = gate.classify(
        candidates, country_name or iso2, iso2, meter=run_meter
    )
    # 2b') One story, one article, before the budget is filled. A story
    #      five outlets carried is one event, and five slots would make it
    #      read as a trend. The copies set aside free their slots for the
    #      next eligible article.
    stories = stories_mod.dedupe_stories(
        candidates, labels, country_name or iso2, iso2, meter=run_meter
    )
    sc = stories["counts"]
    print(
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


def _link(a: Dict) -> str:
    return (a.get("publisher_link") or a.get("link") or "").strip()


def thin_pool_extra(country_name: str, iso2: str, candidates: List[Dict], labels: Dict,
                    run_meter: usage.Meter) -> Dict:
    """The second page for a thin country: fetch results 11-20 per theme,
    keep what page one did not already hold, and gate those only (the gate
    cache answers for the rest). Returns the merged candidates and labels and
    what it cost in fetches and gate calls."""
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

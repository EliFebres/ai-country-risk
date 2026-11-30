"""Selection: which of the gate's `relevant` articles the scorer reads, and the
refill that replaces an article dropped after selection.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from backend.llm import digest
from backend.llm.gate import ARTICLE_BUDGET, DEFAULT_INPUT_MODE, LEDGERS, relevance_key
from backend.util.hashing import content_hash
from backend.util.shapes import Article, GateLabel, GateResult, Rejection, SameStory

__all__ = [
    "select",
    "refill",
    "T5_MAX_SELECTED",
]


# --- Selection --------------------------------------------------------------


def _published_sort_key(article: Article) -> str:
    """Newest first. Missing dates sort last, not first."""
    return (article.get("page_published_at") or article.get("published") or "")


#: How many articles admitted under the spillover test (T5) may be selected for
#: one country: T5 articles mostly went uncited, and filled slots no question
#: used. A high-impact event keeps its place at the front whatever its test code.
T5_MAX_SELECTED = 2


def _is_t5(article: Article) -> bool:
    """Whether the gate admitted this article under the spillover test."""
    return (article.get("relevance") or {}).get("test") == "T5"


def _url_of(article: Article) -> str:
    """The article's publisher URL, else its feed link, else ""."""
    return article.get("publisher_link") or article.get("link") or ""


def _fill(
    ranked: Sequence[Article],
    *,
    budget: int,
    exclude: Sequence[str] = (),
    t5_cap: int = T5_MAX_SELECTED,
) -> list[Article]:
    """Take the first `budget` of `ranked` not excluded, with at most `t5_cap` T5 articles.

    A high-impact event is never skipped, but counts toward the cap.
    """
    out: list[Article] = []
    skip = set(exclude)
    t5 = 0
    for a in ranked:
        if len(out) >= budget:
            break
        if _url_of(a) in skip:
            continue
        if _is_t5(a):
            if t5 >= t5_cap and not (a.get("relevance") or {}).get("high_impact_event"):
                continue
            t5 += 1
        out.append(a)
    return out


def _tally(selected: Sequence[Article]) -> dict[str, Any]:
    """Count the selection per theme, per ledger, and its T5 articles."""
    per_theme: dict[str, int] = {}
    for a in selected:
        for t in a.get("themes", []):
            per_theme[t] = per_theme.get(t, 0) + 1
    per_ledger: dict[str, int] = {led: 0 for led in LEDGERS}
    for a in selected:
        for led in a["relevance"].get("ledgers") or []:
            if led in per_ledger:
                per_ledger[led] += 1
    return {"per_theme": per_theme, "per_ledger": per_ledger,
            "t5_selected": sum(1 for a in selected if _is_t5(a))}


def select(
    articles: Sequence[Article],
    labels: dict[str, dict[str, Any]],
    iso2: str,
    *,
    budget: int = ARTICLE_BUDGET,
    input_mode: str = DEFAULT_INPUT_MODE,
    same_story_as: dict[str, str] | None = None,
    t5_cap: int = T5_MAX_SELECTED,
) -> GateResult:
    """Choose what the scorer reads, from the gate's `relevant` articles only.

    Nothing tops up from ineligible articles: if six qualify, six are scored. The
    whole pool is ranked (`_rank`), so `refill` can fill a freed slot without re-running this.

    Args:
        articles: The candidate pool.
        labels: The gate's verdicts, keyed by `relevance_key`.
        iso2: The country the verdicts were given for.
        budget: How many articles to select.
        input_mode: The gate's input mode, needed to rebuild each key.
        same_story_as: `dedupe_stories`' verdict, `{url: kept url}`; an eligible
            article in it still counts as eligible but is never selected.
        t5_cap: At most this many T5 articles are selected.

    Returns:
        The selection, the full ranking, the rejections and the gate's label per candidate,
        with their counts; `excluded` starts empty for `refill`.
    """
    eligible, rejected, same_story = _split_by_verdict(articles, labels, iso2, input_mode,
                                                       same_story_as or {})
    ranked = _rank(eligible, same_story)

    selected = _fill(ranked, budget=budget, t5_cap=t5_cap)
    tally = _tally(selected)
    per_theme, per_ledger = tally["per_theme"], tally["per_ledger"]

    label_counts: dict[str, int] = {}
    for r in rejected:
        label_counts[r["label"]] = label_counts.get(r["label"], 0) + 1

    gate_labels = _gate_labels(articles, labels, iso2, input_mode)

    return {
        "selected": selected,
        "ranked": ranked,
        "excluded": {},
        "t5_cap": t5_cap,
        "eligible": eligible,
        "rejected": rejected,
        "same_story": same_story,
        "gate_labels": gate_labels,
        "per_theme": per_theme,
        "per_ledger": per_ledger,
        "counts": {
            "candidates": len(articles),
            "classified": len(labels),
            "eligible": len(eligible),
            "same_story": len(same_story),
            "selected": len(selected),
            "budget": budget,
            "t5_selected": tally["t5_selected"],
            "rejected_by_label": label_counts,
        },
    }


def _split_by_verdict(
    articles: Sequence[Article],
    labels: dict[str, dict[str, Any]],
    iso2: str,
    input_mode: str,
    same_story_as: dict[str, str],
) -> tuple[list[Article], list[Rejection], list[SameStory]]:
    """Split the pool into eligible articles and rejections, noting second tellings."""
    eligible: list[Article] = []
    rejected: list[Rejection] = []
    same_story: list[SameStory] = []

    for article in articles:
        verdict = labels.get(relevance_key(article, iso2, input_mode))
        if verdict and verdict.get("label") == "relevant":
            enriched = dict(article)
            enriched["relevance"] = verdict
            eligible.append(enriched)
            url = article.get("publisher_link") or article.get("link")
            if url in same_story_as:
                same_story.append({"url": url, "same_story_as": same_story_as[url]})
        else:
            rejected.append({
                "url": article.get("publisher_link") or article.get("link"),
                "title": article.get("title"),
                "publisher": article.get("source"),
                "themes": article.get("themes", []),
                # An article the model never answered on is recorded as such,
                # rather than as a judgement the model did not make.
                "label": (verdict or {}).get("label", "unclassified"),
                "reason": (verdict or {}).get("reason", "no answer from the gate"),
            })
    return eligible, rejected, same_story


def _rank(eligible: list[Article], same_story: list[SameStory]) -> list[Article]:
    """Rank every eligible article that is not a second telling, in the order selection reads.

    High-impact events first, then round-robin across the ledgers, then relevant
    articles on no ledger; newest first, preferring an unused outlet, ties on URL.
    """
    events, buckets = _events_and_buckets(eligible, same_story)
    return _round_robin(events, buckets)


def _events_and_buckets(
    eligible: list[Article], same_story: list[SameStory],
) -> tuple[list[Article], dict[str, list[Article]]]:
    """The high-impact events, newest first, and the rest bucketed by ledger, T5 last in each."""
    def order_key(a: Article) -> tuple[str, str]:
        """Date, then URL: sorted in reverse, newest first with a deterministic tie-break."""
        return (_published_sort_key(a), a.get("publisher_link") or a.get("link") or "")

    buckets: dict[str, list[Article]] = {led: [] for led in LEDGERS}
    buckets["(none)"] = []
    dropped = {d["url"] for d in same_story}
    pool = [a for a in eligible
            if (a.get("publisher_link") or a.get("link")) not in dropped]
    # A coup, an attack on the territory, a default or a killed official is read
    # before anything else, and so takes the full-text slots.
    events = sorted(
        [a for a in pool if a["relevance"].get("high_impact_event")],
        key=order_key,
        reverse=True,
    )
    rest = [a for a in pool if not a["relevance"].get("high_impact_event")]

    # Newest first, then a stable second sort that puts T5 behind T1–T4 in
    # every bucket: a spillover article is read only when nothing about the
    # country itself is left in its ledger.
    rest = sorted(rest, key=order_key, reverse=True)
    rest.sort(key=_is_t5)
    for a in rest:
        led = a["relevance"].get("ledgers") or []
        if not led:
            buckets["(none)"].append(a)
        for name in led:
            if name in buckets:
                buckets[name].append(a)
    return events, buckets


def _round_robin(events: list[Article], buckets: dict[str, list[Article]]) -> list[Article]:
    """The events, then one article per ledger per round, then the articles on no ledger."""
    # The ranking runs over the whole pool. The first `budget` of it are
    # today's selection; the rest is what a freed slot is filled from.
    ranked: list[Article] = []
    taken_urls: set[str] = set()
    publishers_used: dict[str, int] = {}

    def take(article: Article) -> bool:
        """Append the article to the ranking unless already there; True if it was added."""
        url = _url_of(article)
        if url in taken_urls:
            return False
        taken_urls.add(url)
        pub = (article.get("source") or "").strip()
        publishers_used[pub] = publishers_used.get(pub, 0) + 1
        ranked.append(article)
        return True

    for article in events:
        take(article)

    def next_from(bucket: list[Article]) -> Article | None:
        """First article in `bucket` not already taken, preferring an unused
        publisher so one outlet cannot take the whole budget."""
        fallback = None
        for cand in bucket:
            if _url_of(cand) in taken_urls:
                continue
            pub = (cand.get("source") or "").strip()
            if publishers_used.get(pub, 0) == 0:
                return cand
            if fallback is None:
                fallback = cand
        return fallback

    # Round-robin: one article from each ledger per round, in a fixed order, so
    # a busy ledger cannot crowd out a quiet one. A ledger with nothing eligible
    # is skipped and its count says zero.
    while True:
        progressed = False
        for name in LEDGERS:
            chosen = next_from(buckets[name])
            if chosen is not None and take(chosen):
                progressed = True
        if not progressed:
            break

    # Relevant articles that bear on no ledger are eligible and must not be
    # silently dropped; they follow the ledgered ones.
    for article in buckets["(none)"]:
        take(article)
    return ranked


def _gate_labels(
    articles: Sequence[Article],
    labels: dict[str, dict[str, Any]],
    iso2: str,
    input_mode: str,
) -> list[GateLabel]:
    """One row per candidate, whatever the gate decided, for the census to keep."""
    gate_labels = []
    for article in articles:
        verdict = labels.get(relevance_key(article, iso2, input_mode)) or {}
        body = (article.get("text") or "")[:digest.BODY_CAP_CHARS]
        gate_labels.append({
            "url": article.get("publisher_link") or article.get("link"),
            # The body the gate read, by hash, so a replay of the gate finds
            # this text and not a later re-fetch of the same URL.
            "content_sha256": content_hash(body) if body.strip() else "",
            "label": verdict.get("label", "unclassified"),
            "reason": verdict.get("reason", ""),
            "ledgers": verdict.get("ledgers", []),
            "what_happened": verdict.get("what_happened", ""),
            "exclusion": verdict.get("exclusion", ""),
            "test": verdict.get("test", ""),
            "high_impact_event": bool(verdict.get("high_impact_event")),
            "ledger": verdict.get("ledger", ""),
            # What the gate actually read: `body` can fall back to `snippet`.
            "input_mode": verdict.get("input_mode", ""),
            # Which theme queries found it, for this country. A fact about the
            # run, so it is kept here rather than on the article.
            "themes": article.get("themes") or [],
        })
    return gate_labels


def refill(gate: GateResult, *, exclude: dict[str, str]) -> list[Article]:
    """Re-cut the selection from the full ranking with `exclude` removed, in place.

    Survivors keep their order and each freed slot goes to the next eligible article,
    under the same T5 cap; a short ranking leaves the selection short.

    Args:
        gate: The selection from `select`; its `selected` list, tallies and counts are updated.
        exclude: `{url: reason}` for every article dropped after selection
            ("title-only", "same_story", "blocked").

    Returns:
        `gate["selected"]`, the same list object, refilled.
    """
    gate["excluded"] = dict(exclude)
    fresh = _fill(gate["ranked"], budget=gate["counts"]["budget"], exclude=list(exclude),
                  t5_cap=gate.get("t5_cap", T5_MAX_SELECTED))
    selected = gate["selected"]
    selected[:] = fresh
    tally = _tally(selected)
    gate["per_theme"] = tally["per_theme"]
    gate["per_ledger"] = tally["per_ledger"]
    gate["counts"]["selected"] = len(selected)
    gate["counts"]["t5_selected"] = tally["t5_selected"]
    return selected

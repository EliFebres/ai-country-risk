"""
Selection: which of the gate's `relevant` articles the scorer reads, and the
refill that replaces an article dropped after selection.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from backend.llm import digest
from backend.llm.gate import ARTICLE_BUDGET, DEFAULT_INPUT_MODE, LEDGERS, relevance_key
from backend.util.hashing import content_hash
from backend.util.shapes import GateResult

__all__ = [
    "select",
    "refill",
    "T5_MAX_SELECTED",
]


# --- Selection --------------------------------------------------------------


def _published_sort_key(article: Dict[str, Any]) -> str:
    """Newest first. Missing dates sort last, not first."""
    return (article.get("page_published_at") or article.get("published") or "")


#: How many articles admitted under the spillover test (T5) may be selected
#: for one country. Step 5c read 1,200 citations and found T5 articles went
#: uncited 76% of the time; in the first production week four of Kuwait's
#: twenty slots went to other countries' statistics and no question cited any
#: of them. T5 sorts behind T1–T4 within every ledger and at most this many
#: enter the selected set (step 5e, Fix 6). A high-impact event keeps its
#: place at the front whatever its test code.
T5_MAX_SELECTED = 2


def _is_t5(article: Dict[str, Any]) -> bool:
    return (article.get("relevance") or {}).get("test") == "T5"


def _url_of(article: Dict[str, Any]) -> str:
    return article.get("publisher_link") or article.get("link") or ""


def _fill(
    ranked: Sequence[Dict[str, Any]],
    *,
    budget: int,
    exclude: Sequence[str] = (),
    t5_cap: int = T5_MAX_SELECTED,
) -> List[Dict[str, Any]]:
    """Walk `ranked` in order and take the first `budget` articles that are
    not excluded, skipping a T5 article once `t5_cap` are in. A high-impact
    event is never skipped, but counts toward the cap."""
    out: List[Dict[str, Any]] = []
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


def _tally(selected: Sequence[Dict[str, Any]]) -> Dict[str, Dict[str, int]]:
    per_theme: Dict[str, int] = {}
    for a in selected:
        for t in a.get("themes", []):
            per_theme[t] = per_theme.get(t, 0) + 1
    per_ledger: Dict[str, int] = {led: 0 for led in LEDGERS}
    for a in selected:
        for led in a["relevance"].get("ledgers") or []:
            if led in per_ledger:
                per_ledger[led] += 1
    return {"per_theme": per_theme, "per_ledger": per_ledger,
            "t5_selected": sum(1 for a in selected if _is_t5(a))}


def select(
    articles: Sequence[Dict[str, Any]],
    labels: Dict[str, Dict[str, Any]],
    iso2: str,
    *,
    budget: int = ARTICLE_BUDGET,
    input_mode: str = DEFAULT_INPUT_MODE,
    same_story_as: Optional[Dict[str, str]] = None,
    t5_cap: int = T5_MAX_SELECTED,
) -> GateResult:
    """Choose what the scorer reads. Only `relevant` articles are eligible.

    `same_story_as` is `dedupe_stories`' verdict, ``{url: kept url}``. An
    eligible article in it is another outlet's telling of a story already in
    the pool. It is never selected, so its slot goes to the next eligible
    article. It still counts as eligible, because the gate passed it.

    **Nothing tops up from ineligible articles.** If six qualify, six are
    scored. Per-theme counts are reported; they are not floors, and no article
    is admitted to meet one. A zero means no relevant coverage was found, which
    is a fact about the week and not a gap to be filled.

    The order:

    1. **High-impact events first, always.** A coup attempt, a military attack
       on the country's territory, a sovereign default or the killing of a
       candidate or senior official is read before anything else, and so takes
       the full-text slots.
    2. **Then round-robin across the ledgers each article bears on**, newest
       first within each ledger, until the budget fills. Twenty newest articles
       on a busy country can be eight versions of one story; interleaving by
       ledger spreads the budget without ever admitting something ineligible.
       A ledger with nothing eligible is simply skipped, and its count says zero.
       Within a ledger, an article admitted under the spillover test (T5)
       sits behind every T1–T4 article, and at most `t5_cap` T5 articles are
       selected (step 5e, Fix 6).
    3. **Prefer a publisher not already selected** when two candidates tie, so
       one outlet cannot take the whole budget.
    4. **Tie-break on URL**, so the order is deterministic for a given eligible
       set.

    Articles that are relevant but bear on no ledger are not discarded; they
    are taken after the ledgered ones, in the same order.

    The whole pool is ranked, not just the first `budget`: ``"ranked"`` is the
    full order, so `refill` can replace an article dropped after selection
    (a headline-only body, a second telling of a selected story) with the
    next eligible one without re-running selection.

    Returns:
        ``{"selected", "ranked", "excluded", "eligible", "rejected",
        "same_story", "gate_labels", "per_theme", "per_ledger", "counts"}``.
    """
    eligible: List[Dict[str, Any]] = []
    rejected: List[Dict[str, Any]] = []
    same_story_as = same_story_as or {}
    same_story: List[Dict[str, Any]] = []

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

    def order_key(a: Dict[str, Any]):
        return (_published_sort_key(a), a.get("publisher_link") or a.get("link") or "")

    buckets: Dict[str, List[Dict[str, Any]]] = {led: [] for led in LEDGERS}
    buckets["(none)"] = []
    dropped = {d["url"] for d in same_story}
    pool = [a for a in eligible
            if (a.get("publisher_link") or a.get("link")) not in dropped]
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

    # The ranking runs over the whole pool. The first `budget` of it are
    # today's selection; the rest is what a freed slot is filled from.
    ranked: List[Dict[str, Any]] = []
    taken_urls = set()
    publishers_used: Dict[str, int] = {}

    def take(article: Dict[str, Any]) -> bool:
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

    def next_from(bucket: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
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

    selected = _fill(ranked, budget=budget, t5_cap=t5_cap)
    tally = _tally(selected)
    per_theme, per_ledger = tally["per_theme"], tally["per_ledger"]

    label_counts: Dict[str, int] = {}
    for r in rejected:
        label_counts[r["label"]] = label_counts.get(r["label"], 0) + 1

    # One row per candidate, whatever the gate decided. The census keeps these
    # so a later session can ask what the classifier said without recomputing a
    # cache key, and can stratify a sample over its judgements.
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


def refill(gate: Dict[str, Any], *, exclude: Dict[str, str]) -> List[Dict[str, Any]]:
    """Re-cut the selection from the full ranking with `exclude` removed.

    `exclude` is ``{url: reason}`` for every article dropped after selection
    (``"title-only"``, ``"same_story"``, ``"blocked"``). The survivors keep
    their relative order and each freed slot goes to the next eligible article
    in ranking order, under the same T5 cap. The result is written back into
    ``gate["selected"]`` **in place**, so a caller holding that list sees the
    change, and the per-theme, per-ledger and selected counts follow it. If
    the ranking runs out the selection is shorter than the budget, which the
    caller records as a shortfall; nothing tops up from ineligible articles.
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

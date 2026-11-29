"""The settle step: the first cut of the selection made final.

`selection.select` cuts before any body has been read; `settle_selection`
reads the bodies and drops what only reading shows (a headline alone, a
denylisted link, a second telling of a story already selected), refilling
each freed slot from the ranking, then gives the full-text slots, masks what
the scorer will read and fetches the dashboard's summaries and thumbnails.

Its own module rather than a part of `selection`: it runs the story check,
and `stories` already imports `selection`.
"""

from typing import Dict, List, Tuple

import requests

from backend.llm import digest as digest_mod, gate as gate_mod, selection as selection_mod, stories
from backend.news_fetching.html_scraper import get_article_assets
from backend.news_fetching.source_filter import is_blocked_url
from backend.news_fetching.url_resolver import resolve_google_news_url
from backend.util import usage


#: How many post-selection story checks a country gets (step 5e, Fix 1).
STORY_CHECK_ROUNDS = 3


def _is_title_only(it: Dict) -> bool:
    return (not (it.get("text") or "").strip() or it.get("body_quality") == "not_article"
            or digest_mod.is_wall(it.get("text")))


def url_of(it: Dict) -> str:
    return it.get("publisher_link") or it.get("link") or ""


def settle_selection(
    gate: Dict,
    *,
    country_name: str,
    iso2: str,
    run_meter: usage.Meter,
    story_rounds: int = STORY_CHECK_ROUNDS,
    digest_mode: str = "both",
) -> Dict:
    """Turn the first cut of the selection into the final one.

    The first cut (`selection.select`) is made before any body has been
    read. Two things can only be known after: whether an article is a
    headline alone (its body is missing or the digest calls it a wall), and
    whether two selected articles tell one story (the gate's sentence can be
    wrong for a headline-only article). Both drop the article and give its
    slot to the next eligible one (`selection.refill`), and both are checked
    again on the refilled set until nothing changes (step 5e, Fixes 1 and 2).

    Each pass digests the newcomers, drops every headline-only or denylisted
    article and refills until the set is stable, then runs the story check
    on the selected titles and sentences. A check that finds duplicates
    refills and starts another pass; the story check runs at most
    `story_rounds` times, and the headline pass always runs last, so the
    final set holds no headline-only article. If the ranking runs out, fewer
    than the budget are sent and the shortfall is recorded. Nothing tops up
    from ineligible articles.

    After the set is final: the full-text slots go to the first three bodies
    the digest called `full`; the masked digests and the masked full texts
    are generated for what the scorer will read (`digest_mode` ``"both"``;
    ``"named"`` skips masking, for a measurement that wants only the named
    twin); the summaries and thumbnails are enriched.

    Mutates ``gate["selected"]`` in place and returns ``{"items",
    "digests", "selection", "mask", "post_selection_same_story"}``.
    """
    items = gate["selected"]
    budget = gate["counts"]["budget"]
    exclude: Dict[str, str] = {}
    named: Dict[str, Dict] = {}
    digest_counts = {"generated": 0, "cached": 0, "truncated_retry": 0, "failed": 0, "no_body": 0}
    title_only_dropped: List[Dict] = []
    wall_overrides: List[Dict] = []
    blocked_dropped: List[Dict] = []
    post_same_story: List[Dict] = []
    refill_digests = 0
    first_digest_round_done = False
    story_checks = 0
    passes = 0
    final_story_check_clean = False

    def attach_digest(it: Dict) -> None:
        digest = named.get(url_of(it))
        quality = (digest or {}).get("body_quality") if (it.get("text") or "").strip() else None
        # A wall the digest passed is overridden by length (deferred.md §17);
        # the digest's own word is kept beside it for the census.
        if quality and quality != "not_article" and digest_mod.is_wall(it.get("text")):
            if not it.get("wall_override"):
                wall_overrides.append({"url": url_of(it), "title": it.get("title"),
                                       "digest_said": quality, "chars": len((it.get("text") or "").strip())})
            it["wall_override"] = True
            it["body_quality_digest"] = quality
            quality = "not_article"
        it["body_quality"] = quality
        it["digest"] = None if quality == "not_article" else digest

    with requests.Session() as _sess:
        for pass_no in range(1, story_rounds + 2):
            passes = pass_no
            # (B) Headline-only and denylisted articles out, until stable.
            first_digest_round_done, refill_digests = _drop_headlines(
                gate, items, pass_no, iso2=iso2, run_meter=run_meter, _sess=_sess, named=named,
                exclude=exclude, digest_counts=digest_counts, title_only_dropped=title_only_dropped,
                blocked_dropped=blocked_dropped, attach_digest=attach_digest,
                first_digest_round_done=first_digest_round_done, refill_digests=refill_digests)
            if pass_no > story_rounds:
                break
            # (A) One story, one article, checked on what was actually selected.
            dup = stories.dedupe_selected(items, country_name or iso2, meter=run_meter)
            story_checks += 1
            if not dup["same_story_as"]:
                final_story_check_clean = True
                break
            for it in items:
                u = url_of(it)
                if u in dup["same_story_as"]:
                    post_same_story.append({"url": u, "same_story_as": dup["same_story_as"][u],
                                            "pass": "post_selection", "round": story_checks,
                                            "method": dup["method"]})
                    exclude[u] = "same_story"
            selection_mod.refill(gate, exclude=exclude)
            print(f"[select] {iso2}: post-selection story check {story_checks} set aside "
                  f"{len(dup['same_story_as'])} second telling(s) ({dup['method']}), "
                  f"{len(items)} selected after refill")

        _assign_full_reads(items, attach_digest)
        mask = _mask_selected(items, iso2=iso2, country_name=country_name, run_meter=run_meter,
                              digest_mode=digest_mode)
        _enrich_for_dashboard(items, _sess)

    selection = {
        "passes": passes,
        "story_checks": story_checks,
        "final_story_check_clean": final_story_check_clean,
        "t5_selected": gate["counts"].get("t5_selected", 0),
        "title_only_dropped": len(title_only_dropped),
        "title_only_dropped_articles": title_only_dropped,
        # Added 2026-11-28: bodies the digest passed that were under
        # digest.WALL_MIN_CHARS, read as title-only and refilled.
        "wall_override": len(wall_overrides),
        "wall_override_articles": wall_overrides,
        "post_selection_same_story": len(post_same_story),
        "blocked_after_selection": len(blocked_dropped),
        "refill_digests": refill_digests,
        "shortfall": max(budget - len(items), 0),
        "selected": len(items),
    }
    return {
        "items": items,
        "digests": digest_counts,
        "selection": selection,
        "mask": mask,
        "post_selection_same_story": post_same_story,
    }


def _drop_headlines(
    gate: Dict,
    items: List[Dict],
    pass_no: int,
    *,
    iso2: str,
    run_meter: usage.Meter,
    _sess: requests.Session,
    named: Dict[str, Dict],
    exclude: Dict[str, str],
    digest_counts: Dict[str, int],
    title_only_dropped: List[Dict],
    blocked_dropped: List[Dict],
    attach_digest,
    first_digest_round_done: bool,
    refill_digests: int,
) -> Tuple[bool, int]:
    """One pass's headline check: resolve the links, digest the newcomers, drop
    every headline-only or denylisted article and refill, until the set is
    stable. Returns ``(first_digest_round_done, refill_digests)``."""
    while True:
        for it in items:
            link = it.get("link")
            if not it.get("_resolved") and isinstance(link, str) and "news.google.com" in link:
                it["link"] = resolve_google_news_url(link, session=_sess)
            it["_resolved"] = True
        bad: Dict[str, str] = {}
        for it in items:
            if is_blocked_url(it.get("link")):
                bad[url_of(it)] = "blocked"
        todo = [it for it in items
                if url_of(it) not in named and url_of(it) not in bad
                and (it.get("text") or "").strip()]
        if todo:
            d = digest_mod.digest_articles(todo, meter=run_meter)
            named.update(d["digests"])
            for k in digest_counts:
                digest_counts[k] += d["counts"].get(k, 0)
            if first_digest_round_done:
                refill_digests += d["counts"].get("generated", 0)
        first_digest_round_done = True
        for it in items:
            attach_digest(it)
            if url_of(it) not in bad and _is_title_only(it):
                bad[url_of(it)] = "title-only"
        if not bad:
            break
        for it in items:
            reason = bad.get(url_of(it))
            if reason == "title-only":
                title_only_dropped.append({"url": url_of(it), "title": it.get("title"),
                                           "pass": pass_no})
            elif reason == "blocked":
                blocked_dropped.append({"url": url_of(it), "title": it.get("title")})
        exclude.update(bad)
        before = [url_of(it) for it in items]
        selection_mod.refill(gate, exclude=exclude)
        print(f"[select] {iso2}: pass {pass_no} dropped {len(bad)} "
              f"({sum(1 for r in bad.values() if r == 'title-only')} headline-only, "
              f"{sum(1 for r in bad.values() if r == 'blocked')} blocked), "
              f"{len(items)} selected after refill")
        if [url_of(it) for it in items] == before:
            break
    return first_digest_round_done, refill_digests


def _assign_full_reads(items: List[Dict], attach_digest) -> None:
    # The set is final. Full reads go to the first three bodies the
    # digest called `full`, in the gate's own order. A `partial` body
    # (the article, cut off by a wall) is digest-only.
    full_reads = 0
    for it in items:
        attach_digest(it)
        reads_full = it["body_quality"] == "full" and full_reads < gate_mod.FULL_TEXT_K
        status, clipped, original = digest_mod.body_status_for(
            it, full_text=reads_full, quality=it["body_quality"]
        )
        it["body_status"] = status
        it["body_clipped"] = clipped
        it["body_chars_original"] = original
        full_reads += status in ("full", "clipped")


def _mask_selected(items: List[Dict], *, iso2: str, country_name: str, run_meter: usage.Meter,
                   digest_mode: str) -> Dict:
    # What the scorer reads is anonymous (step 5e, Fix 8): the masked
    # digest with its masked title for every article, and the masked
    # full text for the ones read in full. Each is checked against the
    # gazetteer as it is made; a digest or text the model could not
    # produce is redacted by code so the country still scores.
    mask = {"hits": 0, "regenerated": 0, "replaced_by_code": 0, "fallback_digests": 0,
            "fallback_texts": 0, "terms": [], "publisher_mentions": 0,
            "digests_generated": 0, "digests_cached": 0, "rewrites_generated": 0,
            "rewrites_cached": 0}
    if digest_mode == "both":
        from backend.llm import masking
        from backend.util import gazetteer
        md = masking.masked_digest_articles(
            items, iso2=iso2, country_name=country_name or iso2, meter=run_meter)
        mask["digests_generated"] = md["counts"]["generated"]
        mask["digests_cached"] = md["counts"]["cached"]
        for k in ("hits", "regenerated", "replaced_by_code"):
            mask[k] += md["mask"][k]
        mask["terms"] += md["mask"]["terms"]
        for it in items:
            m = md["digests"].get(url_of(it))
            if it.get("digest") and not m:
                m = masking._redact_digest(iso2, {**it["digest"], "masked_title": it.get("title") or ""})
                mask["fallback_digests"] += 1
            it["masked_digest"] = m
            it["masked_title"] = (m or {}).get("masked_title") or gazetteer.redact(iso2, it.get("title") or "")[0]
        full_items = [it for it in items if it.get("body_status") in ("full", "clipped")][:gate_mod.FULL_TEXT_K]
        rw = masking.rewrite_full_texts(
            full_items, iso2=iso2, country_name=country_name or iso2,
            body_cap_chars=digest_mod.BODY_CAP_CHARS, meter=run_meter)
        mask["rewrites_generated"] = rw["counts"]["generated"]
        mask["rewrites_cached"] = rw["counts"]["cached"]
        for k in ("hits", "replaced_by_code"):
            mask[k] += rw["mask"][k]
        mask["terms"] += rw["mask"]["terms"]
        for it in full_items:
            text = rw["texts"].get(url_of(it))
            if not text:
                text, _ = gazetteer.redact(iso2, (it.get("text") or "")[:digest_mod.BODY_CAP_CHARS])
                mask["fallback_texts"] += 1
            it["masked_text"] = text
        print(f"[mask] {iso2}: {mask['digests_generated']} masked digests generated, "
              f"{mask['digests_cached']} cached, {mask['rewrites_generated']}+{mask['rewrites_cached']} "
              f"full texts rewritten; {mask['hits']} gazetteer hits, {mask['regenerated']} regenerated, "
              f"{mask['replaced_by_code']} replaced by code")
    return mask


def _enrich_for_dashboard(items: List[Dict], _sess: requests.Session) -> None:
    # Summary and thumbnail (simple scraper, single GET) for the dashboard.
    for it in items:
        link = it.get("link")
        if not isinstance(link, str) or not link.startswith("http"):
            continue
        cur_sum = (it.get("summary") or "").strip()
        source = (it.get("source") or "").strip()
        need_summary = (not cur_sum) or (len(cur_sum.split()) < 8) or (cur_sum.lower() == source.lower())
        need_image = not it.get("image")
        if need_summary or need_image:
            thumb, summary, full_text = get_article_assets(link, session=_sess, max_words=160)
            if need_summary and summary:
                it["summary"] = summary
            if full_text:
                it["content"] = full_text[:24000]
            if need_image and thumb:
                it["image"] = thumb

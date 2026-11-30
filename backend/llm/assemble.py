"""One country's scoring payload: everything before the scorer call.

`assemble_country` gathers the candidates (`news_fetching.gather`), cuts and
settles the selection (`selection`, `settle`), takes the thin pool's second
page when the settled set is short, stores the article and indicator evidence,
builds the census and the masked and named payloads, and runs the gazetteer
tripwire on what will be sent.
"""

import json
import pathlib
from typing import Dict, List, Optional, Tuple

from backend.data_fetching import panels, structural_facts
from backend.data_upsert import store
from backend.llm import census as census_mod
from backend.llm import client, digest, instrument, models, scorer_payload, selection, settle
from backend.llm import gate as gate_mod, stories as stories_mod
from backend.news_fetching import gather, retrieval
from backend.util import hashing, provenance, usage
from backend.util.shapes import AssembledCountry


# The scoring model, with the request parameters that go with it, read from
# the one block in `llm/models.MODELS`. Four call sites used to carry the
# model string and one of them had already drifted to the undated alias.
SCORING_SPEC = client.spec_for("scorer")
SCORING_MODEL = SCORING_SPEC.model

#: The thin-pool rule (step 7a, Eli's call 2026-11-29): a country whose
#: settled selection is under this many articles fetches results 11-20 of
#: each theme query, gates only the new candidates and selects again.
THIN_POOL_MIN = 15


def assemble_country(
    country_name: str,
    iso2: str,
    run_as_of,
    run_meter: usage.Meter,
    dump_dir: Optional[pathlib.Path] = None,
    gathered: Optional[Dict] = None,
) -> AssembledCountry:
    """Build one country's scoring payload: everything before the scorer call.

    Economics, retrieval, the gate, one story per article, selection, digests,
    the refills, masking, the census and the payload, in that order. It writes
    the article bodies, the indicator series and the gate, digest and rewrite
    caches, as the weekly run does. It does not score, and it writes neither
    `risk_snapshot` nor `run_ledger`, so a measurement can freeze a payload
    with it and score the frozen file as often as it needs to. `gathered` is
    a `gather_candidates` result to build from, for a measurement that wants
    to run two selections on one set of candidates.

    Returns:
        ``{"items", "gate", "stories", "econ", "census", "scoring_payload"
        (masked: what production sends), "scoring_payload_named" (the same
        articles, named), "article_ids", "payload_tokens", "candidates",
        "labels", "mask", "selection", "post_selection_same_story"}``.
    """
    g = gathered or gather.gather_candidates(country_name, iso2, run_as_of, run_meter)
    econ, candidates, pool_report = g["econ"], g["candidates"], g["pool_report"]
    labels, stories = g["labels"], g["stories"]
    sc = stories["counts"]

    gate = selection.select(
        candidates, labels, iso2, same_story_as=stories["same_story_as"]
    )
    counts = gate["counts"]
    print(
        f"[gate] {iso2}: {counts['candidates']} candidates -> "
        f"{counts['eligible']} relevant -> {counts['selected']} selected "
        f"(budget {counts['budget']}, {counts['t5_selected']} spillover); "
        f"rejected {counts['rejected_by_label']}"
    )

    settled, gate, counts, candidates, labels, stories, sc = _settle_with_thin_pool(
        gate, counts, candidates, labels, stories, sc,
        country_name=country_name, iso2=iso2, run_meter=run_meter)
    items = settled["items"]
    dc = settled["digests"]
    dupes = _report_selection(iso2, gate, settled, items)

    # Keep the evidence. Without it a score is unauditable after the
    # fact and last week's scoring cannot be re-run on what it saw.
    try:
        store.upsert_articles(gather.article_rows(candidates))
    except Exception as e:
        print(f"[{iso2}] could not store articles: {e}")

    status_mix = _report_digests(iso2, items, dc)
    _fill_pool_report(pool_report, dc=dc, status_mix=status_mix, counts=counts, gate=gate, dupes=dupes,
                      stories=stories, sc=sc, settled=settled)

    census = _build_census(iso2, run_as_of, econ=econ, pool_report=pool_report, gate=gate, dc=dc)
    print(census_mod.format_census(census))

    # The macro half of the evidence, kept as a series. `as_of` is in
    # the key, so a revision arrives as a new row and this week's score
    # stays re-readable against the numbers as they stood.
    try:
        store.upsert_indicator_series(panels.series_rows(iso2, econ))
    except Exception as e:
        print(f"[series] {iso2} could not store indicators: {e}")

    scoring_payload, scoring_payload_named = _build_payloads(
        iso2, country_name, run_as_of, econ=econ, pool_report=pool_report, gate=gate, census=census)
    article_ids = [a["id"] for a in scoring_payload["articles"]]
    _tripwire(iso2, scoring_payload, settled=settled, pool_report=pool_report, census=census)

    # What the self-hosted scorer would have to serve, measured on the
    # compact JSON that actually goes out rather than on a pretty-printed
    # copy, which would overstate it by about a third.
    payload_tokens = scorer_payload.count_tokens(
        json.dumps(scoring_payload, ensure_ascii=False, default=str)
    )["tokens"]

    _dump(dump_dir, iso2, scoring_payload, scoring_payload_named, census)

    return {
        "items": items,
        "gate": gate,
        "stories": stories,
        "econ": econ,
        "census": census,
        "scoring_payload": scoring_payload,
        "scoring_payload_named": scoring_payload_named,
        "article_ids": article_ids,
        "payload_tokens": payload_tokens,
        "candidates": candidates,
        "labels": labels,
        "mask": settled["mask"],
        "selection": settled["selection"],
        "post_selection_same_story": settled["post_selection_same_story"],
    }


def _settle_with_thin_pool(
    gate: Dict, counts: Dict, candidates: List[Dict], labels: Dict, stories: Dict, sc: Dict, *,
    country_name: str, iso2: str, run_meter: usage.Meter,
) -> Tuple[Dict, Dict, Dict, List[Dict], Dict, Dict, Dict]:
    """Settle the selection; a country left under `THIN_POOL_MIN` fetches the
    second page, gates and dedupes again, selects and settles once more.
    Returns ``(settled, gate, counts, candidates, labels, stories, sc)``."""
    settled = settle.settle_selection(gate, country_name=country_name, iso2=iso2, run_meter=run_meter)
    thin: Dict = {"triggered": False, "min": THIN_POOL_MIN}
    if settled["selection"]["selected"] < THIN_POOL_MIN:
        first = settled["selection"]["selected"]
        print(f"[gate] {iso2}: thin pool ({first} < {THIN_POOL_MIN}), fetching results 11-20 per theme")
        more = gather.thin_pool_extra(country_name, iso2, candidates, labels, run_meter)
        candidates, labels = more["candidates"], more["labels"]
        stories = stories_mod.dedupe_stories(candidates, labels, country_name or iso2, iso2, meter=run_meter)
        sc = stories["counts"]
        gate = selection.select(candidates, labels, iso2, same_story_as=stories["same_story_as"])
        counts = gate["counts"]
        settled = settle.settle_selection(gate, country_name=country_name, iso2=iso2, run_meter=run_meter)
        thin = {**more["report"], "min": THIN_POOL_MIN, "selected_before": first,
                "stories_after": sc["stories"], "final_selected": settled["selection"]["selected"]}
        print(f"[gate] {iso2}: thin pool: {thin['extra_new']} new candidates, {thin['extra_relevant']} relevant, "
              f"{first} -> {thin['final_selected']} selected")
    settled["selection"]["thin_pool"] = thin
    return settled, gate, counts, candidates, labels, stories, sc


def _report_selection(iso2: str, gate: Dict, settled: Dict, items: List[Dict]) -> Dict:
    """Print the settled selection and the title-overlap report; returns the report."""
    print(f"[gate] {iso2}: per-ledger {gate['per_ledger']} | per-theme {gate['per_theme']} "
          f"| final {len(items)} after {settled['selection']['passes']} pass(es)")
    dupes = stories_mod.duplicate_story_report(items)
    if dupes["duplicated_slots"]:
        print(
            f"[gate] {iso2}: {dupes['duplicated_slots']} of {len(items)} slots "
            f"hold a story another selected article also tells (title overlap)"
        )
    return dupes


def _report_digests(iso2: str, items: List[Dict], dc: Dict) -> Dict[str, int]:
    """Print the digest counts and the body mix; returns the body-status mix."""
    status_mix: Dict[str, int] = {}
    quality_mix: Dict[str, int] = {}
    for it in items:
        status_mix[it["body_status"]] = status_mix.get(it["body_status"], 0) + 1
        if (it.get("text") or "").strip():   # no body is counted as no_body
            q = it["body_quality"] or "unassessed"
            quality_mix[q] = quality_mix.get(q, 0) + 1
    print(
        f"[digest] {iso2}: {dc['generated']} generated, {dc['cached']} cached, "
        f"{dc['truncated_retry']} truncated-retry, {dc['failed']} failed, "
        f"{dc['no_body']} without a body | bodies {status_mix} | quality {quality_mix}"
    )
    return status_mix


def _fill_pool_report(pool_report: Dict, *, dc: Dict, status_mix: Dict[str, int], counts: Dict, gate: Dict,
                      dupes: Dict, stories: Dict, sc: Dict, settled: Dict) -> None:
    """What selection did, added to the pool report the census and payload read."""
    pool_report["digests"] = dc
    pool_report["body_status"] = status_mix
    pool_report["gate"] = counts
    pool_report["per_ledger"] = gate["per_ledger"]
    pool_report["rejected"] = gate["rejected"]
    pool_report["duplicate_slots"] = dupes["duplicated_slots"]
    pool_report["same_story"] = {"method": stories["method"],
                                 "problem": stories["problem"], **sc}
    pool_report["selection"] = settled["selection"]
    pool_report["mask"] = {k: v for k, v in settled["mask"].items() if k != "terms"}


def _build_census(iso2: str, run_as_of, *, econ: Dict, pool_report: Dict, gate: Dict, dc: Dict) -> Dict:
    # 2d) The census: what the registry promised against what reached
    #      the model. Stored, and read back — a census nobody stores
    #      cannot be compared against last week, and comparison is the
    #      only way to tell a source that broke from a quiet country.
    census = census_mod.build_census(
        iso2,
        run_as_of,
        economics=econ,
        pool_report=pool_report,
        gate=gate,
        digests=dc,
        versions=provenance.run_versions(
            scoring_model=SCORING_MODEL,
            digest_model=digest.DEFAULT_MODEL,
            gate_model=gate_mod.DEFAULT_MODEL,
            prompt_version=instrument.PROMPT_VERSION,
            digest_prompt_version=digest.DIGEST_PROMPT_VERSION,
            relevance_prompt_version=gate_mod.RELEVANCE_PROMPT_VERSION,
            seed=42,
            extra={
                "gate_input_mode": gate_mod.DEFAULT_INPUT_MODE,
                # Added 2026-11-29 (step 7a): the story check's prompt, and
                # the thin-pool rule's line (a week without this key had no
                # second page).
                "story_prompt_version": stories_mod.STORY_PROMPT_VERSION,
                "thin_pool_min": THIN_POOL_MIN,
                "exposure_cards_version": gate_mod.EXPOSURE_CARDS_VERSION,
                "gate_cache_version": gate_mod.cache_version(
                    gate_mod.DEFAULT_SPEC.tag(), gate_mod.DEFAULT_INPUT_MODE
                ),
                "questions_version": instrument.QUESTIONS_VERSION,
                "masked_digest_prompt_version": _mask_versions()["masked_digest_prompt_version"],
                "rewrite_prompt_version": _mask_versions()["rewrite_prompt_version"],
                "gazetteer_version": _mask_versions()["gazetteer_version"],
                "scorer_input": "masked",
                # Added 2026-11-28: the masked payload carries no publisher.
                # A week without this key was sent with publishers.
                "masked_publishers": False,
                # Added 2026-11-09: the request parameters per role, the
                # cache versions the digests were read under (they carry the
                # model since this date), the structural facts' hash, and the
                # client libraries. What a replay needs beyond the model ids.
                "scoring_params": SCORING_SPEC.stamp(),
                "gate_params": gate_mod.DEFAULT_SPEC.stamp(),
                "digest_params": digest.DEFAULT_SPEC.stamp(),
                # Added 2026-11-28: every other role's parameters as sent.
                "role_params": {role: client.spec_for(role).stamp()
                                for role in models.ROLES},
                "digest_cache_version": digest.cache_version(),
                "masked_digest_cache_version": _mask_versions()["masked_digest_cache_version"],
                "rewrite_cache_version": _mask_versions()["rewrite_cache_version"],
                "structural_facts_version": hashing.content_hash(
                    json.dumps(structural_facts.for_country(iso2), sort_keys=True, default=str)),
                "libraries": client.library_versions(),
            },
        ),
        budget=gate_mod.ARTICLE_BUDGET,
    )
    return census


def _build_payloads(iso2: str, country_name: str, run_as_of, *, econ: Dict, pool_report: Dict, gate: Dict,
                    census: Dict) -> Tuple[Dict, Dict]:
    """The masked payload the scorer reads and its named twin. Returns ``(masked, named)``."""
    # 3) Assemble the payloads. Ids are assigned by the builder, on the
    #    final list, so the masked payload the scorer reads and the named
    #    twin kept for measurement carry the same ids for the same articles.
    payload_kwargs = dict(
        structural=structural_facts.for_country(iso2),
        economics=econ,
        pool_report=pool_report,
        gate=gate,
        coverage=census["coverage_components"],
        full_text_k=gate_mod.FULL_TEXT_K,
        body_cap_chars=digest.BODY_CAP_CHARS,
        as_of=run_as_of,
        window_days=retrieval.WINDOW_DAYS,
    )
    scoring_payload = scorer_payload.build_scoring_payload(
        iso2, country_name, mode="masked", **payload_kwargs)
    scoring_payload_named = scorer_payload.build_scoring_payload(
        iso2, country_name, mode="named", **payload_kwargs)
    return scoring_payload, scoring_payload_named


def _tripwire(iso2: str, scoring_payload: Dict, *, settled: Dict, pool_report: Dict, census: Dict) -> None:
    # The tripwire: a payload that still carries a gazetteer term is never
    # sent. The per-digest checks above should have left nothing for it.
    from backend.util import gazetteer
    leaks = gazetteer.payload_leaks(iso2, scoring_payload)
    settled["mask"]["payload_leaks"] = leaks
    settled["mask"]["publisher_mentions"] = gazetteer.publisher_mentions(iso2, scoring_payload)
    pool_report["mask"]["publisher_mentions"] = settled["mask"]["publisher_mentions"]
    census["mask"]["publisher_mentions"] = settled["mask"]["publisher_mentions"]
    census["mask"]["payload_leaks"] = len(leaks)
    if leaks:
        raise gazetteer.MaskLeak(
            f"{iso2}: {len(leaks)} gazetteer term(s) survived masking: "
            + ", ".join(f"{l['term']} at {l['path']}" for l in leaks[:5]))


def _dump(dump_dir: Optional[pathlib.Path], iso2: str, scoring_payload: Dict, scoring_payload_named: Dict,
          census: Dict) -> None:
    if dump_dir is not None:
        # Exactly the bytes the model is about to be handed, and the named twin.
        dump_dir.mkdir(parents=True, exist_ok=True)
        (dump_dir / f"{iso2}-payload.json").write_text(
            json.dumps(scoring_payload, indent=2, ensure_ascii=False,
                       default=str),
            encoding="utf-8",
        )
        (dump_dir / f"{iso2}-payload-named.json").write_text(
            json.dumps(scoring_payload_named, indent=2, ensure_ascii=False,
                       default=str),
            encoding="utf-8",
        )
        (dump_dir / f"{iso2}-census.json").write_text(
            json.dumps(census, indent=2, ensure_ascii=False, default=str),
            encoding="utf-8",
        )


def _mask_versions() -> Dict[str, str]:
    from backend.llm import masking
    from backend.util import gazetteer
    return {
        "masked_digest_prompt_version": masking.MASKED_DIGEST_PROMPT_VERSION,
        "rewrite_prompt_version": masking.REWRITE_PROMPT_VERSION,
        "masked_digest_cache_version": masking.masked_cache_version(),
        "rewrite_cache_version": masking.rewrite_cache_version(),
        "gazetteer_version": gazetteer.GAZETTEER_VERSION,
    }

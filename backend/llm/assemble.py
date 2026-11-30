"""One country's scoring payload: everything before the scorer call.

Gather, select and settle (with the thin pool's second page), store the evidence,
build the census and the masked and named payloads, and run the leak tripwire.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import pathlib
from typing import Any

from backend.data_fetching import panels, structural_facts
from backend.data_upsert import store
from backend.llm import census as census_mod
from backend.llm import client, digest, instrument, models, scorer_payload, selection, settle
from backend.llm import gate as gate_mod, stories as stories_mod
from backend.news_fetching import gather, retrieval
from backend.util import hashing, provenance, usage
from backend.util.shapes import (
    Article, AssembledCountry, Census, Economics, GateCounts, GateResult, Gathered, PoolReport,
    ScorerPayload, Settled, StoryCheck,
)

logger = logging.getLogger(__name__)


# The scoring model and its request parameters, from the one block in `llm/models.MODELS`.
SCORING_SPEC = client.spec_for("scorer")
SCORING_MODEL = SCORING_SPEC.model

#: A country whose settled selection is under this many articles fetches results
#: 11-20 of each theme query, gates only the new candidates and selects again.
THIN_POOL_MIN = 15


def assemble_country(
    country_name: str,
    iso2: str,
    run_as_of: dt.date,
    run_meter: usage.Meter,
    dump_dir: pathlib.Path | None = None,
    gathered: Gathered | None = None,
) -> AssembledCountry:
    """Build one country's scoring payload: everything before the scorer call.

    It writes the article bodies, the indicator series and the model caches, but
    neither `risk_snapshot` nor `run_ledger`, so a measurement can freeze a payload with it.

    Args:
        country_name: The roster display name.
        iso2: The roster ISO-2 code.
        run_as_of: The run's date.
        run_meter: Records real token usage.
        dump_dir: If given, the payloads and census are also written there as JSON.
        gathered: A `gather_candidates` result to build from, for a measurement
            that runs two selections on one set of candidates.

    Returns:
        The articles, selection, story check, economics, census, the masked payload
        (what production sends) and its named twin, the article ids, the payload's
        token count, the candidates, labels, mask, selection tallies and post-selection
        second tellings.

    Raises:
        gazetteer.MaskLeak: If a gazetteer term survived masking into the payload.
    """
    g = gathered or gather.gather_candidates(country_name, iso2, run_as_of, run_meter)
    econ, candidates, pool_report = g["econ"], g["candidates"], g["pool_report"]
    labels, stories = g["labels"], g["stories"]
    sc = stories["counts"]

    gate = selection.select(
        candidates, labels, iso2, same_story_as=stories["same_story_as"]
    )
    counts = gate["counts"]
    logger.info(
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

    _store_articles(iso2, candidates)

    status_mix = _report_digests(iso2, items, dc)
    _fill_pool_report(pool_report, dc=dc, status_mix=status_mix, counts=counts, gate=gate, dupes=dupes,
                      stories=stories, sc=sc, settled=settled)

    census = _build_census(iso2, run_as_of, econ=econ, pool_report=pool_report, gate=gate, dc=dc)
    logger.info(census_mod.format_census(census))

    _store_series(iso2, econ)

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
    gate: GateResult, counts: GateCounts, candidates: list[Article], labels: dict[str, dict[str, Any]],
    stories: StoryCheck, sc: dict[str, int], *,
    country_name: str, iso2: str, run_meter: usage.Meter,
) -> tuple[Settled, GateResult, GateCounts, list[Article], dict[str, dict[str, Any]], StoryCheck,
           dict[str, int]]:
    """Settle the selection; a country left under `THIN_POOL_MIN` fetches the
    second page, gates and dedupes again, selects and settles once more.
    Returns `(settled, gate, counts, candidates, labels, stories, sc)`."""
    settled = settle.settle_selection(gate, country_name=country_name, iso2=iso2, run_meter=run_meter)
    thin: dict[str, Any] = {"triggered": False, "min": THIN_POOL_MIN}
    if settled["selection"]["selected"] < THIN_POOL_MIN:
        first = settled["selection"]["selected"]
        logger.info(f"[gate] {iso2}: thin pool ({first} < {THIN_POOL_MIN}), fetching results 11-20 per theme")
        more = gather.thin_pool_extra(country_name, iso2, candidates, labels, run_meter)
        candidates, labels = more["candidates"], more["labels"]
        stories = stories_mod.dedupe_stories(candidates, labels, country_name or iso2, iso2, meter=run_meter)
        sc = stories["counts"]
        gate = selection.select(candidates, labels, iso2, same_story_as=stories["same_story_as"])
        counts = gate["counts"]
        settled = settle.settle_selection(gate, country_name=country_name, iso2=iso2, run_meter=run_meter)
        thin = {**more["report"], "min": THIN_POOL_MIN, "selected_before": first,
                "stories_after": sc["stories"], "final_selected": settled["selection"]["selected"]}
        logger.info(f"[gate] {iso2}: thin pool: {thin['extra_new']} new candidates, "
                    f"{thin['extra_relevant']} relevant, "
                    f"{first} -> {thin['final_selected']} selected")
    settled["selection"]["thin_pool"] = thin
    return settled, gate, counts, candidates, labels, stories, sc


def _report_selection(iso2: str, gate: GateResult, settled: dict[str, Any], items: list[Article]) -> dict[str, Any]:
    """Log the settled selection and the title-overlap report; returns the report."""
    logger.info(f"[gate] {iso2}: per-ledger {gate['per_ledger']} | per-theme {gate['per_theme']} "
                f"| final {len(items)} after {settled['selection']['passes']} pass(es)")
    dupes = stories_mod.duplicate_story_report(items)
    if dupes["duplicated_slots"]:
        logger.info(
            f"[gate] {iso2}: {dupes['duplicated_slots']} of {len(items)} slots "
            f"hold a story another selected article also tells (title overlap)"
        )
    return dupes


def _store_articles(iso2: str, candidates: list[Article]) -> None:
    """Store every candidate's article row; a failure is logged, never raised."""
    # Without the evidence a score is unauditable after the fact and last week's
    # scoring cannot be re-run on what it saw.
    try:
        store.upsert_articles(gather.article_rows(candidates))
    except Exception as e:
        logger.warning(f"[{iso2}] could not store articles: {e}")


def _store_series(iso2: str, econ: Economics) -> None:
    """Store the macro half of the evidence as series rows; a failure is logged, never raised."""
    # `as_of` is in the key, so a revision arrives as a new row and this week's
    # score stays re-readable against the numbers as they stood.
    try:
        store.upsert_indicator_series(panels.series_rows(iso2, econ))
    except Exception as e:
        logger.warning(f"[series] {iso2} could not store indicators: {e}")


def _report_digests(iso2: str, items: list[Article], dc: dict[str, int]) -> dict[str, int]:
    """Log the digest counts and the body mix; returns the body-status mix."""
    status_mix: dict[str, int] = {}
    quality_mix: dict[str, int] = {}
    for it in items:
        status_mix[it["body_status"]] = status_mix.get(it["body_status"], 0) + 1
        if (it.get("text") or "").strip():   # no body is counted as no_body
            q = it["body_quality"] or "unassessed"
            quality_mix[q] = quality_mix.get(q, 0) + 1
    logger.info(
        f"[digest] {iso2}: {dc['generated']} generated, {dc['cached']} cached, "
        f"{dc['truncated_retry']} truncated-retry, {dc['failed']} failed, "
        f"{dc['no_body']} without a body | bodies {status_mix} | quality {quality_mix}"
    )
    return status_mix


def _fill_pool_report(pool_report: PoolReport, *, dc: dict[str, int], status_mix: dict[str, int],
                      counts: GateCounts, gate: GateResult, dupes: dict[str, Any], stories: StoryCheck,
                      sc: dict[str, int], settled: dict[str, Any]) -> None:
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


def _build_census(iso2: str, run_as_of: dt.date, *, econ: Economics, pool_report: PoolReport, gate: GateResult,
                  dc: dict[str, int]) -> Census:
    """Build the census: what the registry promised against what reached the model, with every stamp.

    Stored, so a source that broke can be told from a quiet country by comparing weeks.
    """
    mask_versions = _mask_versions()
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
                "data_version": instrument.DATA_VERSION,
                "gate_input_mode": gate_mod.DEFAULT_INPUT_MODE,
                "story_prompt_version": stories_mod.STORY_PROMPT_VERSION,
                # A week without this key had no second page.
                "thin_pool_min": THIN_POOL_MIN,
                "exposure_cards_version": gate_mod.EXPOSURE_CARDS_VERSION,
                "gate_cache_version": gate_mod.cache_version(
                    gate_mod.DEFAULT_SPEC.tag(), gate_mod.DEFAULT_INPUT_MODE
                ),
                "questions_version": instrument.QUESTIONS_VERSION,
                "masked_digest_prompt_version": mask_versions["masked_digest_prompt_version"],
                "rewrite_prompt_version": mask_versions["rewrite_prompt_version"],
                "gazetteer_version": mask_versions["gazetteer_version"],
                "scorer_input": "masked",
                # The masked payload carries no publisher; a week without this key was sent with them.
                "masked_publishers": False,
                # What a replay needs beyond the model ids: the request parameters
                # per role, the cache versions the digests were read under, the
                # structural facts' hash and the client libraries.
                "scoring_params": SCORING_SPEC.stamp(),
                "gate_params": gate_mod.DEFAULT_SPEC.stamp(),
                "digest_params": digest.DEFAULT_SPEC.stamp(),
                "role_params": {role: client.spec_for(role).stamp()
                                for role in models.ROLES},
                "digest_cache_version": digest.cache_version(),
                "masked_digest_cache_version": mask_versions["masked_digest_cache_version"],
                "rewrite_cache_version": mask_versions["rewrite_cache_version"],
                "structural_facts_version": hashing.content_hash(
                    json.dumps(structural_facts.for_country(iso2), sort_keys=True, default=str)),
                "libraries": client.library_versions(),
            },
        ),
        budget=gate_mod.ARTICLE_BUDGET,
    )
    return census


def _build_payloads(iso2: str, country_name: str, run_as_of: dt.date, *, econ: Economics, pool_report: PoolReport,
                    gate: GateResult, census: Census) -> tuple[ScorerPayload, ScorerPayload]:
    """The masked payload the scorer reads and its named twin. Returns `(masked, named)`."""
    # Ids are assigned by the builder on the final list, so the masked payload
    # and its named twin carry the same ids for the same articles.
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


def _tripwire(iso2: str, scoring_payload: ScorerPayload, *, settled: dict[str, Any], pool_report: PoolReport,
              census: Census) -> None:
    """Count the payload's leaks and publisher mentions, and refuse a payload that leaks.

    The per-digest checks should have left nothing for it.
    """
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


def _dump(dump_dir: pathlib.Path | None, iso2: str, scoring_payload: ScorerPayload,
          scoring_payload_named: ScorerPayload, census: Census) -> None:
    """Write exactly the bytes the model is about to be handed, the named twin and the census."""
    if dump_dir is not None:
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


def _mask_versions() -> dict[str, str]:
    """The masking prompts', caches' and gazetteer's versions, for the census."""
    from backend.llm import masking
    from backend.util import gazetteer
    return {
        "masked_digest_prompt_version": masking.MASKED_DIGEST_PROMPT_VERSION,
        "rewrite_prompt_version": masking.REWRITE_PROMPT_VERSION,
        "masked_digest_cache_version": masking.masked_cache_version(),
        "rewrite_cache_version": masking.rewrite_cache_version(),
        "gazetteer_version": gazetteer.GAZETTEER_VERSION,
    }

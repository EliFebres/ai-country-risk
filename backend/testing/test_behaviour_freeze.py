"""The behaviour freeze: what the backend computes, stores and sends, pinned.

The referee for refactors that must change nothing a run computes, stores or sends: each logical key in
`fixtures/behaviour_freeze.json` is its own assertion. Re-recording one prefix is deliberate and logged::

    python backend/testing/test_behaviour_freeze.py --record version.cache --reason "one line"
"""

# What is pinned (the key prefixes):
#   version.   every version and stamp a row carries or a cache is keyed on
#   model.     model ids, request parameters, client arguments, prices
#   prompt.    the exact bytes of every prompt template and filled prompt
#   schema.    every structured-output schema, in property order
#   scoring.   SCORING / OUTLOOK_SCORING and the rule constants
#   call.      every model call through a fake client: messages sent (sha256), schema and client
#              arguments, cache keys read and written, and what the call returns
#   hash.      cache-key and fingerprint functions on fixed inputs
#   arith.     the scoring arithmetic on stored step 5d and step 6 calls: validator, vote,
#              carry-forward, combine, the canary
#   payload.   the serialized scorer payload per step 5e payload, the step 6 payloads rebuilt
#              offline, the census, the outlook payload
#   ddl.       the DDL create_all runs, per table, comments ignored
#   store.     the SQL and parameters each writer sends
#   cli.       main.py's commands and their arguments (no help text)
#   registry.  roster, indicators, gazetteer, queries, data files read
#   mask.      the gazetteer's terms, scan and redaction on fixed text
#   watch.     watch-list ids, importance, titles and ingest
#   forecast.  noise floor, grading and the lessons memo
#
# Stored inputs are byte-for-byte copies of measurement files (git tag `v2-research-archive`) in
# `fixtures/freeze/`; the step 5e payloads and the step 6 Kuwait reference have their one copy under
# `backend/benchmark/fixtures/`. Models are faked at `client.make_client`, the database at the `store`
# functions, the rankers' clocks fixed; per-machine or per-commit values (git sha, library versions,
# hostnames, wall-clock times, tiktoken counts) are left out. `--record PREFIX` re-records only that
# prefix (adding new keys, dropping ones no longer produced) and appends {date, keys, reason} to `updates`.

from __future__ import annotations

import argparse
import copy
import datetime as dt
import hashlib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace
from collections.abc import Callable
from typing import Any, NoReturn

HERE = Path(__file__).resolve().parent
if __name__ == "__main__":
    # The recorder runs outside pytest: conftest's import-time hardening (no
    # .env, no service variables) must happen before any backend import.
    sys.path.insert(0, str(HERE))
    import conftest  # noqa: F401,E402

import pytest  # noqa: E402

import support  # noqa: E402

FIXTURE = HERE / "fixtures" / "behaviour_freeze.json"
STORED = HERE / "fixtures" / "freeze"
#: Inputs with one copy shared with the benchmark and the canary, in the same
#: layout as `fixtures/freeze/`.
SHARED = HERE.parent / "benchmark" / "fixtures"
SHARED_INPUTS = tuple(f"step5e/payload_{c}.json" for c in ("HK", "KW", "PT", "RU", "TW", "US")) + (
    "step6/scorer_low/reference_KW.json",)


def _stored(rel: str) -> Path:
    """Return where the stored input `rel` lives: the shared benchmark copy or `fixtures/freeze/`."""
    return (SHARED if rel in SHARED_INPUTS else STORED) / rel

RUN = dt.date(2026, 11, 29)
NOW = dt.datetime(2026, 11, 29, 12, 0, tzinfo=dt.timezone.utc)


# =============================================================================
# PRODUCT LOOKUPS: the only place this file names product code.
#
# When a function or constant moves to another module, re-point it here. The
# fixture's keys are logical names and never change for a move. Everything
# below this block reaches product code only through `P` (functions, modules
# for patching) and `CONSTANTS` (key -> how the value is read).
# =============================================================================

def _bind() -> SimpleNamespace:
    """Return every product module, constant and function the freeze reads, under its logical name."""
    from backend import main as cli
    from backend.data_fetching import structural_facts
    from backend.data_upsert import schema, store
    from backend.llm import alerts_ranker, calendar_ranker, canary, combine, data_score, digest
    from backend.llm import instrument, models
    from backend.llm import client, legal, masking, scorer
    from backend.llm import scorer_payload, census, reconstruct, validate, watch
    from backend.llm import gate, selection, stories
    from backend.llm import assemble, settle
    from backend.llm.outlook import assemble as outlook_assemble, backfill as outlook_backfill
    from backend.llm.outlook import instrument as outlook_instrument, run as outlook_run
    from backend.llm.outlook import validate as outlook_validate
    from backend.llm.forecast import grade as forecast_grade, noise as forecast_noise
    from backend.llm.forecast import report as forecast_report
    from backend.news_fetching import gather, retrieval, source_filter
    from backend.data_fetching import market_config
    from backend.util import indicators, roster
    from backend.util import gazetteer, hashing, paths, provenance, supervisor, usage, vintage

    def _names(module: Any, *names: str) -> dict[str, Any]:
        return {n: getattr(module, n) for n in names}

    # The roster, the indicator registry and the FMP feeds' settings, under the one logical name.
    uc = SimpleNamespace(**{n: v for m in (roster, indicators, market_config) for n, v in vars(m).items()
                            if not n.startswith("__")}, ALERTS_TOP_N=alerts_ranker.ALERTS_TOP_N)

    # The relevance gate, selection and the story check, under the one logical name.
    relevance = SimpleNamespace(
        **_names(gate, "RELEVANCE_PROMPT", "RELEVANCE_PROMPT_VERSION", "RELEVANCE_SCHEMA", "EXAMPLE_IDS",
                 "EXPOSURE_CARDS", "EXPOSURE_CARDS_VERSION", "DEFAULT_SPEC", "DEFAULT_MODEL",
                 "DEFAULT_INPUT_MODE", "INPUT_MODES", "MAX_OUTPUT_TOKENS", "ARTICLE_BUDGET", "FULL_TEXT_K",
                 "BODY_INPUT_CHARS", "LEDGERS", "LABELS", "EXCLUSIONS", "TESTS", "RISK_AREAS",
                 "LEDGER_OF_AREA"),
        **_names(selection, "T5_MAX_SELECTED"),
        **_names(stories, "STORY_PROMPT", "STORY_PROMPT_VERSION", "STORY_MAX_OUTPUT_TOKENS", "STORY_TITLE_JACCARD"))
    # The outlook's call and its assembled payload, under the one logical name.
    outlook = SimpleNamespace(
        **_names(outlook_run, "OUTLOOK_SPEC", "OUTLOOK_MODEL", "OUTPUT_TOKENS_PER_CALL", "PRODUCTION_VARIANT",
                 "OUTLOOK_VARIANTS", "ARM_KIND"),
        **_names(outlook_assemble, "assemble_outlook_payload"))
    # The forecast ledger's kinds and the noise floor's sources, under the one logical name.
    forecast_eval = SimpleNamespace(
        **_names(forecast_grade, "EVAL_KIND", "ARM_KIND", "WATCH_EVAL_KIND", "PRODUCTION_VARIANTS", "LATE_SUFFIX",
                 "INSTRUMENT_SUFFIX", "RESCORE_KIND"),
        **_names(forecast_noise, "REPEAT_KIND", "LEDGERS", "REPEAT_SOURCE_MODEL", "LUNA_REPEAT_MODEL", "MERGES_DIR",
                 "LUNA_MERGES_DIR"))
    # The weekly run's own constants (the scorer's spec, the thin-pool rule, the
    # story rounds), under the one logical name.
    pipeline = SimpleNamespace(
        **_names(assemble, "SCORING_SPEC", "SCORING_MODEL", "THIN_POOL_MIN"),
        **_names(settle, "STORY_CHECK_ROUNDS"))

    return SimpleNamespace(
        # --- modules some lookups and patches need whole ---------------------
        instrument=instrument, models=models, outlook_instrument=outlook_instrument,
        uc=uc, relevance=relevance, digest=digest, masking=masking,
        gazetteer=gazetteer, pipeline=pipeline, outlook=outlook, forecast_eval=forecast_eval,
        validate_mod=validate, outlook_validate_mod=outlook_validate, census=census,
        schema=schema, store_mod=store, retrieval=retrieval, vintage=vintage, usage=usage, supervisor=supervisor,
        client=client, alerts_ranker=alerts_ranker, calendar_ranker=calendar_ranker,
        canary=canary, cli=cli, payload_mod=scorer_payload, combine_mod=combine, paths=paths,
        # --- patch points: (object, attribute) -------------------------------
        patch_make_client=(client, "make_client"),
        patch_alerts_clock=(alerts_ranker, "datetime"),
        patch_calendar_clock=(calendar_ranker, "datetime"),
        patch_canary_references=(canary, "REFERENCES"),
        patch_assert_clean=(gazetteer, "assert_clean"),
        store=store,
        # logical store function -> attribute on `store`
        STORE={n: n for n in (
            "read_artifacts", "write_artifacts", "read_articles", "read_articles_by_hash", "read_snapshot",
            "read_recent_snapshots", "read_snapshot_series", "read_watch_items", "read_latest_artifact",
            "read_diagnostics", "read_calendar_events", "read_latest_outlook", "read_roster_scores",
            "read_outlook", "write_outlook", "write_diagnostic", "write_ledger", "upsert_articles",
            "upsert_watch_items", "upsert_snapshot", "upsert_indicator_series")},
        # --- functions ---------------------------------------------------------
        content_hash=hashing.content_hash, normalize=hashing.normalize,
        spec_for=client.spec_for, max_tokens_for=client.max_tokens_for,
        ModelSpec=client.ModelSpec, sent_bytes=scorer.sent_bytes,
        sent_sha256=scorer.sent_sha256, score_country=scorer.score_country,
        legal_badge=legal.legal_badge,
        prompt_for=instrument.prompt_for, outlook_prompt_for=outlook_instrument.outlook_prompt_for,
        build_checklist_schema=instrument.build_checklist_schema,
        build_outlook_schema=outlook_instrument.build_outlook_schema,
        gate_cache_version=gate.cache_version, relevance_key=gate.relevance_key,
        article_input_text=gate.article_input_text, effective_input_mode=gate.effective_input_mode,
        gate_prompt=gate.gate_prompt, classify=gate.classify, label_of=gate.label_of,
        story_clusters=stories.story_clusters, story_schema=stories._story_schema,
        digest_cache_version=digest.cache_version, digest_text=digest.digest_text,
        digest_articles=digest.digest_articles, is_wall=digest.is_wall,
        masked_cache_version=masking.masked_cache_version,
        rewrite_cache_version=masking.rewrite_cache_version, masked_key=masking._masked_key,
        masked_digest_articles=masking.masked_digest_articles,
        rewrite_full_texts=masking.rewrite_full_texts,
        body_hash=gather.body_hash, article_rows=gather.article_rows,
        payload_fingerprint=census.payload_fingerprint, build_census=census.build_census,
        evidence_coverage=census.evidence_coverage,
        fingerprint_from_manifest=reconstruct._fingerprint_from_manifest,
        rebuild_payload=reconstruct.rebuild_payload,
        build_scoring_payload=scorer_payload.build_scoring_payload, seen_key=scorer_payload.seen_key,
        ledger_data_scores=data_score.ledger_data_scores, scale_value=data_score.scale_value,
        combine=combine.combine, run_scoring=combine.run_scoring, vote_merge=combine.vote_merge,
        merge_answers=combine.merge_answers, event_adjustment=combine.event_adjustment,
        validate=validate.validate, article_texts=validate.article_texts,
        title_only_ids=validate.title_only_ids, quote_found=validate.quote_found,
        is_routine_deadline=validate.is_routine_deadline,
        validate_outlook=outlook_validate.validate_outlook,
        outlook_run=outlook_run.run, outlook_probe=outlook_backfill.probe,
        rank_global_alerts=alerts_ranker.rank_global_alerts,
        rank_calendar_events=calendar_ranker.rank_calendar_events,
        run_canary=canary.run_canary,
        noise_floor=forecast_noise.noise_floor, evaluate_one=forecast_grade.evaluate_one,
        write_lessons=forecast_report.write_lessons,
        watch_ingest=watch.ingest, watch_item_id=watch.item_id, watch_importance=watch.importance,
        watch_window_end=watch.window_end, published_title=watch.published_title,
        anchor_week=watch.anchor_week, normalize_title=watch.normalize_title,
        calendar_question=uc.calendar_question,
        scan=gazetteer.scan, redact=gazetteer.redact, terms_for=gazetteer.terms_for,
        payload_leaks=gazetteer.payload_leaks,
        structural_for_country=structural_facts.for_country,
        build_queries=retrieval.build_queries, query_name=retrieval.query_name, headline_key=retrieval.headline_key,
        blocked_domains=source_filter.load_blocked_domains,
        run_versions=provenance.run_versions,
        create_all=schema.create_all, expected_columns=schema.expected_columns,
        expected_primary_key=schema.expected_primary_key,
        build_parser=cli._build_parser, COMMANDS=cli.COMMANDS,
        as_of_for=vintage.as_of_for, cost_usd=usage.cost_usd,
    )


#: key -> (encoding, how the value is read). Encodings: "lit" stores the value
#: itself; "text" the sha256 and length of a string's exact bytes; "obj" the
#: sha256 of its JSON in insertion order (order is meaningful: schemas are
#: generation order); "canon" the sha256 of its sorted-key JSON.
def _constants(P: SimpleNamespace) -> dict[str, tuple[str, Callable[[], Any]]]:
    ins, oi, mo = P.instrument, P.outlook_instrument, P.models
    rel, de, me, uc = P.relevance, P.digest, P.masking, P.uc
    t: dict[str, tuple[str, Callable[[], Any]]] = {
        # versions and stamps
        "version.PROMPT_VERSION": ("lit", lambda: ins.PROMPT_VERSION),
        "version.QUESTIONS_VERSION": ("lit", lambda: ins.QUESTIONS_VERSION),
        "version.DATA_VERSION": ("lit", lambda: ins.DATA_VERSION),
        "version.SCHEMA_VERSION": ("lit", lambda: ins.SCHEMA_VERSION),
        "version.OUTLOOK_PROMPT_VERSION": ("lit", lambda: oi.OUTLOOK_PROMPT_VERSION),
        "version.OUTLOOK_SCHEMA_VERSION": ("lit", lambda: oi.OUTLOOK_SCHEMA_VERSION),
        "version.RELEVANCE_PROMPT_VERSION": ("lit", lambda: rel.RELEVANCE_PROMPT_VERSION),
        "version.STORY_PROMPT_VERSION": ("lit", lambda: rel.STORY_PROMPT_VERSION),
        "version.EXPOSURE_CARDS_VERSION": ("lit", lambda: rel.EXPOSURE_CARDS_VERSION),
        "version.DIGEST_PROMPT_VERSION": ("lit", lambda: de.DIGEST_PROMPT_VERSION),
        "version.MASKED_DIGEST_PROMPT_VERSION": ("lit", lambda: me.MASKED_DIGEST_PROMPT_VERSION),
        "version.REWRITE_PROMPT_VERSION": ("lit", lambda: me.REWRITE_PROMPT_VERSION),
        "version.GAZETTEER_VERSION": ("lit", lambda: P.gazetteer.GAZETTEER_VERSION),
        "version.instruments": ("lit", lambda: {n: {"name": i.name, "prompt_version": i.prompt_version,
                                                    "schema_version": i.schema_version}
                                                for n, i in ins.INSTRUMENTS.items()}),
        "version.cache.gate_default": ("lit", lambda: P.gate_cache_version(rel.DEFAULT_SPEC.tag(), rel.DEFAULT_INPUT_MODE)),
        "version.cache.gate_by_mode": ("lit", lambda: {m: P.gate_cache_version(rel.DEFAULT_SPEC.tag(), m)
                                                       for m in rel.INPUT_MODES}),
        "version.cache.digest": ("lit", lambda: P.digest_cache_version()),
        "version.cache.masked_digest": ("lit", lambda: P.masked_cache_version()),
        "version.cache.rewrite": ("lit", lambda: P.rewrite_cache_version()),
        "version.stamp.scoring_params": ("lit", lambda: P.pipeline.SCORING_SPEC.stamp()),
        "version.stamp.gate_params": ("lit", lambda: rel.DEFAULT_SPEC.stamp()),
        "version.stamp.digest_params": ("lit", lambda: de.DEFAULT_SPEC.stamp()),
        "version.stamp.outlook_params": ("lit", lambda: P.outlook.OUTLOOK_SPEC.stamp()),
        "version.stamp.role_params": ("lit", lambda: {r: P.spec_for(r).stamp() for r in mo.ROLES}),
        "version.census.scoring_model": ("lit", lambda: P.pipeline.SCORING_MODEL),
        "version.census.digest_model": ("lit", lambda: de.DEFAULT_MODEL),
        "version.census.gate_model": ("lit", lambda: rel.DEFAULT_MODEL),
        "version.census.gate_input_mode": ("lit", lambda: rel.DEFAULT_INPUT_MODE),
        "version.census.thin_pool_min": ("lit", lambda: P.pipeline.THIN_POOL_MIN),
        "version.census.story_check_rounds": ("lit", lambda: P.pipeline.STORY_CHECK_ROUNDS),
        "version.structural_facts_version": ("lit", lambda: {
            c["iso2"]: P.content_hash(json.dumps(P.structural_for_country(c["iso2"]), sort_keys=True, default=str))
            for c in uc.COUNTRY_ROSTER}),
        "version.outlook.production_variant": ("lit", lambda: P.outlook.PRODUCTION_VARIANT),
        "version.outlook.model": ("lit", lambda: P.outlook.OUTLOOK_MODEL),
        "version.outlook.variant_suffix_hash": ("lit", lambda: {
            n: (P.content_hash(v["suffix"]) if v["suffix"] else None) for n, v in P.outlook.OUTLOOK_VARIANTS.items()}),
        "version.outlook.arm_kind": ("lit", lambda: P.outlook.ARM_KIND),
        "version.canary.references": ("lit", lambda: {
            tag: {"payload": _rel_to_root(P, e["payload"]), "reference": _rel_to_root(P, e["reference"]),
                  "tolerance": e["tolerance"]} for tag, e in P.canary.REFERENCES.items()}),
        "version.canary.kind": ("lit", lambda: P.canary.KIND),
        "version.forecast.kinds": ("lit", lambda: {k: getattr(P.forecast_eval, k) for k in (
            "EVAL_KIND", "ARM_KIND", "WATCH_EVAL_KIND", "REPEAT_KIND", "PRODUCTION_VARIANTS", "LATE_SUFFIX",
            "INSTRUMENT_SUFFIX", "RESCORE_KIND", "LEDGERS", "REPEAT_SOURCE_MODEL", "LUNA_REPEAT_MODEL")}),
        "version.forecast.repeat_sources": ("lit", lambda: {
            "MERGES_DIR": _rel_to_root(P, P.forecast_eval.MERGES_DIR),
            "LUNA_MERGES_DIR": _rel_to_root(P, P.forecast_eval.LUNA_MERGES_DIR)}),
        # models
        "model.MODELS": ("lit", lambda: mo.MODELS),
        "model.ROLES": ("lit", lambda: mo.ROLES),
        "model.UNSUPPORTED_PARAMS": ("lit", lambda: mo.UNSUPPORTED_PARAMS),
        "model.REASONING_EFFORTS": ("lit", lambda: mo.REASONING_EFFORTS),
        "model.PROBE_MODEL": ("lit", lambda: mo.PROBE_MODEL),
        "model.prices": ("lit", lambda: {"per_1m": P.usage.PRICES_USD_PER_1M,
                                         "cached_per_1m": P.usage.CACHED_INPUT_USD_PER_1M}),
        "model.output_ceilings": ("lit", lambda: {
            "gate": rel.MAX_OUTPUT_TOKENS, "story": rel.STORY_MAX_OUTPUT_TOKENS, "digest": de.MAX_OUTPUT_TOKENS,
            "masked_digest": me.MASKED_MAX_OUTPUT_TOKENS, "rewrite": me.REWRITE_MAX_OUTPUT_TOKENS,
            "alerts": P.alerts_ranker.MAX_OUTPUT_TOKENS, "calendar": P.calendar_ranker.MAX_OUTPUT_TOKENS,
            "outlook_tokens_per_call": P.outlook.OUTPUT_TOKENS_PER_CALL}),
        # prompt templates: exact bytes
        "prompt.scorer.checklist": ("text", lambda: ins.CHECKLIST_PROMPT),
        "prompt.scorer.checklist_previous": ("text", lambda: ins.CHECKLIST_PROMPT_PREVIOUS),
        "prompt.scorer.masked_country_label": ("lit", lambda: ins.MASKED_COUNTRY_LABEL),
        "prompt.scorer.event_date_sentence": ("lit", lambda: ins.EVENT_DATE_SENTENCE),
        "prompt.scorer.system_masked": ("text", lambda: P.prompt_for(ins.MASKED_COUNTRY_LABEL, RUN)),
        "prompt.scorer.system_named": ("text", lambda: P.prompt_for("Portugal", "2026-11-29")),
        "prompt.scorer.questions": ("obj", lambda: ins.QUESTIONS),
        "prompt.scorer.question_ids": ("lit", lambda: ins.QUESTION_IDS),
        "prompt.scorer.ledger_of_question": ("lit", lambda: ins.LEDGER_OF_QUESTION),
        "prompt.scorer.condition_flags": ("lit", lambda: ins.CONDITION_FLAGS),
        "prompt.scorer.ledger_fields": ("lit", lambda: ins.LEDGER_FIELDS),
        "prompt.scorer.event_directions": ("lit", lambda: ins.EVENT_DIRECTIONS),
        "prompt.gate.template": ("text", lambda: rel.RELEVANCE_PROMPT),
        "prompt.gate.example_ids": ("lit", lambda: rel.EXAMPLE_IDS),
        "prompt.story.template": ("text", lambda: rel.STORY_PROMPT),
        "prompt.digest.template": ("text", lambda: de.DIGEST_PROMPT),
        "prompt.masked_digest.mask_block": ("text", lambda: me.MASK_BLOCK),
        "prompt.masked_digest.template": ("text", lambda: me.MASKED_DIGEST_PROMPT),
        "prompt.rewrite.template": ("text", lambda: me.REWRITE_PROMPT),
        "prompt.outlook.template": ("text", lambda: oi.OUTLOOK_PROMPT),
        "prompt.outlook.system_filled": ("text", lambda: P.outlook_prompt_for("2026-11-29", "2 points on score_12m")),
        "prompt.outlook.variants": ("obj", lambda: P.outlook.OUTLOOK_VARIANTS),
        "prompt.outlook.no_open_items": ("lit", lambda: oi.NO_OPEN_ITEMS),
        "prompt.alerts_ranker.template": ("text", lambda: P.alerts_ranker.ALERTS_RANK_PROMPT),
        "prompt.alerts_ranker.topics": ("lit", lambda: P.alerts_ranker.ALERT_TOPICS),
        "prompt.alerts_ranker.severities": ("lit", lambda: P.alerts_ranker.ALERT_SEVERITIES),
        "prompt.calendar_ranker.template": ("text", lambda: P.calendar_ranker.CAL_RANK_PROMPT),
        "prompt.probe.template": ("text", lambda: oi.PROBE_PROMPT),
        "prompt.payload.ledger_questions": ("obj", lambda: P.payload_mod.LEDGER_QUESTIONS),
        # output schemas, in property order
        "schema.scorer.template": ("obj", lambda: ins.SCHEMA_TEMPLATE),
        "schema.scorer.for_ids": ("obj", lambda: P.build_checklist_schema(["a1", "a2", "a3"])),
        "schema.scorer.previous": ("obj", lambda: ins.PREVIOUS.schema(["a1"])),
        "schema.scorer.question_answer": ("obj", lambda: ins.QUESTION_ANSWER_SCHEMA),
        "schema.scorer.scheduled_event": ("obj", lambda: ins.SCHEDULED_EVENT_SCHEMA),
        "schema.scorer.event_date_constraint": ("lit", lambda: ins.EVENT_DATE_CONSTRAINT),
        "schema.outlook.template": ("obj", lambda: oi.OUTLOOK_SCHEMA_TEMPLATE),
        "schema.outlook.no_items": ("obj", lambda: P.build_outlook_schema([])),
        "schema.outlook.items": ("obj", lambda: P.build_outlook_schema(["w1", "w2", "w1", ""])),
        "schema.gate": ("obj", lambda: rel.RELEVANCE_SCHEMA),
        "schema.story": ("obj", lambda: P.story_schema(["s1", "s2", "s3"])),
        "schema.digest": ("obj", lambda: de.DIGEST_SCHEMA),
        "schema.masked_digest": ("obj", lambda: me.MASKED_DIGEST_SCHEMA),
        "schema.rewrite": ("obj", lambda: me.REWRITE_SCHEMA),
        "schema.calendar_ranker": ("obj", lambda: P.calendar_ranker.CAL_RANK_SCHEMA),
        "schema.alerts_ranker": ("obj", lambda: P.alerts_ranker.ALERTS_RANK_SCHEMA),
        "schema.probe": ("obj", lambda: oi.PROBE_SCHEMA),
        # the arithmetic constants and the rules around them
        "scoring.SCORING": ("canon", lambda: ins.SCORING),
        "scoring.OUTLOOK_SCORING": ("canon", lambda: oi.OUTLOOK_SCORING),
        "scoring.vote": ("lit", lambda: {"CALLS_PER_COUNTRY": ins.CALLS_PER_COUNTRY, "VOTE_CALLS": ins.VOTE_CALLS,
                                         "VOTE_MAX_CALLS": ins.VOTE_MAX_CALLS,
                                         "VOTE_MIN_ANSWERED": ins.VOTE_MIN_ANSWERED,
                                         "WEEKLY_CAP_USD": ins.WEEKLY_CAP_USD}),
        "scoring.validator": ("lit", lambda: {
            "COUNT_KEYS": P.validate_mod.COUNT_KEYS, "QUOTE_MATCH": P.validate_mod.QUOTE_MATCH,
            "QUOTE_MIN_WORDS": P.validate_mod.QUOTE_MIN_WORDS,
            "QUOTE_ORDERED_SHARE": P.validate_mod.QUOTE_ORDERED_SHARE,
            "ROUTINE_DEADLINE_PATTERNS": P.validate_mod.ROUTINE_DEADLINE_PATTERNS}),
        "scoring.outlook_validator": ("lit", lambda: {"COUNT_KEYS": P.outlook_validate_mod.COUNT_KEYS}),
        "scoring.coverage": ("lit", lambda: {"BODY_DEPTH": P.census.BODY_DEPTH,
                                             "COVERAGE_WEIGHTS": P.census.COVERAGE_WEIGHTS,
                                             "ALARM_DROP": P.census.ALARM_DROP}),
        # selection and retrieval
        "registry.selection": ("lit", lambda: {
            "ARTICLE_BUDGET": rel.ARTICLE_BUDGET, "FULL_TEXT_K": rel.FULL_TEXT_K,
            "BODY_INPUT_CHARS": rel.BODY_INPUT_CHARS, "INPUT_MODES": rel.INPUT_MODES,
            "T5_MAX_SELECTED": rel.T5_MAX_SELECTED, "STORY_TITLE_JACCARD": rel.STORY_TITLE_JACCARD,
            "LEDGERS": rel.LEDGERS, "LABELS": rel.LABELS, "EXCLUSIONS": rel.EXCLUSIONS, "TESTS": rel.TESTS,
            "RISK_AREAS": rel.RISK_AREAS, "LEDGER_OF_AREA": rel.LEDGER_OF_AREA,
            "BODY_CAP_CHARS": de.BODY_CAP_CHARS, "RETRY_CHARS": de.RETRY_CHARS,
            "WALL_MIN_CHARS": de.WALL_MIN_CHARS, "BODY_QUALITIES": de.BODY_QUALITIES}),
        "registry.retrieval": ("lit", lambda: {
            "THEMES": P.retrieval.THEMES, "THEME_QUERIES": P.retrieval.THEME_QUERIES, "DEPTH": P.retrieval.DEPTH,
            "WINDOW_DAYS": P.retrieval.WINDOW_DAYS, "COLLOQUIAL_CANDIDATES": P.retrieval.COLLOQUIAL_CANDIDATES,
            "QUERY_NAME_OVERRIDES": P.retrieval.QUERY_NAME_OVERRIDES}),
        "registry.supervisor": ("lit", lambda: {k: getattr(P.supervisor, k) for k in (
            "ETL_MAX_AGE_DAYS", "MAX_ETL_ATTEMPTS_PER_DAY", "ALERT_STALE_DAYS")}),
        # the roster and the indicators
        "registry.roster": ("lit", lambda: uc.COUNTRY_ROSTER),
        "registry.test_set": ("lit", lambda: uc.TEST_SET),
        "registry.monetary_regime": ("lit", lambda: uc.MONETARY_REGIME),
        "registry.indicator_maps": ("lit", lambda: {
            "LEDGERS": uc.LEDGERS, "INDICATORS": uc.INDICATORS, "EXTRA_INDICATORS": uc.EXTRA_INDICATORS,
            "CURATED_CODES": uc.CURATED_CODES, "CODE_BY_LABEL": uc.CODE_BY_LABEL,
            "CODE_BY_PANEL_COL": uc.CODE_BY_PANEL_COL, "NICE_NAME": uc.NICE_NAME, "UNITS": uc.UNITS,
            "IMF_RECENT_INDICATORS": uc.IMF_RECENT_INDICATORS}),
        "registry.inflation_source": ("lit", lambda: {
            "INFLATION_SOURCE_RULE": uc.INFLATION_SOURCE_RULE, "DATA_VERSION_FIELDS": uc.DATA_VERSION_FIELDS}),
        "registry.calendar": ("lit", lambda: {
            "FMP_CALENDAR_DAYS_AHEAD": uc.FMP_CALENDAR_DAYS_AHEAD, "CAL_RANK_HORIZON_DAYS": uc.CAL_RANK_HORIZON_DAYS,
            "CAL_RANK_WEEK_DAYS": uc.CAL_RANK_WEEK_DAYS, "ALERTS_TOP_N": uc.ALERTS_TOP_N,
            "FMP_IMPACT_TO_CODE": uc.FMP_IMPACT_TO_CODE, "FMP_CALENDAR_KEEP_IMPACTS": sorted(uc.FMP_CALENDAR_KEEP_IMPACTS),
            "FMP_CALENDAR_QUESTION_MAP": uc.FMP_CALENDAR_QUESTION_MAP, "FMP_CODE_ALIASES": uc.FMP_CODE_ALIASES,
            "FMP_CALENDAR_COUNTRIES": uc.FMP_CALENDAR_COUNTRIES,
            "calendar_batch_size": P.calendar_ranker._BATCH_SIZE,
            "alerts_summary_chars": P.alerts_ranker._SUMMARY_CHARS}),
        "registry.vintage": ("lit", lambda: {
            "SOURCE_PUBLISHED": P.vintage.SOURCE_PUBLISHED, "LAG_ESTIMATE": P.vintage.LAG_ESTIMATE,
            "FIRST_SEEN": P.vintage.FIRST_SEEN, "LAG_DAYS": P.vintage.LAG_DAYS,
            "CADENCE_DAYS": P.vintage.CADENCE_DAYS, "MAX_EXTRA_DAYS": P.vintage.MAX_EXTRA_DAYS}),
        "registry.gazetteer": ("canon", lambda: P.gazetteer.GAZETTEER),
        "registry.gazetteer.REPLACEMENT": ("lit", lambda: P.gazetteer.REPLACEMENT),
        "registry.gazetteer.SKIP_KEYS": ("lit", lambda: P.gazetteer.SKIP_KEYS),
        "registry.gazetteer.EXEMPT_PHRASES": ("lit", lambda: P.gazetteer.EXEMPT_PHRASES),
        "registry.gazetteer.needs_digit": ("lit", lambda: sorted(P.gazetteer._NEEDS_DIGIT)),
        "registry.exposure_cards": ("canon", lambda: rel.EXPOSURE_CARDS),
        "registry.blocked_domains": ("lit", lambda: sorted(P.blocked_domains())),
        # what the store writes and refuses
        "store.schema_constants": ("lit", lambda: {k: getattr(P.schema, k) for k in (
            "STAMPED_FIELDS", "OUTLOOK_STAMPED_FIELDS", "BODY_STATUSES", "ARTIFACT_KINDS", "WATCH_KINDS",
            "WATCH_STATUSES")}),
        "store.columns": ("lit", lambda: {k: sorted(v) if isinstance(v, (set, frozenset)) else v
                                          for k, v in ((n, getattr(P.store_mod, n)) for n in (
                                              "_ARTICLE_COLUMNS", "_ARTICLE_WRITTEN", "_SNAPSHOT_COLUMNS",
                                              "_JSON_COLUMNS", "_SERIES_COLUMNS", "_STAMP_COLUMNS",
                                              "_OUTLOOK_COLUMNS", "_OUTLOOK_JSON", "_WATCH_COLUMNS",
                                              "_WATCH_INSERTED", "_CALENDAR_COLUMNS"))}),
        "watch.constants": ("lit", lambda: {"WATCH_KINDS": oi.WATCH_KINDS, "WATCH_PROPOSED_KINDS": oi.WATCH_PROPOSED_KINDS,
                                            "WATCH_OUTCOMES": oi.WATCH_OUTCOMES, "WATCH_DIRECTIONS": oi.WATCH_DIRECTIONS,
                                            "OUTLOOK_DIRECTIONS": oi.OUTLOOK_DIRECTIONS}),
    }
    for k in ins.SCORING:
        t[f"scoring.SCORING.{k}"] = ("lit", lambda k=k: ins.SCORING[k])
    for k in oi.OUTLOOK_SCORING:
        t[f"scoring.OUTLOOK_SCORING.{k}"] = ("lit", lambda k=k: oi.OUTLOOK_SCORING[k])
    for qid in ins.QUESTION_IDS:
        t[f"prompt.scorer.question.{qid}"] = ("text", lambda qid=qid: ins.QUESTION_TEXT[qid])
    for code in uc.INDICATOR_REGISTRY:
        t[f"registry.indicator.{code}"] = ("lit", lambda code=code: uc.INDICATOR_REGISTRY[code])
    for role in mo.ROLES:
        t[f"model.params.{role}"] = ("lit", lambda role=role: _strip(P.spec_for(role).params()))
        t[f"model.client_kwargs.{role}"] = ("lit", lambda role=role: P.spec_for(role).client_kwargs(
            None, P.max_tokens_for(role)))
    return t


def _rel_to_root(P: SimpleNamespace, path: Path | str) -> str:
    """Return `path` relative to the project root, or as given if it is outside it."""
    try:
        return Path(path).resolve().relative_to(P.paths.PROJECT_ROOT).as_posix()
    except ValueError:
        return str(path)


# =============================================================================
# Encoding: what goes in the fixture for a value.
# =============================================================================

#: Keys dropped wherever they appear: they change per machine, per commit or
#: per wall-clock second, legitimately.
VOLATILE = {"git_sha", "libraries", "generated_at", "payload_tokens", "seconds", "hostname", "host"}


def _sha(text: str) -> str:
    """Return the sha256 hex digest of `text`."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _ordered(obj: Any) -> str:
    """Return `obj` as compact JSON in insertion order."""
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), default=str)


def _canon(obj: Any) -> str:
    """Return `obj` as compact JSON with sorted keys."""
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True, default=str)


def _lit(obj: Any) -> Any:
    """The value as JSON gives it back: tuples as lists, dates as strings."""
    return json.loads(_canon(obj))


def _text(s: str) -> dict[str, Any]:
    """Return the sha256 and length of a string's exact bytes."""
    return {"sha256": _sha(s), "chars": len(s)}


def _obj(o: Any) -> dict[str, Any]:
    """Return the hash of `o`'s JSON in insertion order."""
    return _text(_ordered(o))


def _canon_h(o: Any) -> dict[str, Any]:
    """Return the hash of `o`'s sorted-key JSON."""
    return _text(_canon(o))


def _strip(o: Any) -> Any:
    """Return `o` with every `VOLATILE` key dropped, at any depth."""
    if isinstance(o, dict):
        return {k: _strip(v) for k, v in o.items() if k not in VOLATILE}
    if isinstance(o, (list, tuple)):
        return [_strip(v) for v in o]
    return o


ENCODE = {"lit": _lit, "text": _text, "obj": _obj, "canon": _canon_h}


def _norm_sql(sql: str) -> str:
    """DDL as it runs: `--` comments removed, whitespace collapsed."""
    return " ".join("\n".join(line.split("--", 1)[0] for line in sql.splitlines()).split())


# =============================================================================
# Stored inputs (copies in fixtures/freeze/)
# =============================================================================

def _load(rel: str) -> Any:
    """Return the stored JSON input `rel`."""
    return support.load_json(_stored(rel))


def _load_jsonl(rel: str) -> list[dict[str, Any]]:
    """Return the stored JSONL input `rel`, one object per line."""
    return support.load_jsonl(_stored(rel))


STEP_COUNTRIES = ("HK", "KW", "PT", "RU", "TW", "US")


# =============================================================================
# Fakes at the boundaries
# =============================================================================

class ModelRecorder:
    """Stands in for `make_client`: records the client arguments and schema of
    every client built, and the messages of every call. Answers come from
    `script`: a parsed object, ``(finish_reason, parsed)``, an exception, or a
    callable given the messages."""

    def __init__(self) -> None:
        self.script: list[Any] = []
        self.calls: list[dict[str, Any]] = []
        self._current: dict[str, Any] = {}

    def make_client(self, spec: Any, *, api_key: str | None = None, max_tokens: int | None = None) -> Any:
        """Stand in for `client.make_client`: a client that records its arguments and schema."""
        kwargs = spec.client_kwargs(None, max_tokens)
        rec = self

        class Client:
            def with_structured_output(self, schema: Any = None, strict: Any = None, include_raw: Any = None,
                                       **kw: Any) -> Any:
                rec._current = {"client": kwargs, "schema": _obj(schema), "strict": strict,
                                "include_raw": include_raw}
                ctx = dict(rec._current)

                class Structured:
                    def invoke(self, messages: list[Any]) -> dict[str, Any]:
                        return rec._invoke(ctx, messages)
                return Structured()
        return Client()

    def _invoke(self, ctx: dict[str, Any], messages: list[Any]) -> dict[str, Any]:
        """Record the call and return (or raise) the next scripted answer."""
        self.calls.append({**ctx, "messages": [{"role": type(m).__name__, **_text(m.content)} for m in messages]})
        if not self.script:
            raise RuntimeError("freeze: the fake model has no scripted answer left")
        item = self.script.pop(0)
        if callable(item) and not isinstance(item, dict):
            item = item(messages)
        if isinstance(item, BaseException):
            raise item
        finish, parsed = item if isinstance(item, tuple) else ("stop", item)
        return {"parsed": copy.deepcopy(parsed), "raw": support.Raw(finish), "parsing_error": None}

    def take(self) -> list[dict[str, Any]]:
        """Return the calls recorded since the last take, and forget them."""
        out, self.calls = self.calls, []
        return out


class CacheRecorder:
    """`store.read_artifacts` / `write_artifacts`: records every key and
    version asked for, serves nothing."""

    def __init__(self) -> None:
        self.reads: list[dict[str, Any]] = []
        self.writes: list[dict[str, Any]] = []

    def read_artifacts(self, hashes: Any, *, kind: str, version: str, mode: str = "named",
                       country_iso2: str = "") -> dict[str, Any]:
        """Record the read; serve nothing."""
        self.reads.append({"hashes": list(hashes), "kind": kind, "version": version, "mode": mode,
                           "country_iso2": country_iso2})
        return {}

    def write_artifacts(self, rows: Any, *, kind: str, version: str, model: str, mode: str = "named",
                        country_iso2: str = "") -> int:
        """Record the keys and a hash of the payloads; return how many rows were given."""
        rows = list(rows)
        self.writes.append({"keys": [h for h, _ in rows], "payloads": _canon_h([p for _, p in rows]),
                            "kind": kind, "version": version, "model": model, "mode": mode,
                            "country_iso2": country_iso2})
        return len(rows)

    def take(self) -> dict[str, Any]:
        """Return the reads and writes recorded since the last take, and forget them."""
        out = {"reads": self.reads, "writes": self.writes}
        self.reads, self.writes = [], []
        return out


def _frozen_clock() -> type[dt.datetime]:
    """Return a `datetime` whose `now()` is `NOW`."""
    class Clock(dt.datetime):
        @classmethod
        def now(cls, tz: dt.tzinfo | None = None) -> dt.datetime:
            return NOW if tz is None else NOW.astimezone(tz)
    return Clock


def _harden(mp: pytest.MonkeyPatch) -> None:
    """The suite's no-network rule, for the module-scoped computation (which
    runs before conftest's per-test fixture) and for the recorder."""
    import socket

    import psycopg2
    from langchain_openai import ChatOpenAI

    from backend.util import db

    def refuse(what: str) -> Callable[..., NoReturn]:
        def _r(*a: Any, **kw: Any) -> NoReturn:
            raise RuntimeError(f"freeze: may not {what}")
        return _r
    for name in ("DATABASE_URL", "OPENAI_API_KEY",
                 "FMP_API_KEY", "CRAWLBASE_TOKEN", "CRAWLBASE_JS_TOKEN", "SERPAPI_API_KEY", "LANGSMITH_API_KEY",
                 "LANGCHAIN_API_KEY"):
        mp.delenv(name, raising=False)
    mp.setattr(socket.socket, "connect", refuse("open a socket"))
    mp.setattr(socket.socket, "connect_ex", refuse("open a socket"))
    mp.setattr(socket, "create_connection", refuse("open a socket"))
    mp.setattr(socket, "getaddrinfo", refuse("resolve a host"))
    mp.setattr(psycopg2, "connect", refuse("connect to Postgres"))
    mp.setattr(db, "connect", refuse("connect to a database"))
    mp.setattr(ChatOpenAI, "__init__", refuse("construct a model client"))


# =============================================================================
# Sample inputs (fixed, small)
# =============================================================================

def _body(seed: str, n: int) -> str:
    """Return `n` characters of fixed prose, marked with `seed` every seventeenth word."""
    words =("the ministry said on tuesday that the budget would pass with a narrow majority after "
             "weeks of talks between the coalition partners and the central bank warned about prices").split()
    out, i = [], 0
    while len(" ".join(out)) < n:
        out.append(words[i % len(words)] if i % 17 else f"{seed}{i}")
        i += 1
    return " ".join(out)[:n]


def _article(i: int, *, text_len: int = 2400, extra: str = "", **over: Any) -> dict[str, Any]:
    """Return a fixed fetched article `i`, `over` applied."""
    url =f"https://news.example/{i}"
    a = {"title": f"Parliament passes the 2027 budget, story {i}", "source": "Example Wire",
         "publisher_link": url, "link": url, "snippet": f"Short snippet {i} about the budget vote.",
         "published": "2026-11-26T08:00:00Z", "page_published_at": "2026-11-26",
         "text": (extra + " " + _body(f"w{i}", text_len)).strip() if text_len else "",
         "body_quality": "full"}
    a.update(over)
    return a


# =============================================================================
# Computed groups. Each returns {key: encoded value}.
# =============================================================================

def g_constants(P: SimpleNamespace, mp: pytest.MonkeyPatch) -> dict[str, Any]:
    """Every constant in `_constants`, encoded."""
    return {k: ENCODE[enc](get()) for k, (enc, get) in _constants(P).items()}


def g_run_versions(P: SimpleNamespace, mp: pytest.MonkeyPatch) -> dict[str, Any]:
    """The keys and values of the versions block a run stamps."""
    block = P.run_versions(scoring_model="m-score", digest_model="m-digest", gate_model="m-gate",
                           prompt_version="pv", digest_prompt_version="dv", relevance_prompt_version="rv",
                           seed=42, extra={"x": 1})
    return {"version.run_versions_block": _lit({"keys": list(block), "values": _strip(block)})}


def g_hash(P: SimpleNamespace, mp: pytest.MonkeyPatch) -> dict[str, Any]:
    """Cache keys, fingerprints and hashes on fixed inputs."""
    cases = {
        "plain": "Parliament passes the budget.",
        "nfc": "Café au lait",                      # decomposed e + accent -> NFC
        "whitespace": "  a\tb\n\nc d   e  ",
        "case": "US SANCTIONS LIFTED",
        "punctuation": "us sanctions lifted!",
        "empty": "",
        "unicode": "Zürich – “quotes” — 10 €",
    }
    out = {}
    for name, s in cases.items():
        out[f"hash.content_hash.{name}"] = _lit({"normalized": P.normalize(s), "hash": P.content_hash(s)})
    arts = {
        "body": _article(1),
        "no_body": _article(2, text_len=0),
        "not_article": _article(3, body_quality="not_article"),
        "long_body": _article(4, text_len=13000),
        "whitespace_title": _article(5, title="  Spaced   title  ", source="  Wire "),
    }
    for name, a in arts.items():
        for mode in P.relevance.INPUT_MODES:
            out[f"hash.gate_key.{name}.{mode}"] = _lit({
                "key": P.relevance_key(a, "PT", mode),
                "effective_mode": P.effective_input_mode(a, mode),
                "input_text": _text(P.article_input_text(a, mode))})
        out[f"hash.body_hash.{name}"] = _lit(P.body_hash(a))
        out[f"hash.masked_key.{name}"] = _lit(P.masked_key((a.get("title") or "").strip(),
                                                         (a.get("text") or "")[:P.digest.BODY_CAP_CHARS]))
    out["hash.gate_key.country_in_key"] = _lit([P.relevance_key(arts["body"], c) for c in ("PT", "ES")])
    out["hash.gate_prompt"] = _lit({mode: _text(P.gate_prompt("Portugal", "PT", arts["body"], mode, RUN))
                                    for mode in P.relevance.INPUT_MODES})
    out["hash.gate_prompt_no_date"] = _text(P.gate_prompt("Kuwait", "KW", _article(6, published=None,
                                                                                    page_published_at=None), "body", RUN))
    out["hash.gate_label_of"] = _lit([P.label_of(v) for v in (
        {"exclusion": "none", "test": "T1"}, {"exclusion": "E1", "test": "T1"}, {"exclusion": "none", "test": "none"},
        {"exclusion": "none"}, {})])
    out["hash.watch_item_id"] = _lit([
        P.watch_item_id("PT", "development", "Budget vote in parliament", dt.date(2026, 11, 23)),
        P.watch_item_id("PT", "development", "  budget VOTE, in parliament!! ", dt.date(2026, 11, 23)),
        P.watch_item_id("US", "calendar", "Nonfarm Payrolls", dt.date(2026, 12, 7))])
    out["hash.watch_normalize_title"] = _lit([P.normalize_title(t) for t in (
        "Budget vote — in Parliament!", "  A  b\tC ", "Élection présidentielle")])
    out["hash.watch_anchor_week"] = _lit([P.anchor_week(dt.date(2026, 11, d)) for d in (23, 26, 29, 30)])
    out["hash.seen_key"] = _lit([P.seen_key("FP.CPI.TOTL.ZG", "2025", "2.362"), P.seen_key("X", "n/a", None)])
    out["hash.sent_bytes_sample"] = _text(P.sent_bytes({"b": 1, "a": ["é", dt.date(2026, 1, 2)], "c": None}))
    out["hash.sent_sha256_sample"] = _lit(P.sent_sha256('{"a": 1}'))
    out["hash.headline_key"] = _lit([P.headline_key("Budget passes - Reuters", "Reuters"),
                                     P.headline_key("BUDGET passes!", "")])
    return out


def _step5d() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Return the stored step 5d data table and Kuwait's stored calls."""
    table =_load("step5d/data_table.json")["countries"]
    calls = _load_jsonl("step5d/calls/full_KW.jsonl")
    return table, calls


def _combine_summary(s: dict[str, Any]) -> dict[str, Any]:
    """Return a scoring's hash and its headline numbers."""
    return {"result": _canon_h(s), "score_12m": s["score_12m"], "score_3m": s["score_3m"],
            "ledger_ints": s["ledger_ints"], "composite": s["composite"]}


def g_arith_step5d(P: SimpleNamespace, mp: pytest.MonkeyPatch) -> dict[str, Any]:
    """The data half per country and `combine` on Kuwait's stored step 5d calls."""
    table, calls = _step5d()
    out = {}
    for iso2 in STEP_COUNTRIES:
        data = P.ledger_data_scores(table[iso2]["ledgers"])
        out[f"arith.data_half.{iso2}"] = _lit({"result": _canon_h(data), "data_scores": data["data_scores"],
                                               "unscored": sorted(data["unscored"]),
                                               "n_by_ledger": data["n_by_ledger"],
                                               "indicator_scores": {c: v["score"] for c, v in data["indicators"].items()}})
    kw = table["KW"]
    data = P.ledger_data_scores(kw["ledgers"])
    for row in calls:
        s = P.combine(answer=row["answer"], data=data,
                      article_ids=[a["id"] for a in row["scoring"]["article_weights"]],
                      run_date=dt.date.fromisoformat(kw["run_date"]))
        out[f"arith.kuwait_5d.call{row['i']:02d}"] = _lit(_combine_summary(s))
    return out


def g_arith_scales(P: SimpleNamespace, mp: pytest.MonkeyPatch) -> dict[str, Any]:
    """Every indicator's risk scale on fixed values."""
    xs = (-1000, -50, -2.5, -1, 0, 0.3, 1, 2, 2.362, 3.7, 10, 25, 33.3, 60, 99, 100, 250, 1e6)
    out = {}
    for code, spec in P.uc.INDICATOR_REGISTRY.items():
        if spec.get("risk_scale"):
            out[f"arith.scale.{code}"] = _lit([P.scale_value(code, x) for x in xs])
    return out


def _payload5e(iso2: str) -> dict[str, Any]:
    """Return the stored step 5e payload for `iso2`."""
    return _load(f"step5e/payload_{iso2}.json")


def _score_call(P: SimpleNamespace, rec: ModelRecorder, frozen: dict[str, Any], raw: dict[str, Any]) -> dict[str, Any]:
    """Return `score_country` on a stored payload, the fake model answering `raw`."""
    payload =frozen["payload"]
    ids = [a["id"] for a in payload["articles"]]
    rec.script.append(raw)
    return P.score_country(iso2=frozen["iso2"], payload=payload, article_ids=ids, spec=P.spec_for("scorer"),
                           api_key="freeze-fake-key", run_date=dt.date.fromisoformat(frozen["run_date"]),
                           country_label=P.instrument.MASKED_COUNTRY_LABEL, masked=True)


def _validated(scored: dict[str, Any]) -> dict[str, Any]:
    """Return what the freeze keeps of one scored call: hashes, counts, levels and stamps."""
    ans =scored["answer"]
    return {"answer": _canon_h(ans), "violations": _canon_h(scored["violations"]), "counts": scored["counts"],
            "levels": {q: v["level"] for q, v in ans["questions"].items()},
            "events": len(ans.get("scheduled_events") or []), "badge": scored["badge"],
            "prompt_version": scored["prompt_version"], "instrument": scored["instrument"],
            "sent_sha256": scored["sent_sha256"], "failed": scored["failed"]}


def _kw_merges() -> dict[int, list[dict[str, Any]]]:
    """Return Kuwait's stored step 6 calls grouped by merge, in call order."""
    merges:dict[int, list[dict[str, Any]]] = defaultdict(list)
    for r in _load_jsonl("step6/scorer_low/calls/new_masked_KW.jsonl"):
        merges[r["merge_i"]].append(r)
    return {m: sorted(rows, key=lambda r: r["k_in_merge"]) for m, rows in sorted(merges.items())}


def g_arith_step6(P: SimpleNamespace, mp: pytest.MonkeyPatch) -> dict[str, Any]:
    """The canary path on stored calls: raw answer -> score_country (validator)
    -> run_scoring (the vote) -> combine; then carry-forward and the canary."""
    rec = ModelRecorder()
    mp.setattr(*P.patch_make_client, rec.make_client)
    frozen = _payload5e("KW")
    ids = [a["id"] for a in frozen["payload"]["articles"]]
    as_of = dt.date.fromisoformat(frozen["run_date"])
    out: dict[str, Any] = {}
    merged_scorings = {}
    for m, rows in _kw_merges().items():
        for r in rows:
            out[f"arith.validate.kw_m{m}_k{r['k_in_merge']}"] = _lit(_validated(_score_call(P, rec, frozen, r["raw"])))
        rec.take()
        script = [r["raw"] for r in rows]

        def call(i: int, script: list[Any] = script) -> dict[str, Any]:
            return _score_call(P, rec, frozen, script[i])
        result = P.run_scoring(call)
        rec.take()
        s = P.combine(answer=result["answer"], data=frozen["data"], article_ids=ids, run_date=as_of, history=None)
        merged_scorings[m] = s
        out[f"arith.vote.kw_m{m}"] = _lit({"merge": result["merge"], "answer": _canon_h(result["answer"]),
                                           "calls_made": len(result["calls"]),
                                           "levels": {q: v["level"] for q, v in result["answer"]["questions"].items()}})
        out[f"arith.combine.kw_m{m}"] = _lit(_combine_summary(s))
    # The vote's other branch on the same answers: the median of three.
    first = [P.validate(r["raw"], article_ids=ids, run_date=as_of,
                        texts=P.article_texts(frozen["payload"]),
                        title_only=P.title_only_ids(frozen["payload"]))["answer"] for r in _kw_merges()[0]]
    out["arith.merge_answers.kw_m0_first3"] = _lit(_canon_h(P.merge_answers(first[:3])))
    out["arith.vote_final.kw_m0"] = _lit(_canon_h(P.vote_merge(first, final=True)))
    out["arith.vote_four.kw_m0"] = _lit(_canon_h(P.vote_merge(first[:4])))

    # Carry-forward: Kuwait's step 5d answer with nulls, carried from the
    # stored merges as earlier weeks (one too old, one under other questions).
    table, calls = _step5d()
    data5d = P.ledger_data_scores(table["KW"]["ledgers"])
    run5d = dt.date(2026, 11, 29)
    stamp = P.pipeline.SCORING_SPEC.stamp()
    history = [
        {"run_date": run5d - dt.timedelta(days=7), "scoring_params": stamp, "manifest": {"scoring": merged_scorings[0]}},
        {"run_date": (run5d - dt.timedelta(days=14)).isoformat(), "scoring_model": "gpt-4o-2024-08-06",
         "manifest": {"scoring": merged_scorings[1]}},
        {"run_date": run5d - dt.timedelta(days=21), "manifest": {"scoring": {**merged_scorings[2], "questions_version": "old"}}},
        {"run_date": run5d - dt.timedelta(days=90), "manifest": {"scoring": merged_scorings[3]}},
        {"run_date": run5d, "manifest": {"scoring": merged_scorings[4]}},
    ]
    row = next(r for r in calls if r["i"] == 0)
    s = P.combine(answer=row["answer"], data=data5d, article_ids=[a["id"] for a in row["scoring"]["article_weights"]],
                  run_date=run5d, history=history)
    out["arith.carry_forward.kuwait_5d_call00"] = _lit({**_combine_summary(s), "carry": s["carry"],
                                                        "carry_log": s["carry_log"]})
    out["arith.event_adjustment"] = _lit(P.event_adjustment([
        {"direction": "up", "event": "a"}, {"direction": "up"}, {"direction": "down"}, {"direction": "unclear"},
        {"direction": "up"}, {"direction": "up"}, {"direction": "up"}, {"direction": "sideways"}]))

    # The weekly canary, on its own frozen payload and reference.
    spec = P.spec_for("scorer")
    mp.setattr(*P.patch_canary_references, {spec.tag(): {
        "payload": _stored("step5e/payload_KW.json"),
        "reference": _stored("step6/scorer_low/reference_KW.json"), "tolerance": 1}})
    rec.script = [r["raw"] for r in _kw_merges()[0]]
    mp.setenv("OPENAI_API_KEY", "freeze-fake-key")   # fake: make_client is the recorder
    row = P.run_canary(spec, P.usage.Meter(), RUN, write=False)
    rec.take()
    keep = {k: v for k, v in row.items() if k not in ("reference_file", "spend_usd", "calls", "spec")}
    out["arith.canary"] = _lit({"row": _canon_h(_strip(keep)), "status": row["status"],
                                "score_12m": row.get("score_12m"), "diff": row.get("diff"), "k": row.get("k"),
                                "line": row.get("line"), "calls": _canon_h(_strip(row.get("calls")))})
    return out


def g_validator_samples(P: SimpleNamespace, mp: pytest.MonkeyPatch) -> dict[str, Any]:
    """The validator's quote match and routine-deadline rule on fixed text."""
    texts = ["The finance minister said the new levy would raise 3 billion before the vote on 2026-12-14.",
             "Officials confirmed the “central bank will hold rates” — for now."]
    quotes = ["new levy would raise 3 billion", "central bank will hold rates", "hold rates",
              "The finance minister said", "levy raise 3 billion", ""]
    deadlines = ["tax filing deadline", "the annual budget submission", "a snap election",
                 "quarterly GDP release", "end of the fiscal year", "court ruling on the merger"]
    return {
        "arith.validator.quote_found": _lit({q: P.quote_found(q, texts) for q in quotes}),
        "arith.validator.routine_deadline": _lit({d: P.is_routine_deadline(d) for d in deadlines}),
    }


def g_payload_step5e(P: SimpleNamespace, mp: pytest.MonkeyPatch) -> dict[str, Any]:
    """The serialized masked scorer payload of each step 5e payload, both as
    `sent_bytes` gives it and as `score_country` actually sends it."""
    rec = ModelRecorder()
    mp.setattr(*P.patch_make_client, rec.make_client)
    out = {}
    for iso2 in STEP_COUNTRIES:
        frozen = _payload5e(iso2)
        sent = P.sent_bytes(frozen["payload"])
        out[f"payload.step5e.{iso2}.sent"] = _lit({**_text(sent), "sha256_matches_stored": P.sent_sha256(sent) == frozen["payload_sha256"]})
        scored = _score_call(P, rec, frozen, support.raw_answer(RUN))
        (call,) = rec.take()
        out[f"payload.step5e.{iso2}.scorer_call"] = _lit({
            **call, "user_is_sent_bytes": call["messages"][1]["sha256"] == _sha(sent),
            "validated": _validated(scored)})
    return out


def _step6_week(P: SimpleNamespace, iso2: str) -> tuple[dict[str, Any], dt.date, list[dict[str, Any]],
                                                         dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Return the run side of a stored step 6 week, as test_replay assembles it.

    Returns:
        The stored file, its run date, the selected items, the gate, the pool report and the coverage.
    """
    stored = _load(f"step6/digest_none/payload_{iso2}.json")
    p = stored["payload"]
    run_date = dt.date.fromisoformat(stored["run_date"])
    meta = {m["id"]: m for m in stored["articles_meta"]}
    full = {f["id"]: f for f in p["full_texts"]}
    items = []
    for a in p["articles"]:
        m = meta[a["id"]]
        length = full[a["id"]]["chars_read"] if a["id"] in full else 800
        items.append({
            "publisher_link": m["url"], "link": m["url"], "title": m["title"], "source": m["publisher"],
            "published": a["published"], "page_published_at": a["published"], "themes": a["themes"],
            "relevance": {"ledgers": a["ledgers"]}, "body_status": a["body_status"],
            "body_quality": m.get("body_quality"),
            "text": (f"stand-in body for {a['id']} " * 400)[:length],
            "body_chars_original": full[a["id"]]["chars_original"] if a["id"] in full else length,
            "digest": {**a["digest"], "body_quality": m.get("body_quality")},
            "masked_digest": {**a["digest"], "masked_title": a["title"]},
            "masked_title": a["title"],
            **({"masked_text": full[a["id"]]["text"]} if a["id"] in full else {}),
        })
    cov = p["article_coverage"]
    gate = {"selected": items, "per_theme": cov["selected_per_theme"], "per_ledger": cov["selected_per_ledger"],
            "counts": {"eligible": cov["passed_the_gate"], "selected": cov["selected"], "budget": cov["budget"],
                       "rejected_by_label": {}}}
    pool_report = {"per_theme": {k: 0 for k in cov["selected_per_theme"]}, "fetched": cov["candidates_fetched"]}
    coverage = {k: v for k, v in p["evidence_coverage_components"].items() if k != "note"}
    return stored, run_date, items, gate, pool_report, coverage


def g_payload_step6(P: SimpleNamespace, mp: pytest.MonkeyPatch) -> dict[str, Any]:
    """The scorer payload built offline from stored step 6 parts, and rebuilt
    by `reconstruct` from the rows the run would have stored."""
    out = {}
    for iso2 in STEP_COUNTRIES:
        stored, run_date, items, gate, pool_report, coverage = _step6_week(P, iso2)
        kw = dict(structural=P.structural_for_country(iso2), economics={}, pool_report=pool_report, gate=gate,
                  coverage=coverage, full_text_k=P.relevance.FULL_TEXT_K,
                  body_cap_chars=P.digest.BODY_CAP_CHARS, as_of=run_date, window_days=P.retrieval.WINDOW_DAYS)
        name = P.uc.COUNTRY_NAME_BY_ISO2[iso2]
        masked = P.build_scoring_payload(iso2, name, mode="masked", **kw)
        named = P.build_scoring_payload(iso2, name, mode="named", **kw)
        sent = P.sent_bytes(masked)
        rows = {r["content_sha256"]: r for r in P.article_rows(items)}
        cap = P.digest.BODY_CAP_CHARS
        caches = {
            ("digest", "named"): {P.body_hash(a): a["digest"] for a in items},
            ("digest", "masked"): {P.masked_key(a["title"].strip(), a["text"][:cap]): a["masked_digest"] for a in items},
            ("rewrite", "masked"): {P.body_hash(a): {"text": a["masked_text"]} for a in items if "masked_text" in a},
        }
        versions = {"scorer_input": "masked", "masked_publishers": False, "digest_cache_version": "dv",
                    "masked_digest_cache_version": "mv", "rewrite_cache_version": "rv"}
        manifest = {
            "selected": [{"id": a["id"], "url": a["publisher_link"], "content_sha256": P.body_hash(a),
                          "body_status": a["body_status"], "body_quality": a["body_quality"], "title": a["title"],
                          "themes": a["themes"]} for a in items],
            "indicators": [],
            "census": {"versions": versions, "mask": {"fallback_digests": 0, "fallback_texts": 0},
                       "articles": {"gate_labels": [{"url": a["publisher_link"], "ledgers": a["relevance"]["ledgers"]}
                                                    for a in items],
                                    "per_theme_selected": gate["per_theme"], "per_ledger_selected": gate["per_ledger"],
                                    "per_theme_fetched": pool_report["per_theme"], "fetched": pool_report["fetched"],
                                    "passed_gate": gate["counts"]["eligible"], "selected": gate["counts"]["selected"],
                                    "budget": gate["counts"]["budget"]}},
        }
        snapshot = {"manifest": manifest, "prompt_version": P.instrument.PROMPT_VERSION,
                    "payload_fingerprint": P.fingerprint_from_manifest(manifest),
                    "coverage_components": coverage, "scorer_input_sha256": P.sent_sha256(sent)}
        by_url = {r["url"]: r for r in rows.values()}

        def read_artifacts(hashes: Any, *, kind: str, version: str, mode: str = "named", country_iso2: str = "",
                           caches: dict[tuple[str, str], dict[str, Any]] = caches) -> dict[str, Any]:
            table = caches.get((kind, mode), {})
            return {h: table[h] for h in hashes if h in table}
        mp.setattr(P.store, P.STORE["read_articles_by_hash"], lambda hashes, rows=rows: {h: rows[h] for h in hashes if h in rows})
        mp.setattr(P.store, P.STORE["read_articles"], lambda urls, by_url=by_url: {u: by_url[u] for u in urls if u in by_url})
        mp.setattr(P.store, P.STORE["read_artifacts"], read_artifacts)
        built = P.rebuild_payload(iso2, run_date, snapshot=snapshot)
        rebuilt = P.sent_bytes(built["payload"])
        out[f"payload.step6.{iso2}.masked"] = _lit({**_text(sent), "leaks": P.payload_leaks(iso2, masked)})
        out[f"payload.step6.{iso2}.named"] = _text(P.sent_bytes(named))
        out[f"payload.step6.{iso2}.article_rows"] = _canon_h(_strip(list(rows.values())))
        out[f"payload.step6.{iso2}.manifest_fingerprint"] = _lit(snapshot["payload_fingerprint"])
        out[f"payload.step6.{iso2}.rebuilt"] = _lit({
            "source": built["source"], "same_bytes": rebuilt == sent, "sent_sha256": built["sent_sha256"],
            "checks": [[c["check"], c["ok"]] for c in built["checks"]], "ok": built["ok"]})
    return out


def g_census(P: SimpleNamespace, mp: pytest.MonkeyPatch) -> dict[str, Any]:
    """The census and the payload fingerprint for two stored step 6 weeks."""
    table, _ = _step5d()
    out = {}
    for iso2 in ("KW", "PT"):
        _, run_date, items, gate, pool_report, _ = _step6_week(P, iso2)
        econ = {"ledgers": table[iso2]["ledgers"], "resolution": table[iso2]["resolution"]}
        census = P.build_census(iso2, run_date, economics=econ, pool_report=pool_report, gate=gate,
                                digests={"generated": 3, "cached": 2, "truncated_retry": 1, "failed": 0},
                                versions={"prompt_version": "pv"}, budget=P.relevance.ARTICLE_BUDGET)
        out[f"payload.census.{iso2}"] = _lit({"census": _canon_h(_strip(census)),
                                              "evidence_coverage": census["evidence_coverage"],
                                              "payload_fingerprint": census["payload_fingerprint"],
                                              "coverage_components": census["coverage_components"]})
        out[f"hash.payload_fingerprint.{iso2}"] = _lit(P.payload_fingerprint(econ, items))
    return out


def g_calls(P: SimpleNamespace, mp: pytest.MonkeyPatch) -> dict[str, Any]:
    """Every model call but the scorer's and the outlook's (below), driven
    through the fake client: what is sent, under which schema and client
    arguments, which cache keys are read and written, and what comes back."""
    rec, cache = ModelRecorder(), CacheRecorder()
    mp.setattr(*P.patch_make_client, rec.make_client)
    mp.setattr(P.store, P.STORE["read_artifacts"], cache.read_artifacts)
    mp.setattr(P.store, P.STORE["write_artifacts"], cache.write_artifacts)
    out: dict[str, Any] = {}

    # The gate: one relevant, one irrelevant, one read as a snippet.
    arts = [_article(1), _article(2, text_len=0), _article(3, body_quality="not_article")]
    rec.script = [
        {"what_happened": "The budget passed.", "exclusion": "none", "test": "T1", "high_impact_event": True,
         "ledger": "friction", "reason": "a fiscal decision"},
        {"what_happened": "A match.", "exclusion": "E1", "test": "none", "high_impact_event": False,
         "ledger": "none", "reason": "sport"},
        {"what_happened": "A protest.", "exclusion": "none", "test": "T3", "high_impact_event": False,
         "ledger": "order_security", "reason": "unrest"},
    ]
    got = P.classify(arts, "Portugal", "PT", run_date=RUN, api_key="freeze-fake-key", mode="masked")
    out["call.gate"] = _lit({"calls": rec.take(), "cache": cache.take(), "result": got})

    # The story check: three items, two of one story; then an unreadable answer.
    items = [{"what_happened": "The budget passed.", "title": "Budget passes"},
             {"what_happened": "Parliament approved the budget.", "title": "Budget approved"},
             {"what_happened": "", "title": "Protest in the capital"}]
    rec.script = [{"same_story_as": {"s1": "s1", "s2": "s1", "s3": "s3"}}, {"same_story_as": {"s1": "s9"}}]
    first = P.story_clusters(items, "Portugal", api_key="freeze-fake-key")
    fallback = P.story_clusters(items, "Portugal", api_key="freeze-fake-key")
    out["call.story"] = _lit({"calls": rec.take(), "result": first, "fallback": fallback})

    # The digest, with the length retry on the second article.
    digest = {"what_happened": "The budget passed.", "institutions": ["parliament"], "direction": "mixed",
              "numbers": ["EUR 3 billion"], "body_quality": "full"}
    rec.script = [digest, ("length", None), digest]
    got = P.digest_articles([_article(1, text_len=13000), _article(2), _article(3, text_len=0)],
                            api_key="freeze-fake-key")
    out["call.digest"] = _lit({"calls": rec.take(), "cache": cache.take(), "result": got})
    rec.script = [("length", None), ("length", None)]
    out["call.digest_both_truncated"] = _lit({"result": P.digest_text(_body("x", 13000), api_key="freeze-fake-key"),
                                              "calls": rec.take()})

    # The masked digest: a leak, regenerated naming the terms, then redacted by code.
    leak = {**digest, "what_happened": "The Lisbon parliament passed the Portuguese budget.",
            "masked_title": "Lisbon passes the budget", "numbers": ["€3 billion"]}
    still = {**leak, "what_happened": "The Portuguese parliament passed the budget.", "masked_title": "Budget passes"}
    clean = {**digest, "masked_title": "Parliament passes the budget", "numbers": ["3 billion in local currency"]}
    rec.script = [leak, still, clean]
    got = P.masked_digest_articles([_article(1, extra="In Lisbon,"), _article(2), _article(3, text_len=0)],
                                   iso2="PT", country_name="Portugal", api_key="freeze-fake-key")
    out["call.masked_digest"] = _lit({"calls": rec.take(), "cache": cache.take(), "result": got})

    # The rewrite: an echoed frame stripped, a surviving term replaced by code.
    rec.script = [{"text": "HEADLINE:\nBudget passes\n\nARTICLE:\nIn Lisbon the parliament passed the budget."},
                  {"text": "The parliament passed the budget."}]
    got = P.rewrite_full_texts([_article(1, extra="In Lisbon,"), _article(2), _article(3, text_len=0)],
                               iso2="PT", country_name="Portugal", api_key="freeze-fake-key")
    out["call.rewrite"] = _lit({"calls": rec.take(), "cache": cache.take(), "result": got})

    # The two rankers, with their clocks fixed.
    mp.setattr(*P.patch_alerts_clock, _frozen_clock())
    mp.setattr(*P.patch_calendar_clock, _frozen_clock())
    pool = [{"country_iso2": "PT", "country_name": "Portugal", "url": "https://news.example/1", "title": "Budget passes",
             "source": "Wire", "published_at": dt.datetime(2026, 11, 27, 9, 0), "summary": _body("s", 400), "image": None},
            {"country_iso2": "US", "country_name": "United States", "url": "https://news.example/2",
             "title": "Fed holds", "source": "Wire", "published_at": "2026-11-28T10:00:00Z", "summary": "Rates held."},
            {"country_iso2": "KW", "country_name": "Kuwait", "url": " ", "title": "No url", "summary": ""}]
    rec.script = [{"alerts": [{"id": "g2", "importance": 0.9, "topic": "Macro", "severity": "Caution", "rationale": "Fed"},
                              {"id": "g1", "importance": 1.7, "topic": "Politics", "severity": "Watch", "rationale": "budget"},
                              {"id": "g9", "importance": 0.5, "topic": "Macro", "severity": "Watch", "rationale": "unknown"}]}]
    got = P.rank_global_alerts(copy.deepcopy(pool), api_key="freeze-fake-key")
    out["call.alerts_ranker"] = _lit({"calls": rec.take(), "result": _strip(got)})
    events = [{"_rank_id": "e1", "event_time": "2026-11-30T13:30:00Z", "country_name": "United States",
               "event": "Nonfarm Payrolls", "importance": "High"},
              {"_rank_id": "e2", "event_time": dt.datetime(2026, 12, 9, 8, 0), "country_name": "Portugal",
               "event": "CPI YoY", "importance": "Medium"},
              {"_rank_id": "e3", "event_time": None, "country_name": "Kuwait", "event": "Holiday", "importance": "Low"}]
    rec.script = [lambda msgs: {"rankings": [{"id": "e1", "importance": 0.8, "rationale": "jobs"},
                                             {"id": "e3", "importance": -1, "rationale": "holiday"}]},
                  lambda msgs: {"rankings": [{"id": "e2", "importance": 0.4, "rationale": "prices"}]}]
    got = P.rank_calendar_events(copy.deepcopy(events), api_key="freeze-fake-key")
    out["call.calendar_ranker"] = _lit({"calls": rec.take(), "result": got})
    return out


# --- the outlook, on a fixed database state ----------------------------------

def _outlook_state(P: SimpleNamespace) -> dict[str, Any]:
    """One country's database as the outlook reads it: built from the stored
    step 6 Kuwait week and merges, with fixed dates around RUN."""
    frozen = _payload5e("KW")
    merges = _kw_merges()
    ids = [a["id"] for a in frozen["payload"]["articles"]]
    as_of = dt.date.fromisoformat(frozen["run_date"])
    rec = ModelRecorder()
    scorings = []
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(*P.patch_make_client, rec.make_client)
        for m in (0, 1):
            script = [r["raw"] for r in merges[m]]
            result = P.run_scoring(lambda i, script=script: _score_call(P, rec, frozen, script[i]))
            scorings.append(P.combine(answer=result["answer"], data=frozen["data"], article_ids=ids,
                                      run_date=as_of, history=None))
    stored6 = _load("step6/digest_none/payload_KW.json")
    selected = [{"id": m["id"], "url": m["url"], "themes": ["order"], "body_status": m["body_status"]}
                for m in stored6["articles_meta"]]
    articles = {m["url"]: {"title": m["title"], "published_at": m["published"]} for m in stored6["articles_meta"]}

    def snap(run_date: dt.date, s: dict[str, Any], params: str) -> dict[str, Any]:
        return {"run_date": run_date, "score_12m": s["score_12m"], "score_3m": s["score_3m"],
                "friction_score": s["ledger_ints"]["friction"], "order_score": s["ledger_ints"]["order"],
                "information_score": s["ledger_ints"]["information"], "edge_score": s["ledger_ints"]["edge"],
                "condition_flags": s["condition_flags"], "bullet_summary": s["bullet_summary"],
                "evidence_coverage": 0.71, "payload_fingerprint": "f" * 64, "scoring_params": params,
                "manifest": {"selected": selected, "indicators": [
                    {"code": c, "as_of": "2026-09-27"} for c in s["indicators"]], "scoring": s}}
    stamp = P.pipeline.SCORING_SPEC.stamp()
    current = snap(RUN, scorings[0], stamp)
    previous = snap(RUN - dt.timedelta(days=28), {**scorings[1], "score_12m": 37, "score_3m": 38,
                                                  "indicators": {k: {**v, "value": (v.get("value") or 0) - 0.5}
                                                                 for k, v in scorings[1]["indicators"].items()}},
                    "gpt-4o-2024-08-06;temperature=0.0;seed=42;budget=0;endpoint=chat")
    series = [{"run_date": RUN - dt.timedelta(days=d), "score_12m": 40 - d // 28, "score_3m": 41 - d // 28,
               "friction_score": 30, "order_score": 45, "information_score": 50 + d // 28, "edge_score": 36}
              for d in (84, 56, 28, 0)]
    watch_items = [
        {"item_id": "w-dev-1", "kind": "development", "title": "Budget talks in parliament",
         "title_masked": "Budget talks in [a city]", "due_date": None, "window_end": RUN + dt.timedelta(days=42),
         "question": "F1", "expected_direction": "up", "importance": 0.61, "first_seen_run_date": RUN - dt.timedelta(days=14),
         "last_seen_run_date": RUN - dt.timedelta(days=7), "seen_count": 2},
        {"item_id": "w-cal-1", "kind": "calendar", "title": "CPI YoY", "due_date": RUN + dt.timedelta(days=9),
         "window_end": RUN + dt.timedelta(days=23), "question": "F2", "expected_direction": "unclear",
         "importance": 0.5, "first_seen_run_date": RUN - dt.timedelta(days=7),
         "last_seen_run_date": RUN - dt.timedelta(days=7), "seen_count": 1},
    ]
    calendar = [{"event_id": "ev-1", "event_time": dt.datetime(2026, 12, 8, 7, 0), "event": "CPI YoY",
                 "importance": "m", "estimate": 2.1, "previous": 2.3}]
    prev_outlook = {"run_date": RUN - dt.timedelta(days=28), "horizon_4w": {"direction": "up", "score_low": 36,
                    "score_high": 41, "p_band": {"low": 0.1, "elevated": 0.85, "high": 0.05}},
                    "horizon_12w": {"direction": "flat", "score_low": 34, "score_high": 43,
                                    "p_band": {"low": 0.15, "elevated": 0.8, "high": 0.05}},
                    "ledger_direction": {"friction": "flat", "order": "up", "information": "flat", "edge": "flat"},
                    "drivers": [], "base_case": "Steady.", "upside_risk": "", "downside_risk": "",
                    "headed_text": "4w: 36-41, up, budget", "confidence": 0.6, "key_uncertainties": [],
                    "changes_since_last": "first outlook"}
    fe = P.forecast_eval
    diagnostics = {
        fe.EVAL_KIND: [{"variant": "4w", "payload": {"realized_run_date": RUN.isoformat(), "realized": {"score_12m": 40},
                                                       "range_hit": True, "direction_hit": True,
                                                       "abs_error_to_midpoint": 1.5, "brier": 0.04,
                                                       "ledger_direction_hits": {"order": True}}},
                       {"variant": "4w-late", "payload": {"realized_run_date": RUN.isoformat()}}],
        "rescore": [{"payload": {"diff": {"score_12m": {"delta": -2}}}}, {"payload": {"diff": {"score_12m": {"delta": 4}}}},
                    {"payload": {}}],
        fe.REPEAT_KIND: [
            {"model": "gpt-6-luna", "variant": "step6-luna", "payload": {"n": 5, "score_12m": [40, 40, 40, 40, 40],
             "ledgers": {"friction": [30, 30, 31, 30, 30], "order": [45, 45, 45, 45, 45]}}},
            {"model": "gpt-6-luna", "variant": "step6-luna", "payload": {"n": 5, "score_12m": [52, 53, 52, 52, 54],
             "ledgers": {"friction": [50, 51, 50, 50, 50]}}},
            {"model": "gpt-4o-2024-08-06", "variant": "step5e-new_masked", "payload": {"n": 5, "score_12m": [30, 33]}}],
    }
    roster = [{"country_iso2": c, "run_date": RUN - dt.timedelta(days=d), "score_12m": base + (d * k) % 7}
              for c, base, k in (("KW", 40, 1), ("PT", 30, 2), ("US", 35, 3)) for d in (0, 28, 56, 84)]
    return {"current": current, "previous": previous, "series": series, "articles": articles,
            "watch_items": watch_items, "calendar": calendar, "prev_outlook": prev_outlook,
            "diagnostics": diagnostics, "roster": roster, "selected": selected}


def _fake_outlook_store(P: SimpleNamespace, mp: pytest.MonkeyPatch, state: dict[str, Any],
                        written: dict[str, Any]) -> None:
    """Serve the outlook's reads from `state` and collect its writes in `written`."""
    S = P.STORE

    def read_diagnostics(*, kind: str, variant: str | None = None, country_iso2: str | None = None,
                         run_date: Any = None, model: str | None = None) -> list[dict[str, Any]]:
        return copy.deepcopy(state["diagnostics"].get(kind, []))

    def read_calendar_events(country_code: str, *, start: Any, end: Any, importance: Any = ("h", "m"),
                             created_before: Any = None) -> list[dict[str, Any]]:
        return copy.deepcopy(state["calendar"]) if tuple(importance) == ("h", "m") else []

    fakes = {
        "read_snapshot": lambda iso2, d: copy.deepcopy(state["current"]) if d == RUN else None,
        "read_recent_snapshots": lambda iso2, before=None, limit=4: copy.deepcopy([state["current"], state["previous"]]),
        "read_snapshot_series": lambda iso2, since=None, until=None: copy.deepcopy(state["series"]),
        "read_articles": lambda urls: {u: state["articles"][u] for u in urls if u in state["articles"]},
        "read_watch_items": lambda iso2, status=None, first_seen_until=None: copy.deepcopy(state["watch_items"]),
        "read_latest_artifact": lambda kind, mode="named", country_iso2="", created_before=None: {
            "content_sha256": "1" * 64, "payload": {"text": "Over 3 matured production outlooks: ranges hit 67%."}},
        "read_diagnostics": read_diagnostics,
        "read_calendar_events": read_calendar_events,
        "read_latest_outlook": lambda iso2, before=None: copy.deepcopy(state["prev_outlook"]),
        "read_roster_scores": lambda until=None: copy.deepcopy(state["roster"]),
        "read_outlook": lambda iso2, d: None,
        "write_outlook": lambda row: written.setdefault("outlook", []).append(row),
        "write_diagnostic": lambda **kw: written.setdefault("diagnostic", []).append(kw),
    }
    for name, fn in fakes.items():
        mp.setattr(P.store, S[name], fn)


def _outlook_answer(state: dict[str, Any]) -> dict[str, Any]:
    """Return a fixed outlook answer citing the state's first selected article."""
    first_id = state["selected"][0]["id"]
    return {
        "drivers": [{"question": "O2", "ledger": "order", "direction": "up", "why": "Parliament stand-off.",
                     "evidence": [first_id]},
                    {"question": "F1", "ledger": "friction", "direction": "flat", "why": "Budget passes.",
                     "evidence": ["a99"]}],
        "ledger_direction": {"friction": "flat", "order": "up", "information": "flat", "edge": "flat"},
        "horizon_4w": {"direction": "up", "score_low": 39, "score_high": 44,
                       "p_band": {"low": 0.05, "elevated": 0.9, "high": 0.05}},
        "horizon_12w": {"direction": "flat", "score_low": 36, "score_high": 45,
                        "p_band": {"low": 0.1, "elevated": 0.8, "high": 0.2}},
        "key_uncertainties": ["Whether the coalition holds.", "Oil prices.", "A court ruling.", "A fourth one."],
        "confidence": 0.55,
        "base_case": "The score drifts up as parliament and government stay deadlocked in Kuwait City.",
        "upside_risk": "A deal on the budget.", "downside_risk": "Dissolution of parliament.",
        "changes_since_last": "The 4-week range moved up by two points.",
        "headed_text": "4w: 39-44, up — parliament stand-off",
        "watch_resolutions": [{"item_id": "w-dev-1", "outcome": "still_open", "evidence": [first_id], "note": ""},
                              {"item_id": "w-unknown", "outcome": "happened", "evidence": [], "note": ""}],
        "new_watch": [{"kind": "deadline", "title": "Budget vote in [the country] parliament", "due_date": "2026-12-14",
                       "question": "F1", "direction": "up", "evidence": [first_id]},
                      {"kind": "development", "title": "[a city] protests", "due_date": None, "question": "O3",
                       "direction": "unclear", "evidence": []}],
    }


def g_outlook(P: SimpleNamespace, mp: pytest.MonkeyPatch) -> dict[str, Any]:
    """The outlook's payload, each variant's call and row, its validation, watch ingest and probe."""
    state = _outlook_state(P)
    written: dict[str, Any] = {}
    _fake_outlook_store(P, mp, state, written)
    rec = ModelRecorder()
    mp.setattr(*P.patch_make_client, rec.make_client)
    mp.setenv("OPENAI_API_KEY", "freeze-fake-key")   # fake: make_client is the recorder
    out: dict[str, Any] = {}

    assembled = P.outlook.assemble_outlook_payload("KW", RUN)
    out["payload.outlook.KW"] = _lit({
        **_text(assembled["serialized"]), "payload_fingerprint": assembled["payload_fingerprint"],
        "inputs_fingerprint": assembled["inputs_fingerprint"], "open_item_ids": assembled["open_item_ids"],
        "article_ids": assembled["article_ids"], "manifest": _canon_h(_strip(assembled["manifest"])),
        "redactions": assembled["manifest"]["redactions"], "blocks": {k: _obj(v) for k, v in assembled["payload"].items()}})
    noise = P.noise_floor()
    out["forecast.noise_floor"] = _lit(noise)

    answer = _outlook_answer(state)
    for variant in P.outlook.OUTLOOK_VARIANTS:
        rec.script = [answer]
        result = P.outlook_run("KW", RUN, variant=variant, force=True)
        row = result["row"]
        out[f"call.outlook.{variant}"] = _lit({
            "calls": rec.take(), "row": _canon_h(_strip(row)), "violations": result["violations"],
            "counts": result["counts"], "failed": result["failed"],
            "row_stamps": {k: row.get(k) for k in ("outlook_prompt_version", "outlook_model", "payload_fingerprint",
                                                   "lessons_version", "inputs_fingerprint")},
            "manifest_stamps": {k: row["manifest"].get(k) for k in ("variant", "variant_suffix_hash", "schema_version",
                                                                    "model", "params")}})
        if variant == P.outlook.PRODUCTION_VARIANT:
            checked = P.validate_outlook(copy.deepcopy(answer), run_date=RUN, open_item_ids=assembled["open_item_ids"],
                                         article_ids=assembled["article_ids"], iso2="KW")
            out["arith.validate_outlook.KW"] = _lit({"answer": _canon_h(checked["answer"]),
                                                     "violations": checked["violations"], "counts": checked["counts"]})
            out["watch.ingest.KW"] = _lit((P.watch_ingest(
                "KW", RUN, scheduled_events=row["manifest"]["payload"]["dated_items"]["scheduled_events_this_week"]
                + [{"article_id": "a2", "date": "2026-12-20", "event": "Vote in [the country] parliament",
                    "question": "O2", "direction": "up"}],
                new_watch=result["new_watch"], calendar_rows=state["calendar"] + [
                    {"event_id": "ev-2", "event_time": "2026-12-01T07:00:00", "event": "Unemployment Rate",
                     "importance": "h"}, {"event_id": "ev-3", "event_time": "2026-12-02", "event": "Holiday",
                                          "importance": "l"}],
                article_titles={"a2": "Real headline about the vote"})))
    out["store.written.outlook"] = _lit(len(written.get("outlook", [])))
    out["store.written.outlook_arm"] = _lit([{**{k: d[k] for k in ("kind", "model", "variant")},
                                              "payload": _canon_h(_strip(d["payload"]))}
                                             for d in written.get("diagnostic", [])])

    rec.script = [{"enough_to_tell": True, "guesses": [{"country": "Kuwait", "probability": 0.6, "reason": "the emir"},
                                                       {"country": "Qatar", "probability": 0.2, "reason": "gas"}]}]
    got = P.outlook_probe("KW", RUN)
    out["call.probe"] = _lit({"calls": rec.take(), "result": _strip(got)})
    return out


def g_watch(P: SimpleNamespace, mp: pytest.MonkeyPatch) -> dict[str, Any]:
    """Watch-list importance, window ends, published titles and calendar questions."""
    items = [
        {"kind": "scheduled_event", "due_date": RUN + dt.timedelta(days=3), "question": "O2", "expected_direction": "up",
         "seen_count": 1},
        {"kind": "development", "due_date": None, "question": "E1", "expected_direction": "unclear", "seen_count": 9},
        {"kind": "deadline", "due_date": "2027-02-20", "question": "F3", "expected_direction": "down", "seen_count": 3},
        {"kind": "calendar", "due_date": RUN + dt.timedelta(days=1), "question": None, "expected_direction": "unclear",
         "source": {"importance": "m"}},
        {"kind": "calendar", "due_date": RUN + dt.timedelta(days=1), "question": None, "expected_direction": "unclear",
         "source": {"importance": "High"}},
        {"kind": "calendar", "due_date": RUN + dt.timedelta(days=40), "question": "F2", "expected_direction": "unclear",
         "source": {"importance": "l"}},
    ]
    titles = [{"kind": "development", "title_masked": "[the country] budget talks in [a city]"},
              {"kind": "development", "title_masked": "[a city]"},
              {"kind": "scheduled_event", "title_masked": "Vote in [the country", "due_date": dt.date(2026, 12, 14),
               "source": {"article_ids": ["a2"]}},
              {"kind": "calendar", "title_masked": "[CPI] YoY"}]
    return {
        "watch.importance": _lit([P.watch_importance(i, RUN) for i in items]),
        "watch.window_end": _lit([P.watch_window_end(k, d, RUN) for k, d in (
            ("scheduled_event", RUN + dt.timedelta(days=5)), ("deadline", None), ("development", None),
            ("calendar", RUN + dt.timedelta(days=2)))]),
        "watch.published_title": _lit([P.published_title(copy.deepcopy(t), "PT", {"a2": "Real title"}) for t in titles]),
        "watch.calendar_question": _lit({e: P.calendar_question(e) for e in (
            "CPI YoY", "Unemployment Rate", "Fed Chair Speech", "GDP Growth Rate QoQ", "Holiday",
            "Interest Rate Decision", "Trade Balance")}),
    }


def g_forecast(P: SimpleNamespace, mp: pytest.MonkeyPatch) -> dict[str, Any]:
    """Grading fixed outlooks, the lessons memo, and the noise floor with no repeats."""
    fe = P.forecast_eval
    noise = {"floor_in_use": 1, "floor_by_ledger_in_use": {"friction": 1, "order": 2}}
    base = {"run_date": RUN - dt.timedelta(days=84), "confidence": 0.62, "outlook_prompt_version": "opv",
            "outlook_model": "m", "lessons_version": None,
            "ledger_direction": {"friction": "up", "order": "flat", "information": "down", "edge": "flat"},
            "drivers": [{"ledger": "order"}, {"ledger": "friction"}, {}]}
    cases = []
    for i, (d4, lo, hi, real, orig) in enumerate([("up", 38, 44, 42, 39), ("down", 30, 35, 37, 36),
                                                  ("flat", 40, 46, 43, 43), ("up", 50, 52, 49, 50),
                                                  ("flat", 20, 41, 60, 40)]):
        outlook = {**base, "horizon_4w": {"direction": d4, "score_low": lo, "score_high": hi,
                                          "p_band": {"low": 0.2, "elevated": 0.7, "high": 0.1}},
                   "horizon_12w": {"direction": d4, "score_low": lo - 2, "score_high": hi + 2, "p_band": {}}}
        realized = {"run_date": RUN, "score_12m": real, "friction_score": real - 5, "order_score": real + i,
                    "information_score": None, "edge_score": 36}
        origin = {"score_12m": orig, "friction_score": orig - 6, "order_score": orig, "information_score": 50,
                  "edge_score": 36}
        for h in ("4w", "12w"):
            e = P.evaluate_one(outlook, h, realized, origin, noise=noise, days_late=i)
            cases.append({"country_iso2": ("KW", "PT", "US")[i % 3], "variant": h, "run_date": RUN, "payload": e})
    out = {"forecast.evaluate_one": _lit({"result": _canon_h([c["payload"] for c in cases]),
                                          "hits": [[c["payload"]["range_hit"], c["payload"]["direction_hit"],
                                                    c["payload"]["brier"]] for c in cases]})}
    written: list[Any] = []
    mp.setattr(P.store, P.STORE["read_diagnostics"],
               lambda *, kind, **kw: copy.deepcopy(cases) if kind == fe.EVAL_KIND else [])
    mp.setattr(P.store, P.STORE["read_latest_artifact"], lambda **kw: None)
    mp.setattr(P.store, P.STORE["write_artifacts"], lambda rows, **kw: written.append((list(rows), kw)) or 1)
    got = P.write_lessons(RUN)
    (rows, kw), = written
    out["forecast.lessons"] = _lit({"hash": got["hash"], "text": _text(got["text"]), "artifact_key": rows[0][0],
                                    "artifact_payload": rows[0][1], "artifact": kw})
    mp.setattr(P.store, P.STORE["read_diagnostics"], lambda *, kind, **kw: [])
    out["forecast.noise_floor_empty"] = _lit(P.noise_floor())
    return out


def g_masking(P: SimpleNamespace, mp: pytest.MonkeyPatch) -> dict[str, Any]:
    """The gazetteer on fixed text, queries, legal badges, structural facts and small registries."""
    texts = {
        "PT": "In Lisbon, Portuguese ministers met; €5 buys a coffee in Porto and EUR 3bn was set aside. "
              "Spain and Brazil watched. Prices in US dollars are exempt. The escudo is gone.",
        "US": "Washington said $10 and US dollars are cheap; the American Fed met in New York. Canada objected.",
        "KW": "Kuwait City officials said KD3 million in dinars was spent; Kuwaiti MPs and Iraq disagreed. KD alone.",
        "HK": "Hong Kong's HK$5 note; Beijing and Kowloon officials; Hongkongers in Central. Taiwan watched.",
        "RU": "Moscow raised the rouble rate; Russian forces near Ukraine; 100 RUB and St Petersburg.",
        "TW": "Taipei and Kaohsiung; NT$300 billion; Taiwanese chips and China's response.",
    }
    out = {}
    for iso2, text in texts.items():
        red, log = P.redact(iso2, text)
        out[f"mask.sample.{iso2}"] = _lit({"scan": P.scan(iso2, text), "redacted": red, "log": log})
    out["mask.terms"] = _lit({c["iso2"]: _obj(P.terms_for(c["iso2"])) for c in P.uc.COUNTRY_ROSTER})
    out["registry.queries"] = _lit({c["iso2"]: _obj({"query_name": P.query_name(c["iso2"], c["name"]),
                                                     "queries": P.build_queries(P.query_name(c["iso2"], c["name"]))})
                                    for c in P.uc.COUNTRY_ROSTER})
    out["registry.legal_badge"] = _lit({c["iso2"]: P.legal_badge(c["iso2"], as_of=RUN) for c in P.uc.COUNTRY_ROSTER
                                        if P.legal_badge(c["iso2"], as_of=RUN)})
    out["registry.legal_badge_before"] = _lit({c["iso2"]: P.legal_badge(c["iso2"], as_of=dt.date(2000, 1, 1))
                                               for c in P.uc.COUNTRY_ROSTER if P.legal_badge(c["iso2"], as_of=dt.date(2000, 1, 1))})
    out["registry.structural_facts"] = _lit({c["iso2"]: _canon_h(P.structural_for_country(c["iso2"]))
                                             for c in P.uc.COUNTRY_ROSTER})
    out["registry.is_wall"] = _lit([P.is_wall(t) for t in (None, "", "x" * 499, "x" * 500, " " * 600)])
    out["registry.as_of_for"] = _lit([P.as_of_for(src, period, **kw) for src, period, kw in _as_of_cases(P)])
    out["registry.cost_usd"] = _lit([P.cost_usd(m, 1_000_000, 100_000, c) for m, c in (
        ("gpt-6-luna", 0), ("gpt-6-luna", 400_000), ("gpt-4o-2024-08-06", 0), ("gpt-4o-mini-2024-07-18", 10))])
    return out


def _as_of_cases(P: SimpleNamespace) -> list[tuple[str, int, dict[str, Any]]]:
    """Return three `as_of_for` cases per declared source: no date, a seen date, a published date."""
    cases = []
    for source in sorted(P.vintage.LAG_DAYS):
        cases += [(source, 2024, {}), (source, 2025, {"seen": dt.date(2026, 1, 15)}),
                  (source, 2025, {"published": "2026-03-01"})]
    return cases


def g_ddl(P: SimpleNamespace, mp: pytest.MonkeyPatch) -> dict[str, Any]:
    """The DDL `create_all` runs and each table's columns and key."""
    class Cur:
        def __init__(self) -> None:
            self.sql: list[str] = []

        def execute(self, sql: str, params: Any = None) -> None:
            self.sql.append(sql)
    cur = Cur()
    created = P.create_all(cur)
    out: dict[str, Any] = {"ddl.table_order": _lit(created),
                           "ddl.create_all": _lit({**_text("\n".join(_norm_sql(s) for s in cur.sql)),
                                                   "statements": len(cur.sql)})}
    for name, ddl in P.schema.TABLES.items():
        out[f"ddl.table.{name}"] = _text(_norm_sql(ddl))
        out[f"ddl.columns.{name}"] = _lit(P.expected_columns(ddl))
        out[f"ddl.primary_key.{name}"] = _lit(P.expected_primary_key(ddl))
    for stmt in P.schema.INDEXES:
        name = re.search(r"CREATE INDEX IF NOT EXISTS (\w+)", stmt).group(1)
        out[f"ddl.index.{name}"] = _text(_norm_sql(stmt))
    for i, stmt in enumerate(P.schema.COLUMN_RECONCILIATIONS):
        out[f"ddl.column_reconciliation.{i}"] = _text(_norm_sql(stmt))
    for i, stmt in enumerate(P.schema.RECONCILIATIONS):
        out[f"ddl.reconciliation.{i}"] = _text(_norm_sql(stmt))
    return out


def g_store_sql(P: SimpleNamespace, mp: pytest.MonkeyPatch) -> dict[str, Any]:
    """The SQL each writer sends, with its parameters, against a recording cursor."""
    out = {}

    class Cur(support.FakeCursor):
        """A recording cursor `psycopg2.extras.execute_values` can drive."""
        connection = SimpleNamespace(encoding="UTF8")

        def mogrify(self, template: str | bytes, args: Any) -> bytes:
            t = template.decode() if isinstance(template, bytes) else template
            return (t + _canon([getattr(a, "adapted", a) for a in args])).encode("utf-8")

        def execute(self, sql: str | bytes, params: Any = None) -> None:
            super().execute(sql.decode("utf-8") if isinstance(sql, bytes) else sql, params)

    def capture(fn: Callable[..., Any], *a: Any, **kw: Any) -> list[dict[str, Any]]:
        cur = Cur()
        mp.setattr(P.store_mod.db, "connect", lambda *x, **y: support.FakeConn(cur))
        fn(*a, **kw)
        stmts = []
        for sql, params in cur.executed:
            plist = [getattr(p, "adapted", p) for p in (params or ())]
            stmts.append({"sql": _text(sql), "params": _canon_h(_strip(plist)), "n_params": len(plist)})
        return stmts
    S, st = P.STORE, P.store_mod
    _, _, items, _, _, _ = _step6_week(P, "PT")
    out["store.sql.upsert_articles"] = _lit(capture(getattr(st, S["upsert_articles"]), P.article_rows(items[:2])))
    out["store.sql.write_artifacts"] = _lit(capture(getattr(st, S["write_artifacts"]),
                                                    [("a" * 64, {"x": 1}), ("b" * 64, {"y": [1, 2]})],
                                                    kind="digest", version="v1", model="m", mode="masked",
                                                    country_iso2="PT"))
    out["store.sql.read_artifacts"] = _lit(capture(getattr(st, S["read_artifacts"]), ["a" * 64], kind="relevance",
                                                   version="v1", mode="masked", country_iso2="PT"))
    out["store.sql.write_diagnostic"] = _lit(capture(getattr(st, S["write_diagnostic"]), country_iso2="PT",
                                                     run_date=RUN, kind="canary", model="m", variant="v",
                                                     payload={"diff": 0}))
    row = {"country_iso2": "PT", "run_date": RUN, "score_12m": 40, "score_3m": 41, "friction_score": 30,
           "order_score": 45, "information_score": 50, "edge_score": 36, "condition_flags": {"a": False},
           "bullet_summary": "s", "subscore_evidence": {"friction": "t"}, "article_scores": [], "top_articles": [],
           "evidence_coverage": 0.7, "coverage_components": {"c": 1}, "payload_fingerprint": "f" * 64,
           "prompt_version": "pv", "scoring_model": "m", "digest_model": "d", "gate_model": "g", "seed": 42,
           "scorer_input_sha256": "s" * 64, "scoring_params": "m;x", "restricted_badge": None,
           "manifest": {"selected": []}}
    out["store.sql.upsert_snapshot"] = _lit(capture(getattr(st, S["upsert_snapshot"]), row))
    wrows = P.watch_ingest("PT", RUN, new_watch=[{"kind": "deadline", "title": "Budget vote", "due_date": "2026-12-14",
                                                   "question": "F1", "direction": "up", "evidence": ["a1"]}])
    out["store.sql.upsert_watch_items"] = _lit(capture(getattr(st, S["upsert_watch_items"]), wrows))
    return out


def g_cli(P: SimpleNamespace, mp: pytest.MonkeyPatch) -> dict[str, Any]:
    """`main.py`'s commands, their targets and their flags."""
    parser = P.build_parser()
    sub = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    out = {"cli.commands": _lit(list(sub.choices)),
           "cli.top_level": _lit([[a.dest, a.required] for a in parser._actions if not isinstance(a, argparse._HelpAction)])}
    for name, sp in sub.choices.items():
        c = P.COMMANDS[name]
        flags = [{"option_strings": a.option_strings, "dest": a.dest, "required": a.required, "nargs": a.nargs,
                  "choices": list(a.choices) if a.choices is not None else None, "default": a.default,
                  "const": a.const, "type": getattr(a.type, "__name__", a.type), "action": type(a).__name__}
                 for a in sp._actions if not isinstance(a, argparse._HelpAction)]
        out[f"cli.command.{name}"] = _lit({"target": f"{c.module}:{c.function}", "flags": flags})
    return out


GROUPS: dict[str, Callable[[SimpleNamespace, Any], dict[str, Any]]] = {
    "constants": g_constants, "run_versions": g_run_versions, "hash": g_hash, "arith_step5d": g_arith_step5d,
    "arith_scales": g_arith_scales, "arith_step6": g_arith_step6, "validator_samples": g_validator_samples,
    "payload_step5e": g_payload_step5e, "payload_step6": g_payload_step6, "census": g_census, "calls": g_calls,
    "outlook": g_outlook, "watch": g_watch, "forecast": g_forecast, "masking": g_masking, "ddl": g_ddl,
    "store_sql": g_store_sql, "cli": g_cli,
}


def _memoize_assert_clean(P: SimpleNamespace, mp: pytest.MonkeyPatch) -> None:
    """The scorer checks its payload against the gazetteer before every call.
    The freeze sends the same stored payload dozens of times, so the real check
    runs once per distinct payload and its verdict (pass, or the same raise) is
    replayed; nothing about what is checked changes."""
    real = getattr(*P.patch_assert_clean)
    seen: dict[tuple[str, str], Any] = {}

    def assert_clean(iso2: str, payload: Any) -> None:
        key = (iso2, _sha(_ordered(payload)))
        if key not in seen:
            try:
                real(iso2, payload)
                seen[key] = None
            except Exception as exc:  # replayed below
                seen[key] = exc
        if seen[key] is not None:
            raise seen[key]
    mp.setattr(*P.patch_assert_clean, assert_clean)


def compute() -> tuple[dict[str, Any], dict[str, str]]:
    """Every frozen value the code produces now: ``(values, errors)``. A group
    that raises is reported under its name, never silently empty."""
    P = _bind()
    values: dict[str, Any] = {}
    errors: dict[str, str] = {}
    for name, fn in GROUPS.items():
        with pytest.MonkeyPatch.context() as mp:
            _harden(mp)
            _memoize_assert_clean(P, mp)
            try:
                got = fn(P, mp)
            except Exception as exc:  # reported by the tests, with the group's name
                import traceback
                errors[name] = "".join(traceback.format_exception(exc))[-3000:]
                continue
        dupes = set(got) & set(values)
        if dupes:
            errors[name] = f"keys produced twice: {sorted(dupes)}"
        values.update(got)
    return values, errors


# =============================================================================
# The tests
# =============================================================================

def _fixture() -> dict[str, Any]:
    """Return the recorded freeze."""
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


FROZEN = _fixture()["frozen"] if FIXTURE.exists() else {}


@pytest.fixture(scope="module")
def produced() -> tuple[dict[str, Any], dict[str, str]]:
    """Every frozen value the code produces now, computed once per module."""
    return compute()


def _show(v: Any) -> str:
    """Return `v` as JSON, cut at 1500 characters."""
    s =json.dumps(v, ensure_ascii=False, sort_keys=True, default=str)
    return s if len(s) < 1500 else s[:1500] + "…"


def test_every_freeze_group_runs(produced: tuple[dict[str, Any], dict[str, str]]) -> None:
    _, errors = produced
    assert not errors, "groups that failed to compute:\n" + "\n\n".join(f"[{k}]\n{v}" for k, v in errors.items())


def test_the_freeze_covers_exactly_what_the_code_produces(produced: tuple[dict[str, Any], dict[str, str]]) -> None:
    """Nothing drops out of the freeze silently, and nothing new is unpinned."""
    values, errors = produced
    missing = sorted(k for k in FROZEN if k not in values)
    extra = sorted(k for k in values if k not in FROZEN)
    assert not missing and not extra, (
        f"the code no longer produces {len(missing)} frozen key(s): {missing[:40]}\n"
        f"the code produces {len(extra)} key(s) the fixture lacks: {extra[:40]}\n"
        f"(groups that errored: {sorted(errors)}). Re-record deliberately with --record PREFIX --reason ...")


@pytest.mark.parametrize("key", sorted(FROZEN))
def test_frozen_behaviour_is_unchanged(produced: tuple[dict[str, Any], dict[str, str]], key: str) -> None:
    values, errors = produced
    if key not in values:
        pytest.fail(f"{key}: not produced (groups that errored: {sorted(errors)})")
    assert _lit(values[key]) == FROZEN[key], (
        f"{key} moved.\n  frozen:   {_show(FROZEN[key])}\n  produced: {_show(_lit(values[key]))}")


def _input_hashes() -> dict[str, str]:
    """sha256 of each stored input, line endings read as LF: git stores these
    files with LF and a Windows checkout (core.autocrlf) writes CRLF, and
    neither changes what the JSON says."""
    files = [p.relative_to(STORED).as_posix() for p in STORED.rglob("*") if p.is_file()] + list(SHARED_INPUTS)
    return {rel: hashlib.sha256(_stored(rel).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            for rel in sorted(files)}


def test_frozen_inputs_are_the_stored_bytes() -> None:
    """The stored inputs (fixtures/freeze and the shared copies) are the measurement files
    byte for byte (up to line endings), as recorded with the fixture."""
    assert _input_hashes() == _fixture().get("inputs", {})


# =============================================================================
# The recorder
# =============================================================================

def _record(prefix: str, reason: str) -> int:
    """Re-record the keys under `prefix`, logging `reason`; return the exit code."""
    if not reason.strip():
        print("refusing: --reason is required")
        return 2
    if not prefix.strip():
        print("refusing: --record needs a key prefix (no record-everything default)")
        return 2
    values, errors = compute()
    if errors:
        print("refusing: some groups failed to compute:\n" + "\n".join(f"[{k}] {v[-500:]}" for k, v in errors.items()))
        return 1
    data = _fixture() if FIXTURE.exists() else {"frozen": {}, "updates": [], "inputs": {}}
    frozen = data["frozen"]
    def under(k: str) -> bool:
        return k == prefix or k.startswith(prefix if prefix.endswith(".") else prefix + ".")
    before = {k for k in frozen if under(k)}
    now = {k: _lit(v) for k, v in values.items() if under(k)}
    if not now and not before:
        print(f"no key under {prefix!r}")
        return 1
    changed = sorted(k for k in set(now) | before if frozen.get(k) != now.get(k) or (k in before) != (k in now))
    if not changed and data.get("inputs") == _input_hashes():
        print(f"nothing under {prefix!r} changed; the fixture is left as it is")
        return 0
    for k in before - set(now):
        del frozen[k]
    frozen.update(now)
    data["inputs"] = _input_hashes()
    data.setdefault("updates", []).append({"date": dt.date.today().isoformat(), "prefix": prefix,
                                           "keys": changed, "reason": reason.strip()})
    data["about"] = ("The behaviour freeze. Recorded by backend/testing/test_behaviour_freeze.py --record; "
                     "never edit by hand.")
    FIXTURE.write_bytes((json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8"))
    print(f"recorded {len(now)} key(s) under {prefix!r}; {len(changed)} changed: {changed[:30]}")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Re-record part of the behaviour freeze, deliberately.")
    ap.add_argument("--record", required=True, metavar="KEY_PREFIX",
                    help="re-record the keys under this prefix, e.g. version.cache or cli.command.etl")
    ap.add_argument("--reason", required=True, help="one line: why the behaviour was meant to change")
    args = ap.parse_args()
    sys.exit(_record(args.record, args.reason))

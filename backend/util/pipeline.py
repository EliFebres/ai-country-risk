"""The weekly ETL, end to end: `run_etl` is the run's table of contents, and each stage is a function below it.

Every stage outside the country loop is guarded on its own, and the loop guards each country, so one outage
cannot take the run. It lives in util/ because it reaches into every other folder and belongs to none.
"""

from __future__ import annotations

import logging
import os
import pathlib
import time

from typing import Any
from datetime import date, datetime, timezone, timedelta

# --- Internal Imports -------------------------------------------
from backend.util import indicators, roster as roster_mod
from backend.data_fetching import market_config
from backend.util import db
from backend.util import provenance
from backend.util import usage
from backend.util import paths
from backend.util.dates import utc_minute_stamp
from backend.data_fetching import structural_facts
from backend.data_fetching import curated_loader, panels
from backend.llm import instrument
from backend.llm import combine, data_score
from backend.llm import client, scorer
from backend.llm import assemble
from backend.llm import quality_report
from backend.llm import calendar_ranker
from backend.llm import alerts_ranker
from backend.llm import canary, watch
from backend.llm.forecast import grade as forecast_grade, report as forecast_report
from backend.llm.outlook import run as outlook_run
from backend.data_upsert import feeds, store
from backend.news_fetching import gather
from backend.news_fetching import retrieval
from backend.data_fetching import fmp_calendar_fetch
from backend.data_fetching import imf_macro_fetch
from backend.news_fetching.crawlbase import scrape_one as crawlbase_scrape_one
from backend.util.shapes import (
    Article, AssembledCountry, Census, Economics, GateResult, MergeRecord, ModelAnswer,
    ScorerCall, ScorerPayload, ScoringResult, StoryCheck, TopArticle, Violation,
)

logger = logging.getLogger(__name__)

# --- Paths ------------------------------------------------------------------
PROCESSED_DATA = paths.PANEL_DIR


# --- Helpers ----------------------------------------------------------------
def _crawlbase_token() -> str:
    """Return the Crawlbase token, the JS one first, or an empty string."""
    return os.getenv("CRAWLBASE_JS_TOKEN") or os.getenv("CRAWLBASE_TOKEN") or ""


def seed_roster() -> int:
    """Write the roster into ``country`` and read it back.

    The readback catches a seed that silently wrote nothing, which would otherwise
    surface much later as a foreign-key error.

    Returns:
        The number of countries written.

    Raises:
        RuntimeError: If any roster country is not readable afterwards.
    """
    facts = structural_facts.load()
    enriched = []
    for c in roster_mod.COUNTRY_ROSTER:
        f = facts.get(c["iso2"], {})
        enriched.append({
            "iso2": c["iso2"], "iso3": c["iso3"], "name": c["name"],
            # What retrieval asks for, stored rather than known only to the fetcher.
            "query_name": retrieval.query_name(c["iso2"], c["name"]),
            "tier": c["tier"], "lat": c["lat"], "lng": c["lng"],
            "region": f.get("region"), "income_group": f.get("income_group"),
            "monetary_regime": f.get("regime"),
            "monetary_sovereignty": f.get("sovereignty"),
        })

    written = feeds.upsert_countries(enriched)
    seeded = feeds.read_countries()
    missing = [c["iso2"] for c in roster_mod.COUNTRY_ROSTER if c["iso2"] not in seeded]
    if missing:
        raise RuntimeError(
            f"country seed did not reach the database: {', '.join(missing)}"
        )
    logger.info(f"[roster] seeded {written} countries, {len(seeded)} readable")
    return written


def run_etl(
    only: list[str] | None = None,
    dump_dir: pathlib.Path | None = None,
) -> None:
    """Run the weekly ETL once: open the run, the feeds, every country, then the after-loop stages.

    Args:
        only: ISO-2 codes to run instead of the whole roster, e.g. to re-run one country
            after a failure; the scheduled run passes nothing.
        dump_dir: If set, each country's serialized payload is written here as it is sent,
            so verification reads what the model received rather than a reconstruction.
    """
    roster = [c for c in roster_mod.COUNTRY_ROSTER
              if not only or c["iso2"] in {x.upper() for x in only}]
    if only:
        logger.info(f"[run] limited to {[c['iso2'] for c in roster]}")
    logger.info(f"=== AI Country Risk run started at {utc_minute_stamp(datetime.now(timezone.utc))} UTC ===")

    # Every paid call is metered, so the run can say what it cost.
    run_meter = usage.Meter()

    # One date for the whole run: a run that crosses midnight UTC must not stamp two dates.
    run_as_of = datetime.now(timezone.utc).date()
    run_git_sha = provenance.git_sha()
    db.announce()
    logger.info(f"[run] stamping every row for this run as_of={run_as_of}")
    client.announce_params()

    roster = _skip_scored_today(roster, run_as_of)
    if roster is None:
        return
    run_started_at = _open_run_ledger(roster, only, run_as_of, run_git_sha)

    _provision(run_git_sha)
    for line in curated_loader.edition_warnings(run_as_of):
        logger.warning(line)
    # Missing World Bank panels, per country; non-WB indicators are merged in by merge_extra_indicators.
    panels.ensure_missing_country_panels(
        root=PROCESSED_DATA,
        indicators=indicators.INDICATORS,
        start=None,
        end=None,
        roster=roster,
        today=run_as_of,
    )
    _economic_calendar(run_as_of, run_meter)
    _refresh_imf(roster)

    per_country, global_alert_pool, budget_stop = _country_loop(
        roster, run_as_of, run_git_sha, run_meter, dump_dir)

    canary_row, budget_stop = _canary(budget_stop, run_meter, run_as_of)
    _print_run_table(per_country, canary_row)
    _rank_alerts(budget_stop, run_meter, global_alert_pool, run_as_of, len(per_country))
    # What the run cost, from the usage the provider reported rather than an estimate.
    logger.info(run_meter.summary())
    _close_run_ledger(run_as_of, run_started_at, run_git_sha, run_meter, per_country, canary_row, budget_stop)
    _grade_forecasts(run_as_of)
    _write_quality_report(run_as_of)

    logger.info(f"=== Run finished at {utc_minute_stamp(datetime.now(timezone.utc))} UTC ===")


# --- Opening the run --------------------------------------------------------

def _skip_scored_today(roster: list[dict[str, Any]], run_as_of: date) -> list[dict[str, Any]] | None:
    """Return the roster less every country already scored on `run_as_of`, or None when none is left."""
    # A stamped snapshot is immutable, so a same-day re-run is refused here, before anything is paid for.
    already = []
    for c in roster:
        try:
            if store.read_snapshot(c["iso2"], run_as_of):
                already.append(c["iso2"])
        except Exception as e:
            logger.warning(f"[run] same-day check failed for {c['iso2']} ({e}); running it")
    if already:
        logger.info(f"[run] already scored on {run_as_of}, skipped: {already}. Re-run after the UTC date turns.")
        roster = [c for c in roster if c["iso2"] not in set(already)]
        if not roster:
            logger.info("[run] nothing left to run today")
            return None
    return roster


def _open_run_ledger(roster: list[dict[str, Any]], only: list[str] | None, run_as_of: date,
                     run_git_sha: str | None) -> datetime:
    """Write the run's own ledger row as `running`, so an interrupted run says so; returns its `started_at`."""
    # The close writes the same `started_at`: it is in the row's key.
    run_started_at = datetime.now(timezone.utc)
    try:
        store.write_ledger(
            job_type="run", run_date=run_as_of, status="running",
            started_at=run_started_at, git_sha=run_git_sha,
            detail={"only": sorted(c["iso2"] for c in roster) if only else None},
        )
    except Exception as e:
        logger.warning(f"[ledger] run start not recorded: {e}")
    return run_started_at


# --- The feeds ----------------------------------------------------------------

def _provision(run_git_sha: str | None) -> None:
    """Seed the roster, provision the schema and store the prompt text, before anything reads them."""
    # The roster first: every other table's foreign key points at `country`.
    seed_roster()

    # `ensure_schema` verifies after it provisions: CREATE TABLE IF NOT EXISTS returning is no proof.
    store.ensure_schema()

    # The prompt text, keyed by its own version, so a stored week's prompt reads back without its commit.
    try:
        store.write_artifacts(
            [(instrument.PROMPT_VERSION, {
                "prompt": instrument.CHECKLIST_PROMPT, "schema_template": instrument.SCHEMA_TEMPLATE,
                "schema_version": instrument.SCHEMA_VERSION, "scoring": instrument.SCORING,
                "questions_version": instrument.QUESTIONS_VERSION, "git_sha": run_git_sha,
            })],
            kind="prompt", version=instrument.PROMPT_VERSION, model="code",
        )
    except Exception as e:
        logger.warning(f"[run] prompt text not recorded: {e}")


def _economic_calendar(run_as_of: date, run_meter: usage.Meter) -> None:
    """Fetch the FMP economic calendar, rank its next fortnight, confirm watch items, and upsert it."""
    try:
        events = fmp_calendar_fetch.fetch_economic_calendar()
        if events:
            # Ranking is guarded apart, so its failure never blocks the upsert.
            cutoff = datetime.now(timezone.utc) + timedelta(days=market_config.CAL_RANK_HORIZON_DAYS)
            # Low-importance rows are kept for the outlook only; the pane never shows them, so they are not ranked.
            subset = [ev for ev in events if ev["event_time"] <= cutoff and ev.get("importance") != "l"]
            for i, ev in enumerate(subset, start=1):
                ev["_rank_id"] = f"e{i}"
            try:
                scores = calendar_ranker.rank_calendar_events(subset, meter=run_meter)
                scored_at = datetime.now(timezone.utc)
                for ev in subset:
                    s = scores.get(ev.get("_rank_id"))
                    if s:
                        ev["ai_importance"] = s.get("importance")
                        ev["ai_rationale"]  = s.get("rationale")
                        ev["ai_scored_at"]  = scored_at
                logger.info(f"[econ-calendar] AI-ranked {len(scores)}/{len(subset)} next-14d events")
            except Exception as rank_err:
                logger.warning(f"[econ-calendar] ranking ERROR: {rank_err}")

            # Before the upsert prunes past rows: the only moment a release's actual is visible.
            try:
                confirmed = watch.confirm_calendar(run_as_of)
                if confirmed:
                    logger.info(f"[watch] {confirmed} calendar item(s) confirmed by the feed")
            except Exception as watch_err:
                logger.warning(f"[watch] calendar confirmation ERROR: {watch_err}")

            feeds.upsert_economic_events(events)
            logger.info(f"[econ-calendar] upserted {len(events)} events")
        else:
            logger.info("[econ-calendar] no events fetched (skipping upsert)")
    except Exception as e:
        logger.warning(f"[econ-calendar] ERROR: {e}")


def _refresh_imf(roster: list[dict[str, Any]]) -> None:
    """Add the IMF's monthly observations to `indicator_series`, beside the annual WB values, per country."""
    if indicators.IMF_RECENT_INDICATORS:
        refreshed = 0
        for c in roster:
            try:
                recent = imf_macro_fetch.fetch_recent_indicators(c["iso3"])
                if recent:
                    store.upsert_indicator_series(
                        panels.imf_series_rows(c["iso2"], recent)
                    )
                    refreshed += 1
            except Exception as e:
                logger.warning(f"[imf-refresh] {c['iso2']} ERROR: {e}")
        logger.info(f"[imf-refresh] refreshed {refreshed}/{len(roster)} countries")


# --- The countries --------------------------------------------------------------

def _country_loop(roster: list[dict[str, Any]], run_as_of: date, run_git_sha: str | None,
                  run_meter: usage.Meter, dump_dir: pathlib.Path | None,
                  ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str | None]:
    """Score every country in roster order, stopping between countries at the weekly cap.

    Returns ``(per_country, global_alert_pool, budget_stop)``: each country's time, spend and outcome;
    every country's top three for the alerts; why the cap stopped the run, or None.
    """
    country_map = {c["name"]: c["iso2"] for c in roster}
    global_alert_pool: list[dict[str, Any]] = []
    per_country: list[dict[str, Any]] = []

    # Checked before each country's paid work, so the run stops between countries and what was scored stays.
    budget_stop: str | None = None
    countries = list(country_map.items())
    for position, (country_name, iso2) in enumerate(countries):
        try:
            run_meter.check(instrument.WEEKLY_CAP_USD)
        except usage.BudgetExhausted as e:
            left = [code for _, code in countries[position:]]
            budget_stop = f"{e}; not scored: {left}"
            logger.warning(f"[run] STOPPED at the weekly cap: {budget_stop}")
            break
        _run_country(country_name, iso2, run_as_of, run_git_sha, run_meter, dump_dir,
                     global_alert_pool, per_country)
    return per_country, global_alert_pool, budget_stop


def _run_country(country_name: str, iso2: str, run_as_of: date, run_git_sha: str | None,
                 run_meter: usage.Meter, dump_dir: pathlib.Path | None,
                 global_alert_pool: list[dict[str, Any]], per_country: list[dict[str, Any]]) -> None:
    """Run one country, guarded, then record its time, spend and ledger row whatever happened."""
    started = time.monotonic()
    started_wall = datetime.now(timezone.utc)
    spend_before = run_meter.spend_usd
    tokens_before = (run_meter.input_tokens, run_meter.output_tokens)
    outcome = "ok"
    merge = None
    try:
        merge = _score_country(country_name, iso2, run_as_of, run_git_sha, run_meter, dump_dir,
                               global_alert_pool)
    except Exception as e:
        outcome = f"ERROR: {e}"
        logger.warning(f"[{iso2}] ERROR: {e}")

    elapsed = time.monotonic() - started
    spent = run_meter.spend_usd - spend_before
    per_country.append(
        {"iso2": iso2, "seconds": round(elapsed, 1),
         "usd": round(spent, 4), "outcome": outcome,
         "calls": (merge or {}).get("k") if outcome == "ok" else None,
         "extended": bool((merge or {}).get("extended")) if outcome == "ok" else None}
    )
    logger.info(f"[time] {iso2}: {elapsed:.1f}s, ${spent:.4f}")

    # One ledger row per unit of work, with where it ran and what it cost.
    try:
        store.write_ledger(
            job_type="etl", country_iso2=iso2, run_date=run_as_of,
            started_at=started_wall,
            finished_at=datetime.now(timezone.utc),
            status="ok" if outcome == "ok" else "error",
            git_sha=run_git_sha,
            input_tokens=run_meter.input_tokens - tokens_before[0],
            output_tokens=run_meter.output_tokens - tokens_before[1],
            spend_usd=round(spent, 6),
            detail={"seconds": round(elapsed, 1)},
            error=None if outcome == "ok" else outcome[:500],
        )
    except Exception as e:
        logger.warning(f"[ledger] {iso2} not recorded: {e}")


def _score_country(country_name: str, iso2: str, run_as_of: date, run_git_sha: str | None,
                   run_meter: usage.Meter, dump_dir: pathlib.Path | None,
                   global_alert_pool: list[dict[str, Any]]) -> MergeRecord:
    """Do one country's paid work, from its payload to its outlook's ledger row; returns the vote's merge."""
    built = assemble.assemble_country(country_name, iso2, run_as_of, run_meter, dump_dir)
    items, gate, stories = built["items"], built["gate"], built["stories"]
    econ, census = built["econ"], built["census"]
    scoring_payload, article_ids = built["scoring_payload"], built["article_ids"]
    payload_tokens = built["payload_tokens"]

    input_sha = _record_scorer_input(iso2, scoring_payload, payload_tokens, census, run_as_of)
    calls, scored, merge, violations, counts, answer = _vote(
        iso2, scoring_payload, article_ids, input_sha, census, run_as_of, run_meter)
    scoring = _combine_week(iso2, econ, answer, article_ids, run_as_of, violations, counts)

    conflict, badge = scoring["conflict"], combine.investability_badge(scoring["investability"])
    if conflict["points"]:
        logger.info(f"[score] {iso2}: CONFLICT {conflict['name']} ({conflict['theatre']}) adds {conflict['points']} to "
                    f"{conflict['score_before']}" + (f", carried from {conflict['carried_from']}" if conflict["carried"] else ""))
    if badge:
        # Observation only: the rating stays the model's own and what the news says about access sits beside it.
        logger.info(f"[score] {iso2}: {badge['label']} — {badge['note'][:90]}")

    top_articles = _top_articles(items, scoring, iso2, country_name, global_alert_pool)
    _write_snapshot(iso2, run_as_of, scoring=scoring, census=census, payload_tokens=payload_tokens,
                    input_sha=input_sha, badge=badge, top_articles=top_articles, items=items, gate=gate,
                    stories=stories, econ=econ, built=built)
    _record_scorer_calls(iso2, run_as_of, input_sha, merge, calls)

    li = scoring["ledger_ints"]
    logger.info(
        f"[{iso2}] score_12m={scoring['score_12m']} score_3m={scoring['score_3m']} "
        f"ledgers friction={li['friction']} order={li['order']} "
        f"information={li['information']} edge={li['edge']} "
        f"coverage={census['evidence_coverage']}"
    )

    _outlook_and_watch(iso2, run_as_of, run_git_sha, run_meter)
    return merge


def _record_scorer_input(iso2: str, scoring_payload: ScorerPayload, payload_tokens: int, census: Census,
                         run_as_of: date) -> str:
    """Store the exact user turn before the scorer runs, so a failed week still records what it asked.

    Returns the sha256 the snapshot's `scorer_input_sha256` points at.
    """
    # The serialised string is stored, since JSONB would reorder the keys.
    sent = scorer.sent_bytes(scoring_payload)
    input_sha = scorer.sent_sha256(sent)
    try:
        store.write_artifacts(
            [(input_sha, {"sent": sent, "tokens": payload_tokens,
                          "run_date": run_as_of.isoformat(), "mode": "masked",
                          "country_label": instrument.MASKED_COUNTRY_LABEL,
                          "payload_fingerprint": census["payload_fingerprint"]})],
            kind="scorer_input", version=instrument.PROMPT_VERSION, model=assemble.SCORING_SPEC.model,
            mode="masked", country_iso2=iso2,
        )
    except Exception as e:
        logger.warning(f"[score] {iso2}: scorer input not recorded: {e}")
    census["versions"]["scorer_input_sha256"] = input_sha
    return input_sha


def _vote(iso2: str, scoring_payload: ScorerPayload, article_ids: list[str], input_sha: str, census: Census,
          run_as_of: date, run_meter: usage.Meter,
          ) -> tuple[list[ScorerCall], ScorerCall, MergeRecord, list[Violation], dict[str, int], ModelAnswer]:
    """Run the scorer's calls on the masked payload, merged by the vote (`combine.run_scoring`).

    The model answers the checklist and is never asked for a score.
    Returns ``(calls, scored, merge, violations, counts, answer)``; `scored` is the last call.
    """
    result = combine.run_scoring(
        lambda i: scorer.score_country(
            iso2=iso2,
            payload=scoring_payload,
            article_ids=article_ids,
            spec=assemble.SCORING_SPEC,
            meter=run_meter,
            run_date=run_as_of,
            country_label=instrument.MASKED_COUNTRY_LABEL,
            masked=True,
        )
    )
    calls = result["calls"]
    scored = calls[-1]
    merge = result["merge"]
    if not all(c["sent_sha256"] == input_sha for c in calls):
        raise RuntimeError("the scorer was sent other bytes than recorded")
    logger.info(f"[score] {iso2}: {merge['k']} call(s), "
                f"{'unanimous at 3' if not merge['extended'] else 'split vote, extended'}"
                + (f", tied at the end: {merge['tied']}" if merge.get("tied") else ""))
    census["versions"]["scoring_calls"] = merge["k"]
    census["versions"]["merge_extended"] = bool(merge["extended"])

    violations = [v for c in calls for v in c["violations"]]
    counts: dict[str, int] = {}
    for c in calls:
        for k, v in (c.get("counts") or {}).items():
            counts[k] = counts.get(k, 0) + v
    if violations:
        # Counted, so a level nulled for lost evidence can be told from one the model left null.
        logger.info(f"[score] {iso2}: {len(violations)} validation note(s): "
                    f"{[v['field'] + ':' + v['problem'] for v in violations][:6]}")
        census["versions"]["schema_violations"] = len(violations)
        census["versions"]["violations"] = violations
        census["versions"]["validation_counts"] = counts

    answer = result["answer"]
    return calls, scored, merge, violations, counts, answer


def _combine_week(iso2: str, econ: Economics, answer: ModelAnswer, article_ids: list[str], run_as_of: date,
                  violations: list[Violation], counts: dict[str, int]) -> ScoringResult:
    """Score the data half and run the arithmetic, carrying null answers forward from recent weeks."""
    # Carry-forward, because a quiet week is not a good week.
    data = data_score.ledger_data_scores(econ["ledgers"])
    try:
        history = store.read_recent_snapshots(
            iso2, before=run_as_of, limit=instrument.SCORING["carry_forward_runs"])
    except Exception as hist_err:
        logger.warning(f"[score] {iso2}: no history for carry-forward: {hist_err}")
        history = []
    scoring = combine.combine(
        answer=answer, data=data, article_ids=article_ids,
        run_date=run_as_of, history=history,
        validation={"violations": violations, "counts": counts},
    )
    cf = scoring["carry"]
    logger.info(f"[score] {iso2}: carry-forward saw {cf['history_rows']} snapshot(s), "
                f"{cf['usable_rows']} usable, carried {cf['carried']}"
                + (f": {[(c['question'], c['level'], c['from']) for c in scoring['carry_log']]}"
                   if scoring["carry_log"] else ""))
    return scoring


def _top_articles(items: list[Article], scoring: ScoringResult, iso2: str, country_name: str,
                  global_alert_pool: list[dict[str, Any]]) -> list[TopArticle]:
    """Return the dashboard's top three, enriched, after adding them to the global alert pool.

    They are the articles read in full, in the gate's order, then the next non-walls, so the dashboard
    shows what the score was made from; `impact` is the article's weight.
    """
    weight_by_id = {w["id"]: w["weight"] for w in scoring["article_weights"]}
    top_items = [it for it in items if it["body_status"] in ("full", "clipped")]
    top_items += [it for it in items if it not in top_items
                  and it["body_quality"] != "not_article"]
    top_items = top_items[:3]

    # Only the top three get the paid scraper, for a missing image or date.
    cb_token = _crawlbase_token()
    if cb_token:
        for it in top_items:
            if it.get("image"):
                continue
            link = it.get("publisher_link") or it.get("link") or ""
            if not isinstance(link, str) or not link.startswith("http"):
                continue
            rec = crawlbase_scrape_one(link, cb_token, respect_robots=True)
            if rec.get("error") or rec.get("skipped"):
                continue
            if rec.get("image_url"):
                it["image"] = rec["image_url"]
            if (not it.get("published")) and rec.get("published_at"):
                it["published"] = rec["published_at"]

    top_articles = []
    for r, it in enumerate(top_items, start=1):
        top_articles.append({
            "rank": r,
            "id": it.get("id"),
            "url": it.get("publisher_link") or it.get("link") or "",
            "title": it.get("title") or "",
            "source": it.get("source") or "",
            "published_at": it.get("page_published_at") or it.get("published") or None,
            "impact": weight_by_id.get(it.get("id")),
            "summary": it.get("summary") or it.get("snippet") or "",
            "image": it.get("image"),
        })

    for a in top_articles:
        global_alert_pool.append({**a, "country_iso2": iso2, "country_name": country_name})
    return top_articles


def _write_snapshot(iso2: str, run_as_of: date, *, scoring: ScoringResult, census: Census, payload_tokens: int,
                    input_sha: str, badge: dict[str, Any] | None, top_articles: list[TopArticle],
                    items: list[Article],
                    gate: GateResult, stories: StoryCheck, econ: Economics, built: AssembledCountry) -> None:
    """Write the country's week; `store.upsert_snapshot` refuses a row without its manifest."""
    versions = census["versions"]
    store.upsert_snapshot({
        "country_iso2": iso2,
        "run_date": run_as_of,
        "score_12m": scoring["score_12m"],
        "score_3m": scoring["score_3m"],
        "friction_score": scoring["ledger_ints"]["friction"],
        "order_score": scoring["ledger_ints"]["order"],
        "information_score": scoring["ledger_ints"]["information"],
        # A stress reading like the other three (0 is the most vitality); never in the composite.
        "edge_score": scoring["ledger_ints"]["edge"],
        "condition_flags": scoring["condition_flags"],
        "bullet_summary": scoring["bullet_summary"],
        "subscore_evidence": scoring["subscore_text"],
        "article_scores": scoring["article_weights"],
        "top_articles": top_articles,
        "evidence_coverage": census["evidence_coverage"],
        "coverage_components": census["coverage_components"],
        "payload_fingerprint": census["payload_fingerprint"],
        "prompt_version": versions.get("prompt_version"),
        "data_version": versions.get("data_version"),
        "scoring_model": versions.get("scoring_model"),
        "digest_model": versions.get("digest_model"),
        "gate_model": versions.get("gate_model"),
        "seed": versions.get("seed"),
        "git_sha": versions.get("git_sha"),
        "payload_tokens": payload_tokens,
        "scorer_input_sha256": input_sha,
        "scoring_params": assemble.SCORING_SPEC.stamp(),
        "restricted_badge": badge,
        # What makes the week comparable with the next and re-derivable.
        "manifest": {
            "census": census,
            "selected": [
                {"id": a.get("id"),
                 "url": a.get("publisher_link") or a.get("link"),
                 "content_sha256": gather.body_hash(a),
                 "body_status": a.get("body_status"),
                 "body_quality": a.get("body_quality"),
                 # The title as read: the masked digest's cache key hashes it, and a later fetch overwrites the row's.
                 "title": a.get("title"),
                 "themes": a.get("themes") or []}
                for a in items
            ],
            # The rejections themselves, so "was the gate right?" can be asked without recomputing a cache key.
            "rejected": gate["rejected"],
            # Eligible articles set aside as another outlet's telling of a kept story, and how they were found.
            "same_story": {"method": stories["method"],
                           "problem": stories["problem"],
                           "articles": gate["same_story"]
                           + built["post_selection_same_story"]},
            "indicators": [
                {"code": i["code"], "period": i["period"], "source": i["source"],
                 "as_of": i["as_of"], "as_of_scheme": i["as_of_scheme"]}
                for led in econ["ledgers"].values()
                for i in led["indicators"]
            ],
            # Every answer, carried flag and intermediate value behind the score.
            "scoring": scoring,
        },
    })


def _record_scorer_calls(iso2: str, run_as_of: date, input_sha: str, merge: MergeRecord,
                         calls: list[ScorerCall]) -> None:
    """Store every raw call behind the merge as a `scorer-calls` diagnostic, beside the snapshot."""
    try:
        store.write_diagnostic(
            country_iso2=iso2, run_date=run_as_of, kind="scorer-calls",
            model=assemble.SCORING_SPEC.model, variant=assemble.SCORING_SPEC.tag(),
            payload={"scorer_input_sha256": input_sha, "prompt_version": instrument.PROMPT_VERSION,
                     "request": assemble.SCORING_SPEC.params(), "merge": merge,
                     "calls": [{"i": i, "failed": c["failed"], "answer": c["answer"], "raw": c["raw"],
                                "violations": c["violations"], "counts": c["counts"], "meta": c["meta"]}
                               for i, c in enumerate(calls)]},
        )
    except Exception as e:
        logger.warning(f"[score] {iso2}: raw calls not recorded: {e}")


def _outlook_and_watch(iso2: str, run_as_of: date, run_git_sha: str | None, run_meter: usage.Meter) -> None:
    """Run the outlook and the watch list after the score is written, and record them in the ledger.

    A failure is recorded and the country still counts as scored; the test set also runs the diagnostic arms.
    """
    outlook_failed = None
    outlook_cost = 0.0
    try:
        spend_at = run_meter.spend_usd
        week = outlook_run.run_week(iso2, run_as_of, meter=run_meter,
                                arms=iso2 in roster_mod.TEST_SET)
        outlook_failed = week["outlook"].get("failed")
        outlook_cost = run_meter.spend_usd - spend_at
        outlook_detail = {
            "violations": len(week["outlook"].get("violations") or []),
            "payload_tokens": week["outlook"].get("payload_tokens"),
            "skipped": week["outlook"].get("skipped"),
            "arms": sorted(week["arms"]),
        }
    except Exception as outlook_err:
        outlook_failed = str(outlook_err)
        outlook_detail = {}
    if outlook_failed:
        logger.warning(f"[outlook] {iso2} ERROR: {outlook_failed}")
    try:
        store.write_ledger(
            job_type="outlook", country_iso2=iso2, run_date=run_as_of,
            status="error" if outlook_failed else "ok", git_sha=run_git_sha,
            spend_usd=round(outlook_cost, 6), detail=outlook_detail,
            error=outlook_failed[:500] if outlook_failed else None,
        )
    except Exception as ledger_err:
        logger.warning(f"[ledger] outlook {iso2} not recorded: {ledger_err}")


# --- After the loop -------------------------------------------------------------

def _canary(budget_stop: str | None, run_meter: usage.Meter, run_as_of: date) -> tuple[dict[str, Any], str | None]:
    """Re-score the frozen canary payload unless the cap stopped the run; returns ``(canary_row, budget_stop)``.

    The scorer model has no dated snapshot, so this is where a change under the same id shows; it never stops the run.
    """
    canary_row: dict[str, Any] = {}
    try:
        if budget_stop is None:
            run_meter.check(instrument.WEEKLY_CAP_USD)
            canary_row = canary.run_canary(assemble.SCORING_SPEC, run_meter, run_as_of)
    except usage.BudgetExhausted as e:
        budget_stop = f"{e}; the canary was not run"
        logger.warning(f"[run] STOPPED at the weekly cap: {budget_stop}")
    except Exception as e:
        logger.warning(f"[run] canary ERROR: {e}")
    return canary_row, budget_stop


def _print_run_table(per_country: list[dict[str, Any]], canary_row: dict[str, Any]) -> None:
    """Log the run's shape: countries scored, wall-clock, spend, scorer calls, the slowest, failures, canary."""
    if per_country:
        ok = [c for c in per_country if c["outcome"] == "ok"]
        failed = [c for c in per_country if c["outcome"] != "ok"]
        total_s = sum(c["seconds"] for c in per_country)
        total_usd = sum(c["usd"] for c in per_country)
        times = sorted(c["seconds"] for c in per_country)
        median_s = times[len(times) // 2]
        logger.info("")
        logger.info(f"[run] {len(ok)}/{len(per_country)} countries scored, "
                    f"{len(failed)} failed")
        logger.info(f"[run] wall-clock {total_s / 60:.1f} min total, "
                    f"{median_s:.1f}s median per country, "
                    f"{total_s / len(per_country):.1f}s mean")
        logger.info(f"[run] spend ${total_usd:.4f} total, "
                    f"${total_usd / max(len(ok), 1):.4f} per scored country")
        extended = [c for c in ok if c.get("extended")]
        extended_text = ", ".join(f"{c['iso2']} k={c['calls']}" for c in extended)
        logger.info(f"[run] scorer calls {sum(c.get('calls') or 0 for c in ok)} over {len(ok)} countries; "
                    f"{len(extended)} split vote(s) extended"
                    + (f": {extended_text}" if extended else ""))
        slowest = sorted(per_country, key=lambda c: -c["seconds"])[:5]
        logger.info(f"[run] slowest: "
                    + ", ".join(f"{c['iso2']} {c['seconds']:.0f}s" for c in slowest))
        if failed:
            for c in failed:
                logger.warning(f"[run] FAILED {c['iso2']}: {c['outcome'][:120]}")
        if canary_row.get("line"):
            logger.info(canary_row["line"])


def _rank_alerts(budget_stop: str | None, run_meter: usage.Meter, global_alert_pool: list[dict[str, Any]],
                 run_as_of: date, countries_run: int) -> None:
    """Rank the pooled top-three articles for the global economy and store the top N, guarded.

    A run of part of the roster leaves alerts already stored for its date alone: its pool is not the day's.
    """
    try:
        if budget_stop is not None:
            raise usage.BudgetExhausted(f"alerts not ranked: {budget_stop}")
        if _keeps_stored_alerts(run_as_of, countries_run):
            return
        run_meter.check(instrument.WEEKLY_CAP_USD)
        ranked_alerts = alerts_ranker.rank_global_alerts(global_alert_pool, meter=run_meter)
        if ranked_alerts:
            feeds.upsert_news_alerts(ranked_alerts, run_date=run_as_of)
            logger.info(f"[alerts] ranked {len(ranked_alerts)}/{len(global_alert_pool)} pooled articles, stored {len(ranked_alerts)}")
        else:
            logger.info(f"[alerts] no alerts ranked from {len(global_alert_pool)} pooled articles (skipping upsert)")
    except Exception as e:
        logger.warning(f"[alerts] ERROR: {e}")


def _keeps_stored_alerts(run_as_of: date, countries_run: int) -> bool:
    """Return True, logging why, when a run of part of the roster must not replace the alerts stored for its date."""
    roster_size = len(roster_mod.COUNTRY_ROSTER)
    if countries_run >= roster_size:
        return False
    try:
        stored = feeds.count_news_alerts(run_as_of)
    except Exception as e:
        # Unknown is treated as stored: replacing a full day's feed is the harm this check exists to prevent.
        logger.warning(f"[alerts] ERROR: could not read the alerts stored for {run_as_of} ({e}); "
                       f"kept them: this run scored {countries_run} of {roster_size} countries")
        return True
    if stored:
        logger.info(f"[alerts] kept the {stored} alerts already stored for {run_as_of}: "
                    f"this run scored {countries_run} of {roster_size} countries")
        return True
    return False


def _close_run_ledger(run_as_of: date, run_started_at: datetime, run_git_sha: str | None,
                      run_meter: usage.Meter, per_country: list[dict[str, Any]], canary_row: dict[str, Any],
                      budget_stop: str | None) -> None:
    """Close the run's ledger row: ok or budget_exhausted, its spend, failures and canary status."""
    try:
        store.write_ledger(
            job_type="run", run_date=run_as_of, status="ok" if budget_stop is None else "budget_exhausted",
            started_at=run_started_at,
            finished_at=datetime.now(timezone.utc), git_sha=run_git_sha,
            input_tokens=run_meter.input_tokens,
            output_tokens=run_meter.output_tokens,
            spend_usd=round(run_meter.spend_usd, 6),
            detail={"countries": len(per_country),
                    "failed": [c["iso2"] for c in per_country
                               if c["outcome"] != "ok"],
                    "canary": canary_row.get("status"),
                    "budget": budget_stop},
        )
    except Exception as e:
        logger.warning(f"[ledger] run not recorded: {e}")


def _grade_forecasts(run_as_of: date) -> None:
    """Grade every matured outlook and rewrite the calibration memo, from the record, guarded."""
    try:
        forecast_grade.run(run_as_of)
        forecast_report.write_lessons(run_as_of)
    except Exception as e:
        logger.warning(f"[forecast-eval] ERROR: {e}")


def _write_quality_report(run_as_of: date) -> None:
    """Print the weekly quality report, every run, guarded."""
    try:
        quality_report.run_report(run_as_of)
    except Exception as e:
        logger.warning(f"[report] ERROR: {e}")

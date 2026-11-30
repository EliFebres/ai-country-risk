"""The weekly ETL, end to end: the run's table of contents and its stages.

`run_etl` reads top to bottom as the run does: open the run (one date, the
same-day guard, the run's ledger row), the feeds (roster, schema, prompt text,
panels, the economic calendar, the IMF refresh), the country loop, then the
canary, the run's table, the global alerts, the spend, the run's closing row,
the forecast ledger and the quality report. Each stage below is the block that
stood in `run_etl`, cut out whole; the work they call lives beside what it
serves: `data_fetching.panels`, `news_fetching.gather`, `llm.selection`,
`llm.settle` and `llm.assemble`.

Every phase except the country loop is individually guarded, so one upstream
outage cannot take the run with it; the country loop guards each country the
same way.

This module lives in util/ because the ETL is the one piece of work that reaches
into every other folder - data_fetching, news_fetching, llm and data_upsert - so
it belongs to none of them.
"""

import os
import pathlib
import time

from typing import Any, Dict, List, Optional, Tuple
from datetime import datetime, timezone, timedelta

# --- Internal Imports -------------------------------------------
from backend.util import indicators, roster as roster_mod
from backend.data_fetching import market_config
from backend.util import db
from backend.util import provenance
from backend.util import usage
from backend.util import paths
from backend.util.dates import utc_minute_stamp
from backend.data_fetching import structural_facts
from backend.data_fetching import panels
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
from backend.util.shapes import TopArticle

# --- Paths ------------------------------------------------------------------
BACKEND_DIR    = paths.BACKEND_DIR
PROCESSED_DATA = paths.PANEL_DIR


# --- Helpers ----------------------------------------------------------------
def _crawlbase_token() -> str:
    # Prefer JS token, then standard token
    return os.getenv("CRAWLBASE_JS_TOKEN") or os.getenv("CRAWLBASE_TOKEN") or ""

def _parse_date_for_sort(date_str: str | None):
    """Parse publication date for sorting. Returns datetime(1970-01-01) for invalid/missing dates."""
    if not date_str:
        return datetime(1970, 1, 1)
    try:
        # Try ISO (allow trailing Z)
        return datetime.fromisoformat(date_str.replace('Z', '+00:00'))
    except Exception:
        pass
    try:
        # Try date-only
        return datetime.strptime(date_str[:10], "%Y-%m-%d")
    except Exception:
        return datetime(1970, 1, 1)

def seed_roster() -> int:
    """Write the roster into ``country`` and read it back, returning the row count.

    The readback is the point. A seed that silently wrote nothing would otherwise
    surface much later as a foreign-key error against a country nobody was
    looking at, so the run asserts that what the roster promised actually arrived
    rather than trusting that the write returned without raising.

    Raises:
        RuntimeError: if any roster country is not readable afterwards.
    """
    facts = structural_facts.load()
    enriched = []
    for c in roster_mod.COUNTRY_ROSTER:
        f = facts.get(c["iso2"], {})
        enriched.append({
            "iso2": c["iso2"], "iso3": c["iso3"], "name": c["name"],
            # What retrieval actually asks for, stored rather than left as a
            # constant only the fetcher knows about.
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
    print(f"[roster] seeded {written} countries, {len(seeded)} readable")
    return written


def run_etl(
    only: Optional[List[str]] = None,
    dump_dir: Optional[pathlib.Path] = None,
) -> None:
    """Loop countries → payload → news → gate → digests → score → census → DB.

    Args:
        only: ISO-2 codes to run instead of the whole roster. For verification
            and for re-running one country after a failure; the scheduled run
            passes nothing and covers everything.
        dump_dir: If set, write each country's serialized payload here as it is
            sent. Verification reads these rather than rebuilding the payload
            from stored parts — a reconstruction can agree with itself and still
            differ from what the model actually received.
    """
    roster = [c for c in roster_mod.COUNTRY_ROSTER
              if not only or c["iso2"] in {x.upper() for x in only}]
    if only:
        print(f"[run] limited to {[c['iso2'] for c in roster]}")
    print(f"=== AI Country Risk run started at {utc_minute_stamp(datetime.now(timezone.utc))} UTC ===")

    # Every paid call in this run is metered, so the run can say what it cost
    # rather than leaving it to the invoice.
    run_meter = usage.Meter()

    # ONE date for the whole run, read once. Reading the clock per country puts
    # a run that crosses midnight UTC on two dates — the 48-country pass on
    # 2026-09-22 split 34/14 across two days, and because the census and the
    # snapshot each read the clock separately they disagreed by one country,
    # leaving that country's score with no census to join to. A weekly rating is
    # a statement about a week, not about the minute its row was written.
    run_as_of = datetime.now(timezone.utc).date()
    run_git_sha = provenance.git_sha()
    db.announce()
    print(f"[run] stamping every row for this run as_of={run_as_of}")
    client.announce_params()

    roster = _skip_scored_today(roster, run_as_of)
    if roster is None:
        return
    run_started_at = _open_run_ledger(roster, only, run_as_of, run_git_sha)

    _provision(run_git_sha)
    # 0) Ensure/Backfill panels per country (incremental, idempotent)
    #    World Bank indicators are fetched per-country; non-WB indicators
    #    (Political Corruption Index) are merged in via merge_extra_indicators.
    panels.ensure_missing_country_panels(
        root=PROCESSED_DATA,
        indicators=indicators.INDICATORS,
        start=None,
        end=None,
        roster=roster,
    )
    _economic_calendar(run_as_of, run_meter)
    _refresh_imf(roster)

    per_country, global_alert_pool, budget_stop = _country_loop(
        roster, run_as_of, run_git_sha, run_meter, dump_dir)

    canary_row, budget_stop = _canary(budget_stop, run_meter, run_as_of)
    _print_run_table(per_country, canary_row)
    _rank_alerts(budget_stop, run_meter, global_alert_pool, run_as_of)
    # What the run actually cost, from the usage the provider reported rather
    # than from an estimate. A run that cannot say what it spent is a run whose
    # budget cap is decoration.
    print(run_meter.summary())
    _close_run_ledger(run_as_of, run_started_at, run_git_sha, run_meter, per_country, canary_row, budget_stop)
    _grade_forecasts(run_as_of)
    _write_quality_report(run_as_of)

    print(f"=== Run finished at {utc_minute_stamp(datetime.now(timezone.utc))} UTC ===")


# --- Opening the run --------------------------------------------------------

def _skip_scored_today(roster: List[Dict], run_as_of) -> Optional[List[Dict]]:
    """The roster less every country already scored on `run_as_of`, or None when
    nothing is left to run."""
    # The same-day guard. A snapshot is immutable once stamped, so a second
    # run on the same UTC date can only be refused by `StampConflict` — and
    # that check sat after the scorer, so a re-run paid for every country and
    # then refused every one. A country already written today is skipped
    # before anything is fetched or paid for.
    already = []
    for c in roster:
        try:
            if store.read_snapshot(c["iso2"], run_as_of):
                already.append(c["iso2"])
        except Exception as e:
            print(f"[run] same-day check failed for {c['iso2']} ({e}); running it")
    if already:
        print(f"[run] already scored on {run_as_of}, skipped: {already}. Re-run after the UTC date turns.")
        roster = [c for c in roster if c["iso2"] not in set(already)]
        if not roster:
            print("[run] nothing left to run today")
            return None
    return roster


def _open_run_ledger(roster: List[Dict], only: Optional[List[str]], run_as_of, run_git_sha) -> datetime:
    """Write the run's own ledger row as `running`; returns its `started_at`."""
    # The run-level row is opened before any work and closed at the end. Written
    # only at the end, an interrupted run leaves nothing at run level at all:
    # the 2026-09-23 week-one run left nine per-country error rows and no sign
    # that the run itself never finished. A row still 'running' says so.
    # The close writes the same `started_at`: it is in the key (step 7a).
    run_started_at = datetime.now(timezone.utc)
    try:
        store.write_ledger(
            job_type="run", run_date=run_as_of, status="running",
            started_at=run_started_at, git_sha=run_git_sha,
            detail={"only": sorted(c["iso2"] for c in roster) if only else None},
        )
    except Exception as e:
        print(f"[ledger] run start not recorded: {e}")
    return run_started_at


# --- The feeds ----------------------------------------------------------------

def _provision(run_git_sha) -> None:
    """The roster, the schema and the prompt text, before anything reads them."""
    # 0a) Seed the roster into `country`. It has to come first: every other
    #     table's foreign key points at it.
    seed_roster()

    # 0b) Provision the rest of the schema. `ensure_schema` verifies after it
    #     provisions, because a CREATE TABLE IF NOT EXISTS that returns without
    #     raising is not evidence that the table is there.
    store.ensure_schema()

    # 0c) The prompt text, content-addressed by its own version, so a stored
    #     week's prompt can be read back without the commit that wrote it.
    #     Written once per version; the cache's DO NOTHING keeps it idempotent.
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
        print(f"[run] prompt text not recorded: {e}")


def _economic_calendar(run_as_of, run_meter: usage.Meter) -> None:
    # 0b) Economic calendar (FMP) for the front-end Econ Calendar pane. Guarded
    #     so a calendar failure never aborts the country/risk loop below.
    try:
        events = fmp_calendar_fetch.fetch_economic_calendar()
        if events:
            # AI-rank the next-14-day subset by importance to investors (US-tilted).
            # Failure here must not block the upsert, so it is guarded separately.
            cutoff = datetime.now(timezone.utc) + timedelta(days=market_config.CAL_RANK_HORIZON_DAYS)
            # Low rows (kept since step 7a for the outlook's block only) are
            # not ranked: the pane never shows them.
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
                print(f"[econ-calendar] AI-ranked {len(scores)}/{len(subset)} next-14d events")
            except Exception as rank_err:
                print(f"[econ-calendar] ranking ERROR: {rank_err}")

            # The watch list confirms calendar releases before the upsert
            # prunes the rows that have passed: the only moment an actual
            # is visible. Guarded: a confirmation failure is not a calendar
            # failure.
            try:
                confirmed = watch.confirm_calendar(run_as_of)
                if confirmed:
                    print(f"[watch] {confirmed} calendar item(s) confirmed by the feed")
            except Exception as watch_err:
                print(f"[watch] calendar confirmation ERROR: {watch_err}")

            feeds.upsert_economic_events(events)
            print(f"[econ-calendar] upserted {len(events)} events")
        else:
            print("[econ-calendar] no events fetched (skipping upsert)")
    except Exception as e:
        print(f"[econ-calendar] ERROR: {e}")


def _refresh_imf(roster: List[Dict]) -> None:
    # 0c) Refresh fast-moving indicators (Inflation) from the IMF at monthly
    #     frequency into `indicator_series`. World Bank values are annual and lag
    #     1–2 years, so the sub-annual observation sits beside them at its own
    #     period. Guarded per-country so an IMF gap or outage never blocks
    #     the risk loop below.
    if indicators.IMF_RECENT_INDICATORS:
        refreshed = 0
        for c in roster:
            try:
                recent = imf_macro_fetch.fetch_recent_indicators(c["iso3"])
                if recent:
                    # Sub-annual observations join the same series as everything
                    # else. `recent_indicator` held one row per pair, overwritten
                    # in place, which made it useless for anything but "latest".
                    store.upsert_indicator_series(
                        panels.imf_series_rows(c["iso2"], recent)
                    )
                    refreshed += 1
            except Exception as e:
                print(f"[imf-refresh] {c['iso2']} ERROR: {e}")
        print(f"[imf-refresh] refreshed {refreshed}/{len(roster)} countries")


# --- The countries --------------------------------------------------------------

def _country_loop(roster: List[Dict], run_as_of, run_git_sha, run_meter: usage.Meter,
                  dump_dir: Optional[pathlib.Path]) -> Tuple[List[Dict], List[Dict], Optional[str]]:
    """Every country in roster order, stopping between countries at the weekly
    cap. Returns ``(per_country, global_alert_pool, budget_stop)``."""
    # Map "Country_Name" → "iso2" from the hardcoded roster
    country_map = {c["name"]: c["iso2"] for c in roster}

    # Pool every country's Top-3 articles for the post-loop global alert ranking.
    global_alert_pool: List[Dict] = []

    # Per-country wall-clock and spend. This is the weekly run's real cost, and
    # it should be on the record from the first full pass rather than estimated
    # later from an invoice.
    per_country: List[Dict] = []

    # The weekly cap (step 7b). Checked before each country's paid work, so
    # the run stops between countries, never inside one; what was scored
    # stays scored.
    budget_stop: Optional[str] = None
    countries = list(country_map.items())
    for position, (country_name, iso2) in enumerate(countries):
        try:
            run_meter.check(instrument.WEEKLY_CAP_USD)
        except usage.BudgetExhausted as e:
            left = [code for _, code in countries[position:]]
            budget_stop = f"{e}; not scored: {left}"
            print(f"[run] STOPPED at the weekly cap: {budget_stop}")
            break
        _run_country(country_name, iso2, run_as_of, run_git_sha, run_meter, dump_dir,
                     global_alert_pool, per_country)
    return per_country, global_alert_pool, budget_stop


def _run_country(country_name: str, iso2: str, run_as_of, run_git_sha, run_meter: usage.Meter,
                 dump_dir: Optional[pathlib.Path], global_alert_pool: List[Dict],
                 per_country: List[Dict]) -> None:
    """One country, guarded: its paid work, then its time, spend and ledger row
    whatever happened."""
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
        print(f"[{iso2}] ERROR: {e}")

    elapsed = time.monotonic() - started
    spent = run_meter.spend_usd - spend_before
    per_country.append(
        {"iso2": iso2, "seconds": round(elapsed, 1),
         "usd": round(spent, 4), "outcome": outcome,
         "calls": (merge or {}).get("k") if outcome == "ok" else None,
         "extended": bool((merge or {}).get("extended")) if outcome == "ok" else None}
    )
    print(f"[time] {iso2}: {elapsed:.1f}s, ${spent:.4f}")

    # One ledger row per unit of work, carrying where it ran and what it
    # cost. A weekly job nobody can bill or locate is one nobody can debug.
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
        print(f"[ledger] {iso2} not recorded: {e}")


def _score_country(country_name: str, iso2: str, run_as_of, run_git_sha, run_meter: usage.Meter,
                   dump_dir: Optional[pathlib.Path], global_alert_pool: List[Dict]) -> Dict:
    """One country's paid work, from its payload to its outlook's ledger row.
    Returns the vote's merge record."""
    built = assemble.assemble_country(country_name, iso2, run_as_of, run_meter, dump_dir)
    items, gate, stories = built["items"], built["gate"], built["stories"]
    econ, census = built["econ"], built["census"]
    scoring_payload, article_ids = built["scoring_payload"], built["article_ids"]
    payload_tokens = built["payload_tokens"]

    input_sha = _record_scorer_input(iso2, scoring_payload, payload_tokens, census, run_as_of)
    calls, scored, merge, violations, counts, answer = _vote(
        iso2, scoring_payload, article_ids, input_sha, census, run_as_of, run_meter)
    scoring = _combine_week(iso2, econ, answer, article_ids, run_as_of, violations, counts)

    if scored["badge"]:
        # Observation only. The rating stays the model's own; the legal
        # fact sits beside it.
        print(f"[score] {iso2}: RESTRICTED — {scored['badge']['rule'][:90]}")

    top_articles = _top_articles(items, scoring, iso2, country_name, global_alert_pool)
    _write_snapshot(iso2, run_as_of, scoring=scoring, census=census, payload_tokens=payload_tokens,
                    input_sha=input_sha, scored=scored, top_articles=top_articles, items=items, gate=gate,
                    stories=stories, econ=econ, built=built)
    _record_scorer_calls(iso2, run_as_of, input_sha, merge, calls)

    li = scoring["ledger_ints"]
    print(
        f"[{iso2}] score_12m={scoring['score_12m']} score_3m={scoring['score_3m']} "
        f"ledgers friction={li['friction']} order={li['order']} "
        f"information={li['information']} edge={li['edge']} "
        f"coverage={census['evidence_coverage']}"
    )

    _outlook_and_watch(iso2, run_as_of, run_git_sha, run_meter)
    return merge


def _record_scorer_input(iso2: str, scoring_payload: Dict, payload_tokens: int, census: Dict, run_as_of) -> str:
    """Store the exact user turn before the scorer runs; returns its sha256."""
    # The user turn exactly as it is about to be sent, kept whole and
    # content-addressed, before the scorer runs: a week whose scorer
    # failed still records what it was asked. The row's
    # `scorer_input_sha256` points at it. JSONB would reorder the
    # keys, so the serialised string is what is stored.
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
        print(f"[score] {iso2}: scorer input not recorded: {e}")
    census["versions"]["scorer_input_sha256"] = input_sha
    return input_sha


def _vote(iso2: str, scoring_payload: Dict, article_ids: List[str], input_sha: str, census: Dict, run_as_of,
          run_meter: usage.Meter) -> Tuple[List[Dict], Dict, Dict, List[Dict], Dict[str, int], Dict]:
    """The scorer's calls, merged by the vote. Returns ``(calls, scored, merge,
    violations, counts, answer)``."""
    # The model answers the checklist; it is never asked for a score.
    # It reads the masked payload under the masked label. Three calls
    # merged by per-question median when unanimous; a split vote gets
    # more calls, merged by plurality (`combine.run_scoring`, step 5e).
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
    assert all(c["sent_sha256"] == input_sha for c in calls), "the scorer was sent other bytes than recorded"
    print(f"[score] {iso2}: {merge['k']} call(s), "
          f"{'unanimous at 3' if not merge['extended'] else 'split vote, extended'}"
          + (f", tied at the end: {merge['tied']}" if merge.get("tied") else ""))
    census["versions"]["scoring_calls"] = merge["k"]
    census["versions"]["merge_extended"] = bool(merge["extended"])

    violations = [v for c in calls for v in c["violations"]]
    counts: Dict[str, int] = {}
    for c in calls:
        for k, v in (c.get("counts") or {}).items():
            counts[k] = counts.get(k, 0) + v
    if violations:
        # Counted rather than swallowed. A level that lost its evidence
        # and became null is a different reading from one the model
        # left null, and the row should be able to tell them apart.
        print(f"[score] {iso2}: {len(violations)} validation note(s): "
              f"{[v['field'] + ':' + v['problem'] for v in violations][:6]}")
        census["versions"]["schema_violations"] = len(violations)
        census["versions"]["violations"] = violations
        census["versions"]["validation_counts"] = counts

    answer = result["answer"]
    return calls, scored, merge, violations, counts, answer


def _combine_week(iso2: str, econ: Dict, answer: Dict, article_ids: List[str], run_as_of,
                  violations: List[Dict], counts: Dict[str, int]) -> Dict:
    """The data half and the arithmetic, with carry-forward from the country's
    recent weeks. Returns the scoring record."""
    # The data half: each scored indicator on its fixed scale. Then
    # the arithmetic, with last weeks' answers for the null
    # carry-forward: a quiet week is not a good week.
    data = data_score.ledger_data_scores(econ["ledgers"])
    try:
        history = store.read_recent_snapshots(
            iso2, before=run_as_of, limit=instrument.SCORING["carry_forward_runs"])
    except Exception as hist_err:
        print(f"[score] {iso2}: no history for carry-forward: {hist_err}")
        history = []
    scoring = combine.combine(
        answer=answer, data=data, article_ids=article_ids,
        run_date=run_as_of, history=history,
        validation={"violations": violations, "counts": counts},
    )
    cf = scoring["carry"]
    print(f"[score] {iso2}: carry-forward saw {cf['history_rows']} snapshot(s), "
          f"{cf['usable_rows']} usable, carried {cf['carried']}"
          + (f": {[(c['question'], c['level'], c['from']) for c in scoring['carry_log']]}"
             if scoring["carry_log"] else ""))
    return scoring


def _top_articles(items: List[Dict], scoring: Dict, iso2: str, country_name: str,
                  global_alert_pool: List[Dict]) -> List[TopArticle]:
    """The dashboard's top three, enriched, and added to the global alert pool."""
    # 4) The top three are the articles the model read in full — the
    #    first three the digest called `full`, in the gate's own order —
    #    so what the dashboard shows and what the score was made from
    #    cannot diverge. If fewer than three were read in full, the
    #    rest come next in gate order; a wall is never one of them.
    #    `impact` is the article's weight: the sum of the levels of the
    #    questions that cited it.
    weight_by_id = {w["id"]: w["weight"] for w in scoring["article_weights"]}
    top_items = [it for it in items if it["body_status"] in ("full", "clipped")]
    top_items += [it for it in items if it not in top_items
                  and it["body_quality"] != "not_article"]
    top_items = top_items[:3]

    # 5) Enrich ONLY the Top-3 with missing images using the advanced scraper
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

    # 6) Build Top-3 payload AFTER enrichment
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

    # 6b) Add this country's Top-3 to the global alert pool (ranked after the loop)
    for a in top_articles:
        global_alert_pool.append({**a, "country_iso2": iso2, "country_name": country_name})
    return top_articles


def _write_snapshot(iso2: str, run_as_of, *, scoring: Dict, census: Dict, payload_tokens: int, input_sha: str,
                    scored: Dict, top_articles: List[Dict], items: List[Dict], gate: Dict, stories: Dict,
                    econ: Dict, built: Dict) -> None:
    # 7) Write the week down. The manifest is what makes this row
    #    comparable with next week's, and `store.upsert_snapshot`
    #    refuses a row without one.
    versions = census["versions"]
    store.upsert_snapshot({
        "country_iso2": iso2,
        "run_date": run_as_of,
        "score_12m": scoring["score_12m"],
        "score_3m": scoring["score_3m"],
        "friction_score": scoring["ledger_ints"]["friction"],
        "order_score": scoring["ledger_ints"]["order"],
        "information_score": scoring["ledger_ints"]["information"],
        # A stress reading like the other three since step 5b: 0 is the
        # most vitality in the roster, 100 the least. Never in the composite.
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
        "scoring_model": versions.get("scoring_model"),
        "digest_model": versions.get("digest_model"),
        "gate_model": versions.get("gate_model"),
        "seed": versions.get("seed"),
        "git_sha": versions.get("git_sha"),
        "payload_tokens": payload_tokens,
        "scorer_input_sha256": input_sha,
        "scoring_params": assemble.SCORING_SPEC.stamp(),
        "restricted_badge": scored["badge"],
        "manifest": {
            "census": census,
            "selected": [
                {"id": a.get("id"),
                 "url": a.get("publisher_link") or a.get("link"),
                 "content_sha256": gather.body_hash(a),
                 "body_status": a.get("body_status"),
                 "body_quality": a.get("body_quality"),
                 # Added 2026-11-28: the title as read. The masked
                 # digest's cache key hashes it, and the article row's
                 # title is overwritten by a later fetch of the same
                 # URL, so without it a rebuild can miss (TW 2026-11-09).
                 "title": a.get("title"),
                 "themes": a.get("themes") or []}
                for a in items
            ],
            # The rejections themselves, not just their counts. The labels also
            # live in `llm_artifact`, but only under a hash nobody can join on
            # by eye — and "was the gate right?" is a question somebody has to
            # be able to ask a week later without recomputing a cache key.
            "rejected": gate["rejected"],
            # Eligible articles set aside as another outlet's telling of
            # a story that was kept, and how the stories were found.
            "same_story": {"method": stories["method"],
                           "problem": stories["problem"],
                           "articles": gate["same_story"]
                           + built["post_selection_same_story"]},
            "indicators": [
                {"code": i["code"], "period": i["period"],
                 "as_of": i["as_of"], "as_of_scheme": i["as_of_scheme"]}
                for led in econ["ledgers"].values()
                for i in led["indicators"]
            ],
            # Every answer, percentile, carried flag and intermediate
            # value behind the score, so the row can be re-derived.
            "scoring": scoring,
        },
    })


def _record_scorer_calls(iso2: str, run_as_of, input_sha: str, merge: Dict, calls: List[Dict]) -> None:
    # 7a) Every raw call behind the merge, beside the row rather than in
    #     it: the manifest keeps the levels per call, this keeps the
    #     answers, the validator's findings and what the API reported.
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
        print(f"[score] {iso2}: raw calls not recorded: {e}")


def _outlook_and_watch(iso2: str, run_as_of, run_git_sha, run_meter: usage.Meter) -> None:
    # 8) The outlook, then the watch list, after the score is written.
    #    An addition to the product, not the product: a failure here
    #    is recorded in the ledger and the country still counts as
    #    scored. The diagnostic prompt variant runs on the test set.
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
        print(f"[outlook] {iso2} ERROR: {outlook_failed}")
    try:
        store.write_ledger(
            job_type="outlook", country_iso2=iso2, run_date=run_as_of,
            status="error" if outlook_failed else "ok", git_sha=run_git_sha,
            spend_usd=round(outlook_cost, 6), detail=outlook_detail,
            error=outlook_failed[:500] if outlook_failed else None,
        )
    except Exception as ledger_err:
        print(f"[ledger] outlook {iso2} not recorded: {ledger_err}")


# --- After the loop -------------------------------------------------------------

def _canary(budget_stop: Optional[str], run_meter: usage.Meter, run_as_of) -> Tuple[Dict[str, Any], Optional[str]]:
    """The canary, unless the cap stopped the run. Returns ``(canary_row, budget_stop)``."""
    # 7b) The canary: one frozen payload re-scored with the production scorer
    #     and held against its stored reference. The model has no dated
    #     snapshot, so this is the only place a change under the same id would
    #     show. It warns; it never stops the run.
    canary_row: Dict[str, Any] = {}
    try:
        if budget_stop is None:
            run_meter.check(instrument.WEEKLY_CAP_USD)
            canary_row = canary.run_canary(assemble.SCORING_SPEC, run_meter, run_as_of)
    except usage.BudgetExhausted as e:
        budget_stop = f"{e}; the canary was not run"
        print(f"[run] STOPPED at the weekly cap: {budget_stop}")
    except Exception as e:
        print(f"[run] canary ERROR: {e}")
    return canary_row, budget_stop


def _print_run_table(per_country: List[Dict], canary_row: Dict[str, Any]) -> None:
    # 7c) The run's own shape, printed as a table. A weekly job that cannot say
    #     what it cost or where it spent its time is one nobody can budget for.
    if per_country:
        ok = [c for c in per_country if c["outcome"] == "ok"]
        failed = [c for c in per_country if c["outcome"] != "ok"]
        total_s = sum(c["seconds"] for c in per_country)
        total_usd = sum(c["usd"] for c in per_country)
        times = sorted(c["seconds"] for c in per_country)
        median_s = times[len(times) // 2]
        print("")
        print(f"[run] {len(ok)}/{len(per_country)} countries scored, "
              f"{len(failed)} failed")
        print(f"[run] wall-clock {total_s / 60:.1f} min total, "
              f"{median_s:.1f}s median per country, "
              f"{total_s / len(per_country):.1f}s mean")
        print(f"[run] spend ${total_usd:.4f} total, "
              f"${total_usd / max(len(ok), 1):.4f} per scored country")
        extended = [c for c in ok if c.get("extended")]
        extended_text = ", ".join(f"{c['iso2']} k={c['calls']}" for c in extended)
        print(f"[run] scorer calls {sum(c.get('calls') or 0 for c in ok)} over {len(ok)} countries; "
              f"{len(extended)} split vote(s) extended"
              + (f": {extended_text}" if extended else ""))
        slowest = sorted(per_country, key=lambda c: -c["seconds"])[:5]
        print(f"[run] slowest: "
              + ", ".join(f"{c['iso2']} {c['seconds']:.0f}s" for c in slowest))
        if failed:
            for c in failed:
                print(f"[run] FAILED {c['iso2']}: {c['outcome'][:120]}")
        if canary_row.get("line"):
            print(canary_row["line"])


def _rank_alerts(budget_stop: Optional[str], run_meter: usage.Meter, global_alert_pool: List[Dict], run_as_of) -> None:
    # 8) Global news alerts: rank the pooled Top-3 articles by importance to the
    #    global economy and persist the top-N. Guarded so a failure here never
    #    affects the per-country snapshots already written above.
    try:
        if budget_stop is not None:
            raise usage.BudgetExhausted(f"alerts not ranked: {budget_stop}")
        run_meter.check(instrument.WEEKLY_CAP_USD)
        ranked_alerts = alerts_ranker.rank_global_alerts(global_alert_pool, meter=run_meter)
        if ranked_alerts:
            feeds.upsert_news_alerts(ranked_alerts, run_date=run_as_of)
            print(f"[alerts] ranked {len(ranked_alerts)}/{len(global_alert_pool)} pooled articles, stored {len(ranked_alerts)}")
        else:
            print(f"[alerts] no alerts ranked from {len(global_alert_pool)} pooled articles (skipping upsert)")
    except Exception as e:
        print(f"[alerts] ERROR: {e}")


def _close_run_ledger(run_as_of, run_started_at: datetime, run_git_sha, run_meter: usage.Meter,
                      per_country: List[Dict], canary_row: Dict[str, Any], budget_stop: Optional[str]) -> None:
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
        print(f"[ledger] run not recorded: {e}")


def _grade_forecasts(run_as_of) -> None:
    # 8b) The forecast ledger: grade every outlook whose horizon has matured,
    #     then rewrite the calibration memo if the grades changed it. Reads the
    #     record, like the quality report, so it is correct about weeks this
    #     process never saw.
    try:
        forecast_grade.run(run_as_of)
        forecast_report.write_lessons(run_as_of)
    except Exception as e:
        print(f"[forecast-eval] ERROR: {e}")


def _write_quality_report(run_as_of) -> None:
    # 9) The weekly quality report, every run. A report you have to remember to
    #    run is a report that stops being run.
    try:
        quality_report.run_report(run_as_of)
    except Exception as e:
        print(f"[report] ERROR: {e}")

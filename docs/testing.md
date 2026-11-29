# Testing (step 7b, 2026-11-29)

[![tests](https://github.com/EliFebres/ai-country-risk/actions/workflows/tests.yml/badge.svg?branch=backend-update)](https://github.com/EliFebres/ai-country-risk/actions/workflows/tests.yml)

`python backend/test.py` runs the backend suite. It runs on every push and pull request to `backend-update` and `main`, through `.github/workflows/tests.yml` on Python 3.12, with no secrets.

## Why the suite looks like this

Every bad defect this project shipped passed a test that asserted what the producer did, not what the consumer needed. Examples:
- WEO rows that nothing resolved.
- A digest cache that was never called.
- `Meter.check()` never invoked.
- Columns that were written but never read.

So each test here is written from the side that reads the guard, cache, writer or contract. Each test is named after the contract it guards, not the function it calls. Where one contract has many cases, it is one table-driven test.

(The brief cites `docs/v2-lessons-learned.md`. That file does not exist on this branch, so the lesson is stated here instead.)

## Ground rules, enforced

- **No network, database or model.** `backend/testing/conftest.py` enforces this for every test:
  - `backend/.env` is never loaded: `env.load` is replaced before any module imports it.
  - Every variable that names a service is removed.
  - Opening a socket, resolving a host, `psycopg2.connect`, `asyncpg.connect`, `util.db.connect` and constructing a `ChatOpenAI` all raise `NetworkForbidden`. psycopg2 connects through libpq, in C, so it is blocked by name as well as by socket.
  - A test that fakes one of these boundaries does so itself, with `monkeypatch`.
- **Postgres only on request.** A test that truly needs Postgres is marked `pg` and runs only with `RISK_TEST_PG=1`. None needs it today.
- **The store's SQL runs for real, in process.** `support.duck_db` creates any of the twelve tables from `schema.TABLES` in an in-memory DuckDB (already in `requirements.txt`). The store's own SQL then runs against it unchanged: `ON CONFLICT`, `DISTINCT ON`, `COALESCE`, the CHECK constraints. This is how the stamp, ledger, watch and reference-date tests work; there is no server and no socket.
- **Models are faked at the client boundary.** `support.FakeStructured` stands in for the structured client that `score_country`, `digest_text` and `masked_digest_articles` accept. The vote is driven through `run_scoring`'s `call_fn`. The gate, digest and story clients are replaced where `make_client` / `_client` builds them.
- **Fixtures come from stored data.** They are the step 5d, 6 and 7a measurements, Eli's label sheets in `docs/`, and fetcher samples recorded once by hand (below). Nothing a stored fixture covers was invented. The one exception is the article bodies in the replay test: no measurement stored them, so stand-ins of the length the payload says was read are used.
- **$0 spent.** No model was called.

### Fetcher samples

`backend/testing/record_fixtures.py` runs by hand only; the suite never calls it. It made one request per source on 2026-11-29: World Bank WDI and SPI, IMF CPI, RSF, PISA, the FMP calendar and Google News RSS. It trimmed each sample to what the parser needs and wrote it to `backend/testing/fixtures/`, with a `<name>.meta.json` sidecar giving the keyless source URL, the date fetched and what was cut.

- **FMP key.** The key is stripped from every saved URL and body. The script refuses to finish if the key's value appears anywhere in the fixtures folder; it was checked again before the commit.
- **PISA.** This sample keeps all 109 rows of Table I.1 (columns A–D only), because `fetch_pisa` refuses a table without its 81 country rows.
- **RSF.** This sample keeps the four spot-check countries `fetch_rsf` validates, plus Kuwait. It is trimmed as bytes, because the file is not UTF-8 throughout.
- **Google News.** Of the five items, one had its `<pubDate>` removed and one had its link replaced by a publisher URL, as the sidecar records.

To refresh the samples after a source changes format, rerun `record_fixtures.py` and fix whichever test fails.

## Part 1: the inventory

The verdicts:
- **covered:** a consumer-side test exists.
- **producer-only:** a test exists but asserts the implementation (a source grep, a DDL string, a call count).
- **uncovered:** no test.
- **not implemented:** the contract was stated but the code did not enforce it.

"After" names the test that now guards each row. Test files are in `backend/testing/`.

| Area | Contract | Where | Read by | Before | After: the consumer-side test |
|---|---|---|---|---|---|
| Scoring | The worked example: Kuwait 38 from data 27.99 / 39.33 / 65.55 and news 21.33 / 36.33 / 65.55 | the whole `combine.combine` path | everything that reads `score_12m` | uncovered | covered: `test_scoring::test_kuwait_worked_example_scores_38` |
| Scoring | Rule A: a null question takes the ledger's data score | `combine.news_scores` | `ledger_scores` → composite | covered | covered: `test_scoring::test_null_question_takes_ledger_data_score` |
| Scoring | A ledger is 0.5 data + 0.5 news, or the half that exists | `combine.ledger_scores` | composite | covered | covered: `test_scoring::test_a_ledger_is_half_data_half_news_or_the_half_that_exists` |
| Scoring | Composite 0.4/0.4/0.2, renormalised, rounded half up | `combine.composite_12m` | `score_12m` | covered | covered: `test_scoring::test_the_composite_is_weighted_40_40_20_…` |
| Scoring | `score_3m`: ±3 per event, capped at ±9, kept within 0–100 | `combine.event_adjustment`, `combine.combine` | `score_3m` | uncovered (cap) | covered: `test_scoring::test_scheduled_events_move_score_3m_by_3_each_capped_at_9`, `…stays_on_the_0_to_100_scale` |
| Scoring | `edge` never enters the composite | `constants.SCORING`, `composite_12m` | composite | covered | covered: `test_scoring::test_edge_never_enters_the_composite` |
| Validator | Evidence must be article ids that were sent | `validate.validate` | `combine` | covered | covered: `test_validator::test_evidence_must_be_article_ids_that_were_sent` |
| Validator | A level with no evidence is null (any level, not only 0) | `validate.validate` | `combine` | covered | covered: `test_validator::test_a_level_with_no_evidence_is_null_whatever_the_level` |
| Validator | Quote: normalised, at least 4 words, a substring of a cited article | `validate.quote_found`, `normalise_quote_text` | `combine` (via `score_country`) | uncovered | covered: `test_validator::test_a_quote_must_be_four_words_copied_from_a_cited_article`, `…_runs_in_production_scoring` |
| Validator | A level resting only on headlines is null | `validate.validate` | `combine` | uncovered | covered: `test_validator::test_a_level_resting_only_on_headlines_is_null` |
| Validator | Event date: the schema's ISO pattern | `validate._parse_date`, `EVENT_DATE_CONSTRAINT` | `score_3m` | uncovered; **week dates accepted** | covered, defect fixed: `test_validator::test_an_event_date_is_strict_iso_and_inside_90_days` |
| Validator | Event date written in its article | `validate.date_in_text` | `score_3m` | covered | covered: `test_validator::test_an_event_date_must_be_written_in_its_article` |
| Validator | Event inside 90 days after the run date | `validate.validate` | `score_3m` | covered | covered: `test_validator::test_an_event_date_is_strict_iso_and_inside_90_days` |
| Validator | An event is not a routine deadline (15 patterns) | `validate.is_routine_deadline` | `score_3m` | uncovered | covered: `test_validator::test_a_routine_deadline_is_not_a_scheduled_event` |
| Validator | Outlook: ISO due date inside 90 days, sent ids, open items only | `outlook_validate.validate_outlook` | `store.write_outlook`, watch ingest | uncovered | covered: `test_validator::test_an_outlook_…` (2) |
| Vote | 3 → 5 → 7 calls; plurality; a tie extends; the final tie takes the upper middle | `scoring.run_scoring`, `combine.vote_merge` | `combine` | uncovered | covered: `test_vote::test_a_split_vote_extends_to_five_then_seven_…`, `…final_tie_is_the_upper_middle…` |
| Vote | A question needs 3 answers (a fixed count, not a majority of calls) | `combine.vote_merge` | `combine` | uncovered | covered: `test_vote::test_fewer_than_three_answers_is_a_null_…` |
| Vote | Events kept by a majority of distinct calls, at the earliest date; flags by majority | `combine._majority_events`, `_majority_flags` | `score_3m`, condition flags | uncovered | covered: `test_vote::test_an_event_is_kept_by_a_majority…`, `…half_the_calls_is_dropped`, `…flag_is_raised_only_by_a_majority` |
| Data half | Every `risk_scale` is linear between its ends and clamped | `data_score.scale_value` | ledger data mean | uncovered | covered: `test_data_half::test_every_risk_scale_is_linear_…` (all 13 scored series) |
| Data half | Inflation scored as \|x − 2\| on 1 → 25 | `data_score._TRANSFORMS` | friction | uncovered | covered: `test_data_half::test_inflation_is_scored_by_its_distance_from_two_percent` |
| Data half | Missing values left out, never filled | `payload._resolve_one`, `ledger_data_scores` | ledger mean, census | covered (payload side) | covered: `test_data_half::test_a_missing_value_is_named_and_dropped_never_filled`, `…mean_of_what_resolved…` |
| Data half | The 5-year age limit (per series; only `GC.XPN.INTP.RV.ZS` has one) | `payload._resolve_one` | ledger mean | uncovered | covered: `test_data_half::test_a_series_with_an_age_limit_is_dropped_…` |
| Data half | `scored: false` never scores | `data_score.score_indicator` | ledger mean | uncovered | covered: `test_data_half::test_a_series_marked_unscored_never_moves_a_score`, `…even_with_a_scale` |
| as_of | min(period end + cited lag, first seen) | `vintage.as_of_for` | payload, census, fingerprint | covered (lag); uncovered (first-seen cap) | covered: `test_data_half::test_as_of_is_the_earlier_of_…` |
| as_of | Never after the run date | `payload._resolve_one` | payload | **not enforced** for a source-stated date | covered, defect fixed: `test_data_half::test_as_of_is_never_after_the_run_date`, `…published_after_the_run_date…` |
| Gate | Label = relevant only if the exclusion is `none` and a test passed | `relevance.label_of` | `select` | uncovered | covered: `test_gate::test_an_article_is_relevant_only_when_…`, `test_gate_labels_reproduce_eli_agreement` (51/60, 38/46) |
| Gate | Cache key: content hash, country, prompt version, model, input mode | `relevance.relevance_key`, `cache_version` | `classify` | covered (key); uncovered (version) | covered: `test_caches::test_a_gate_verdict_is_…` (2), `test_every_artifact_version_changes_with_the_model` |
| Gate | `body` reads the first 1,500 characters; no body or `not_article` falls back to `snippet` | `relevance.effective_input_mode`, `article_input_text` | `classify` | uncovered | covered: `test_gate::test_the_gate_reads_the_body_…`, `…first_1500_characters…` |
| Story check | Every id answered exactly once, or a title-Jaccard fallback that says so | `relevance.story_clusters`, `_clusters_from_links` | selection; method stamped in the census | uncovered | covered: `test_selection::test_every_id_must_be_answered_exactly_once_…` |
| Story check | Keep rule: full body, then newest, then an unused outlet | `relevance._keep_order`, `_same_story_from_groups` | selection | uncovered | covered: `test_selection::test_the_story_kept_is_…` |
| Story check | Post-selection rounds: 3 at most, stop when clean | `pipeline.settle_selection` | the scorer's set | uncovered | covered: `test_selection::test_the_story_check_runs_at_most_three_times…`, `…clean_story_check_ends_the_rounds` |
| Selection | High-impact first, round-robin over ledgers, newest first, unused outlet | `relevance.select` | the scorer's set | covered | covered: existing `TestSelectionOrder`, `test_selection::test_within_a_ledger_the_newest_comes_first…` |
| Selection | T5 last within its ledger, at most 2; a high-impact T5 keeps its place and counts | `relevance.select`, `_fill` | the scorer's set | uncovered | covered: `test_selection::test_a_spillover_article_…`, `…high_impact_spillover…` |
| Selection | Title-only refill, under the same caps | `relevance.refill`, `pipeline._is_title_only` | the scorer's set | uncovered | covered: `test_selection::test_a_slot_freed_after_selection_…`, `…settled_selection_holds_no_headline…` |
| Selection | Under 500 characters is a headline | `digest_engine.is_wall` | `settle_selection` | covered (indirect) | covered: `test_selection::test_a_body_under_500_characters_is_read_as_a_headline` |
| Selection | Thin pool: under 15 selected fetches results 11–20 and gates only the new | `pipeline.assemble_country`, `thin_pool_extra`, `core.fetch_candidates(skip=)` | the scorer's set | uncovered | covered: `test_selection::test_a_country_with_fewer_than_15_…`, `…second_page_skips_the_first_ten…`, `…google_news_paging…` |
| Selection | Shortfall recorded; nothing tops up from ineligible articles | `pipeline.settle_selection` | census | uncovered | covered: `test_selection::test_the_settled_selection_holds_no_headline_and_records_the_shortfall` |
| Selection | More eligible articles never yield fewer selected | `relevance.select` | — | covered | covered (existing) |
| Masking | The gazetteer finds every roster country's names, demonyms, capital, cities, currency, symbols and the other countries | `gazetteer.terms_for`, `scan` | `assert_clean`, redaction | uncovered | covered: `test_masking::test_the_gazetteer_finds_every_term_…` (48 countries) |
| Masking | Symbols flush against digits (`€5`, `R$10`, `KD3`); a money letter needs a number | `gazetteer._pattern`, `_NEEDS_DIGIT` | the same | uncovered | covered: `test_masking::test_a_currency_symbol_flush_…`, `…without_a_number_is_not_a_leak` |
| Masking | The dollar phrases are exempt, except for the US | `gazetteer.EXEMPT_PHRASES` | the same | uncovered | covered: `test_masking::test_the_dollar_phrases_…` |
| Masking | `assert_clean` raises; the scorer sends nothing that leaks | `gazetteer.assert_clean`, `score_country(masked=True)` | the scorer | uncovered | covered: `test_masking::test_a_payload_about_to_be_sent_…`, `…scorer_refuses_to_send…` |
| Masking | Regenerate once naming the terms, then replace by code | `mask_engine.masked_digest_articles` | the scorer's digests | uncovered | covered: `test_masking::test_a_leaking_digest_is_regenerated_once_then_redacted_by_code` |
| Masking | No publisher and no country field or term in the masked scorer and outlook payloads | `payload.build_scoring_payload`, `outlook.assemble_outlook_payload` | the scorer, the outlook model | uncovered | covered: `test_masking::test_the_masked_scorer_payload_…`, `…outlook_payload_…` |
| Masking | A published watch title carries no `[` | `watch.published_title` | `/api/outlook` | uncovered; **leaked** | covered, defect fixed: `test_watch::test_a_published_watch_title_carries_no_placeholder` |
| Caches | Every `llm_artifact` version includes the model | `relevance/digest_engine/mask_engine.*cache_version` | every cached read | producer-only (DDL grep) | covered: `test_caches::test_every_artifact_version_changes_with_the_model` |
| Caches | A run on one model is never served another model's artifact | the same, through `store.read_artifacts` | `classify`, `digest_articles` | uncovered | covered: `test_caches::test_a_gate_verdict_is_served_to_the_same_model_…`, `…digest_is_served…` |
| Caches | Masked and named never cross | `store.read_artifacts` (`mode`) | the same | producer-only (SQL params) | covered: `test_caches::test_a_gate_verdict_is_not_served_across_mode_input_or_country` |
| Stamps | A stamp refuses a different value | `store._check_stamps_on` | provenance of every row | producer-only (source grep) | covered: `test_safety::test_a_stamp_once_written_refuses_…`, `…outlook_stamp…` |
| Stamps | A stamp left empty on a re-write is not erased | `store.upsert_snapshot`, `write_outlook` | the same | **erased** | covered, defect fixed: `test_safety::test_a_later_write_that_leaves_a_stamp_empty_…` (2) |
| Safety | Schema drift refuses `bootstrap` | `schema.drift`, `bootstrap` | `ensure_schema`, `main.py bootstrap` | uncovered | covered: `test_safety::test_bootstrap_refuses_a_table_in_the_wrong_shape` |
| Safety | `RISK_DB_TARGET=prod` with no `PROD_DATABASE_URL` fails loudly; no fallback | `db.resolve`, `url_for`, `connect` | every connection | uncovered (grep only) | covered: `test_safety::test_an_unnamed_or_empty_database_target_…`, `…prod_never_falls_back…` |
| Safety | The same-day guard skips a country before anything is paid for (fails open on a read error) | `pipeline.run_etl` | the run | uncovered | covered: `test_safety::test_a_country_already_scored_today_…`, `…not_yet_scored_…` |
| Safety | Measurement code refuses to write production tables | `db.measurement`, `refuse_in_measurement`, `measurement_entry` | every production writer | **not implemented** (docstring only) | covered, implemented: `test_safety::test_measurement_code_refuses_…`, `…entry_point_runs_as_a_measurement` (11 modules) |
| Safety | The weekly run stops at its spend cap | `pipeline.run_etl`, `WEEKLY_CAP_USD` | the bill | **not implemented** (`Meter.check` never called) | covered, implemented: `test_safety::test_a_run_over_its_weekly_cap_…` |
| Replay | A stored week rebuilds byte for byte from its manifest's parts | `reconstruct.rebuild_payload` | `replay`, `reconstruct` | uncovered | covered: `test_replay::test_a_stored_week_rebuilds_byte_for_byte_from_its_manifest` (6 countries), `…differs…not_reported_as_verified`, `…stored_scorer_input_is_served_as_sent` |
| Forecast | Graded at +28/+84 days: on time ≤7 days late, `-late` ≤45, else not graded | `forecast_eval.matured` | memo, export, record | uncovered | covered: `test_forecast::test_a_horizon_is_graded_on_time_late_or_not_at_all`, `…twelve_week…` |
| Forecast | A scorer switch grades as `-instrument` | `forecast_eval._evaluate_rows` | the same | uncovered | covered: `test_forecast::test_a_forecast_across_a_scorer_switch_…` |
| Forecast | Noise floor = measured spread, at least 1 point; within it is flat | `forecast_eval.noise_floor`, `evaluate_one` | grading | uncovered | covered: `test_forecast::test_the_noise_floor_…`, `…change_within_the_floor_is_flat` |
| Forecast | Only on-time, same-instrument grades reach the memo and the export | `write_lessons`, `export`, `PRODUCTION_VARIANTS` | the outlook's memo, training | uncovered | covered: `test_forecast::test_only_on_time_…_memo`, `…_export` |
| Forecast | The track record shows production rows only | `frontend/app/lib/risk-server.ts` (`variant IN ('4w','12w')`) | the dashboard | uncovered | **uncovered**: frontend code; no TS tests exist yet |
| Watch list | Stable id across weeks and tellings | `watch.item_id`, `anchor_week` | upsert, resolve | uncovered | covered: `test_watch::test_an_item_keeps_its_id_…` |
| Watch list | Ingest (calendar High/Medium only), resolve, supersede, expire, in that order; a calendar row waits for the feed | `watch.ingest`, `resolve`, `_supersessions`, `window_end` | `/api/outlook`, the outlook | uncovered | covered: `test_watch::test_an_item_is_resolved_then_superseded_then_expired…`, `…calendar_rows_reach…`, `…window_is_…` |
| Watch list | A closed item is never reopened or re-resolved | `store.upsert_watch_items`, `resolve_watch_item` | history | uncovered | covered: `test_watch::test_a_closed_item_is_never_reopened_or_re_resolved` |
| Watch list | Importance 0.4/0.3/0.2/0.1; calendar ×1/0.6/0.3; no code caps at 0.5 unless High; the calendar question map | `watch.importance`, `constants.calendar_question` | top five | uncovered | covered: `test_watch::test_importance_…`, `…uncapped_medium…`, `…takes_its_question_code…` |
| run_ledger | A retry keeps every attempt; closing an attempt updates its own row | `store.write_ledger` | audit, cost | producer-only (source grep) | covered: `test_ledger::test_a_retry_keeps_every_attempt`, `…closing_an_attempt…` |
| run_ledger | Every reader takes the latest `started_at` | `store.read_ledger`, `read_latest_ledger`, `db_audit.check_stamps`, `step6_week._cost` | audit, cost | uncovered | covered: `test_ledger::test_every_reader_takes_the_latest_attempt` (the step 7a retry rows) |
| run_ledger | Every row says which machine and which database | `store.write_ledger` | audit | producer-only (grep) | covered: `test_ledger::test_every_ledger_row_says_which_machine_and_which_database` |
| Fetchers | WB (WDI, SPI): a year-by-year series with gaps kept; 404 is empty; 400 retried 5× then empty | `fetch_metrics.wb_series` | panels | uncovered | covered: `test_fetchers::test_a_world_bank_…` (3) |
| Fetchers | IMF CPI: the latest month at month end; a failure is no refresh | `imf_macro_fetch.fetch_recent_indicators` | `indicator_series` | uncovered | covered: `test_fetchers::test_the_imf_series_…`, `…imf_failure…` |
| Fetchers | RSF: the year assessed, spot-checked; PISA: Table I.1, validated | `curated_build.fetch_rsf`, `fetch_pisa` | `data/curated.csv` | producer-only (constants pinned) | covered: `test_fetchers::test_rsf_…` (2), `test_pisa_…` (2) |
| Fetchers | FMP calendar: allowlist, UTC times, impact codes; no key is no fetch | `fmp_calendar_fetch.fetch_economic_calendar` | the calendar, the watch list | uncovered | covered: `test_fetchers::test_the_calendar_keeps_…`, `…no_calendar_key…` |
| Fetchers | Google News: title, source, date, publisher link; undated dropped under an age limit; paging | `fetch_links.gnews_rss` | `core.fetch_candidates` | uncovered (page date only) | covered: `test_fetchers::test_google_news_…` (3) |
| Meter | Reasoning tokens billed as output; cached input at its own rate | `usage.cost_usd`, `Meter.add_response` | every cap and cost line | uncovered | covered: `test_ledger::test_reasoning_tokens_…`, `…cached_input_…` |
| Pipeline wiring | The run writes a census; the census is inside the snapshot; the gate decides what is scored; the quality report reads history | `pipeline.run_etl`, `quality_report` | the run | producer-only (source greps) | producer-only, kept on purpose: no test runs the whole pipeline, and these greps are the only thing that notices a removed call |

**Counts over the 75 rows:**

| | Covered | Producer-only | Uncovered | Not implemented |
|---|---|---|---|---|
| Before | 12 | 7 | 54 | 2 |
| After | 73 | 1 | 1 | 0 |

How the before column was counted:
- A row that was part covered and part not is counted once, under the weaker verdict. There are two: `as_of` (the lag was covered, the first-seen cap was not) and the gate cache key (the key was covered, the version was not).
- The rows where a test exposed a defect in code that already existed are counted as uncovered. There are four: `as_of` after the run date, the erased stamp, the watch-title bracket and the ISO week date.

## Part 2: tests written, deleted and flipped

**Totals.** 238 test functions before (254 collected cases); 333 after (623 cases). Of the 333, 131 are new, in fourteen new files:

| File | New tests |
|---|---|
| `test_scoring.py` | 7 |
| `test_vote.py` | 9 |
| `test_validator.py` | 14 |
| `test_data_half.py` | 9 |
| `test_gate.py` | 4 |
| `test_caches.py` | 5 |
| `test_selection.py` | 13 |
| `test_masking.py` | 10 |
| `test_replay.py` | 3 |
| `test_forecast.py` | 9 |
| `test_watch.py` | 9 |
| `test_safety.py` | 19 |
| `test_ledger.py` | 6 |
| `test_fetchers.py` | 14 |

36 tests were deleted, and 202 of the original 238 remain.

**The worked example.** `test_scoring::test_kuwait_worked_example_scores_38` reads the six step 5d calls that scored 38 (`step5d/calls/full_KW.jsonl`, calls 0, 1, 3, 7, 13 and 14). It recomputes every number from `step5d/data_table.json` with today's code and pins each step:
- **Indicators to the data half:** eleven scored values, three shape-of-economy series left out, then the means 27.99 / 39.33 / 65.55.
- **Levels to the news half:** each item at 25 × level, with a null at its ledger's data score, giving 21.33 / 36.33 / 65.55.
- **The ledgers:** 24.66 / 37.83 / 65.55, with edge at 36.19.
- **The composite:** 0.4 · 24.66 + 0.4 · 37.83 + 0.2 · 65.55 = 38.106, which rounds to 38.

The brief's 28.0 / 39.3 / 65.6 and 21.3 / 36.3 / 65.6 are these values rounded. The week-1 manifest (`week1_manifest_KW.json`) says 40, not 38: that was a different call. These calls predate the quote check, so the test pins the arithmetic on the stored answers and does not re-validate them.

**The gate.** `test_gate::test_gate_labels_reproduce_eli_agreement` works on `measurements/step6/gate.json` (cell `gpt-6-luna@none:body`, 2026-11-28, the latest Luna gate run). It checks:
- the run's 60 truths are Eli's labels in `docs/blind-labels.csv` and `blind-labels-v3.csv`;
- `label_of`, applied to each stored verdict's codes, gives the stored label;
- `gate_eval.score` over the recomputed labels gives 51 of 60 (tp 38, fp 6, fn 3), and 38 of 46 outside the prompt's examples.

**Deleted (36), with why:**

*Duplicates:*

| Test | Why |
|---|---|
| `test_data_fetching::test_a_restart_does_not_repeat_the_days_reference_work` | The same stub and assert as `test_references_skip_when_the_database_says_today`. |
| `test_data_fetching::test_a_restart_no_longer_refetches_yields` | The same as `test_yields_skip_when_the_stored_row_is_from_today`. |
| `test_data_upsert::test_create_all_provisions_every_table` | A DDL-string count. `test_provisioning_that_worked_reports_every_table` asserts all 12 tables. |
| `test_invariants::test_utils_directory_is_gone` | `test_every_module_lives_in_a_known_folder` already refuses the folder. |
| `test_invariants::test_the_prompt_version_is_derived_from_the_prompt` | A source grep. The prompt versions are now checked as computed values (`TestPromptVersion`, `TestDigestPrompt`, and the flipped arithmetic test). |
| `test_llm::test_an_edited_prompt_produces_a_different_version` | It tests `content_hash`, which `TestContentHash` covers. |
| `test_llm::test_the_census_can_tell_measured_dates_from_derived_ones` | Covered by `test_curated_values_reach_the_payload` and `TestAsOf::test_the_scheme_travels_with_the_date`. |
| `test_news_fetching::test_an_override_is_used_when_one_was_measured` | Covered by `test_overrides_reach_the_query_text`. |
| `test_news_fetching::test_the_outlet_suffix_google_appends_is_stripped` | Covered through dedupe by `test_wire_copy_under_two_wrappers_is_one_article`. |
| `test_util::test_a_restart_changes_nothing` | The stub makes it trivially equal; the due-check table covers the decision. |
| `test_util::test_the_same_text_hashes_the_same_way_twice` | Implied by every equality assert in `TestContentHash`. |
| `test_util::test_every_registry_source_can_be_dated` | The same loop as `test_every_registry_source_produces_a_plausible_date`. |
| `test_util::test_a_real_publication_date_passes` | One case of the same loop. |
| `test_util::test_a_clear_rise_is_rising` | The same series reaches "rising" in `test_the_direction_reaches_the_payload_in_words`. |

*Constant, prompt-text and log snapshots:*

| Test | Why |
|---|---|
| `test_data_fetching::test_the_oecd_averages_are_pinned_to_the_published_figures` | `test_fetchers::test_pisa_is_read_from_table_i1_and_validated` now runs `fetch_pisa`'s own check of these constants against the real table. |
| `test_data_fetching::test_china_is_excluded_explicitly_not_just_by_absence` | A constant. CN's absence is asserted on the committed file and on the parsed table. |
| `test_data_fetching::test_the_rsf_period_is_the_year_assessed_not_the_index_year` | A constant. `test_fetchers::test_rsf_is_read_for_the_year_assessed_…` asserts it on parsed data. |
| `test_data_upsert::test_the_artifact_key_carries_version_and_mode` | A DDL grep. `test_caches::test_the_table_key_is_…` and the cross-model and cross-mode tests replace it. |
| `test_llm::test_the_prompt_carries_the_cases_that_draw_the_line` | A prompt-text snapshot. The prompt hash already moves every cache when the prompt changes. |
| `test_llm::test_the_prompt_forbids_filling_gaps_from_outside_knowledge` | A prompt-text snapshot, as above. |
| `test_llm::test_each_ledger_carries_the_question_it_is_asking` | A prompt-text snapshot. |
| `test_llm::test_the_output_ceiling_is_a_few_times_the_schema_not_the_default` | A constant bound. The truncated-retry tests cover what the ceiling does. |
| `test_llm::test_the_retry_reads_the_first_six_thousand_characters` | An implementation detail. `test_hitting_the_ceiling_retries_once_on_a_shorter_slice` covers the outcome. |
| `test_llm::test_the_full_text_slots_are_the_first_three_in_that_order` | A tautology (`selected[:K] == selected[:3]`). |
| `test_llm::test_nothing_to_classify_asks_nothing` | A call-avoidance check. `TestArtifactCache::test_nothing_to_look_up_asks_the_database_nothing` covers the result. |
| `test_news_fetching::test_security_is_asked_for_separately` | A query-text snapshot. |
| `test_util::test_the_decision_is_logged_either_way` | A log line nothing reads. The decision itself is covered by `test_etl_due_follows_the_age_of_the_stored_ratings`. |
| `test_util::test_the_digest_is_a_sha256_hex_string` | Every consumer uses the hash as an opaque key. |

*Source greps now replaced by behaviour:*

| Test | Why |
|---|---|
| `test_invariants::test_a_snapshot_without_a_manifest_is_refused` | Replaced by `test_safety::test_a_snapshot_with_no_manifest_is_refused`. |
| `test_invariants::test_stamps_cannot_be_rewritten` | Replaced by the stamp tests in `test_safety`, which run the real SQL. |
| `test_invariants::test_every_ledger_row_says_where_it_ran` | Replaced by `test_ledger::test_every_ledger_row_says_which_machine_and_which_database`. |

*Removed-code guards, heuristics and the characterization tests:*

| Test | Why |
|---|---|
| `test_invariants::test_no_module_imports_backend_utils` | v2.0 migration scaffolding. The folder is gone, so such an import fails the first time it runs. |
| `test_invariants::test_the_keyword_relevance_heuristic_is_gone` | A guard against removed code; nothing reads it. |
| `test_invariants::test_main_holds_no_business_logic` | A line-count heuristic; nothing reads it. |
| `test_util::test_to_utc_iso` (4 cases) | Characterization of a helper whose only callers are the run's start and finish print banners. |
| `test_util::test_parse_date_for_sort` (10 cases) | The one pinned-bug test. It pinned the mixed-timezone split that crashed `_rank_ids_by`. That caller was deleted, not fixed, so the function has no production caller and the behaviour is unreachable. Deleted rather than flipped. The dead `pipeline._parse_date_for_sort` is left in place, since removing it is a product change. |

`characterization.json` went with the last two tests: nothing else read it.

**Flipped from asserting text to asserting behaviour (4):**

| Test | Now |
|---|---|
| `test_data_fetching::test_a_partially_written_reference_table_does_not_hide_the_day` | Runs `read_reference_refreshed_on`'s own `MAX()` SQL on DuckDB with a mixed table. It used a stub identical to another test's, so the SQL it is named for never ran. |
| `test_data_fetching::test_rsf_years_start_at_the_methodology_change` | Renamed `test_the_committed_press_freedom_series_starts_at_the_methodology_change`. It reads the committed `curated.csv` (floor 2021) instead of pinning the build constant. |
| `test_llm::test_the_arithmetic_is_in_the_version_…` | Its source grep is now the computed formula: `PROMPT_VERSION == content_hash(prompt, schema version, SCORING)`. |
| The ledger host stamp | The grep was replaced by a behavioural test (listed above). |

## Part 3: every guard can fail

`python backend/testing/mutate.py` works like this:
- It copies the git-tracked tree (`backend/`, `docs/`, `pytest.ini`) once into a temporary directory, so `.env` never comes along.
- It applies each mutation in turn: a deleted check, an inverted comparison or a dropped key component.
- It runs the suite with `-x` and records the first failing test.
- It restores the file before the next mutation.

It never writes the working tree and never commits. A snippet that does not occur exactly once stops the run, so a mutation that silently stopped applying can never be reported as caught.

**The first run caught 62 of 68.** Each of the six misses was closed, then the run was repeated:

| Miss | What was wrong | Fix |
|---|---|---|
| quote: at least 4 words | The 3-word test quote wasn't in the article, so it failed for that reason instead. | Added a 3-word quote that is in the article. |
| An event needs a majority of calls | The test had 2 of 6 calls, not exactly half. | Now 3 of 6. |
| A flag needs a majority | There was no exact tie. | Added a tie at 6 calls. |
| `scored: false` never scores | The mutation was equivalent: unscored series carry no scale. | New test: an unscored series given a scale still doesn't score. |
| run_ledger: every attempt is kept | The mutation was equivalent. | Replaced by one that writes every attempt with one start time. |
| Strict ISO dates | Exposed a defect: ISO week dates were accepted (defect 6 below). | Fixed; the mutation now removes the pattern check. |

The ten-character check beside the date pattern is implied by the pattern itself. Removing it alone is an equivalent mutant, so it is not listed.

**Final run: 68 of 68 caught.**

| Guard | File | First failing test |
|---|---|---|
| quote: at least 4 words | `llm/validate.py` | `test_validator::test_a_quote_must_be_four_words_copied_from_a_cited_article` |
| quote: a substring of a cited article | `llm/validate.py` | `test_validator::test_a_quote_must_be_four_words_copied_from_a_cited_article` |
| quote: normalisation straightens quotes and dashes | `llm/validate.py` | `test_validator::test_a_quote_must_be_four_words_copied_from_a_cited_article` |
| quote: the check runs on every level | `llm/validate.py` | `test_validator::test_a_quote_must_be_four_words_copied_from_a_cited_article` |
| title-only evidence nulls the level | `llm/validate.py` | `test_validator::test_a_level_resting_only_on_headlines_is_null` |
| evidence must be ids that were sent | `llm/validate.py` | `test_llm::TestValidator::test_evidence_about_an_article_that_was_never_sent_is_dropped` |
| a level with no evidence is null | `llm/validate.py` | `test_llm::TestValidator::test_a_level_with_no_evidence_becomes_null_and_is_counted` |
| event date: strict ISO, the schema's pattern | `llm/validate.py` | `test_validator::test_an_event_date_is_strict_iso_and_inside_90_days` |
| event date: written in its article | `llm/validate.py` | `test_llm::TestValidator::test_an_event_outside_the_horizon_or_about_an_unsent_article_is_dropped` |
| event date: within the 90-day horizon | `llm/validate.py` | `test_llm::TestValidator::test_an_event_outside_the_horizon_or_about_an_unsent_article_is_dropped` |
| event date: after the run date | `llm/validate.py` | `test_validator::test_an_event_date_is_strict_iso_and_inside_90_days` |
| event: not a routine deadline | `llm/validate.py` | `test_validator::test_a_routine_deadline_is_not_a_scheduled_event` |
| outlook: due date inside the horizon | `llm/outlook_validate.py` | `test_validator::test_an_outlook_watch_item_has_an_iso_due_date_inside_90_days_or_none` |
| Rule A: a null takes the ledger's data score | `llm/combine.py` | `test_llm::TestScoringContract::test_the_arithmetic_is_in_the_version_and_the_composite_ignores_edge` |
| edge never enters the composite | `llm/combine.py` | `test_llm::TestScoringContract::test_the_arithmetic_is_in_the_version_and_the_composite_ignores_edge` |
| score_3m: events capped at ±9 | `llm/combine.py` | `test_scoring::test_scheduled_events_move_score_3m_by_3_each_capped_at_9` |
| vote: a final tie takes the upper middle | `llm/combine.py` | `test_vote::test_a_split_vote_extends_to_five_then_seven_and_takes_the_plurality` |
| vote: a tie extends the vote | `llm/combine.py` | `test_vote::test_a_split_vote_extends_to_five_then_seven_and_takes_the_plurality` |
| vote: three answers are needed | `llm/combine.py` | `test_vote::test_fewer_than_three_answers_is_a_null_whatever_the_majority` |
| vote: an event needs a majority of calls | `llm/combine.py` | `test_vote::test_an_event_listed_by_half_the_calls_is_dropped` |
| vote: a flag needs a majority | `llm/combine.py` | `test_vote::test_a_condition_flag_is_raised_only_by_a_majority` |
| risk_scale: clamped at both ends | `llm/data_score.py` | `test_data_half::test_every_risk_scale_is_linear_between_its_ends_and_clamped_beyond` |
| unscored series never score | `llm/data_score.py` | `test_data_half::test_a_series_marked_unscored_stays_unscored_even_with_a_scale` |
| the 5-year age limit | `llm/payload.py` | `test_data_half::test_a_series_with_an_age_limit_is_dropped_once_its_latest_period_is_too_old` |
| as_of: never after the run date | `llm/payload.py` | `test_data_half::test_as_of_is_never_after_the_run_date` |
| as_of: capped at first seen | `util/vintage.py` | `test_data_half::test_as_of_is_the_earlier_of_period_end_plus_lag_and_first_seen` |
| gate label: an exclusion beats any test | `llm/relevance.py` | `test_gate::test_an_article_is_relevant_only_when_nothing_excludes_it_and_a_test_passes` |
| T5: at most two selected | `llm/relevance.py` | `test_selection::test_a_spillover_article_comes_after_every_other_in_its_ledger_and_at_most_two_are_selected` |
| wall: under 500 characters is a headline | `llm/digest_engine.py` | `test_llm::TestBodyStatus::test_a_short_body_read_in_full_is_full` |
| thin pool: under 15 fetches page two | `util/pipeline.py` | `test_selection::test_a_country_with_fewer_than_15_selected_fetches_results_11_to_20` |
| story check: every id answered | `llm/relevance.py` | `test_selection::test_every_id_must_be_answered_exactly_once_or_titles_decide_and_say_so` |
| story check: three rounds at most | `util/pipeline.py` | `test_selection::test_the_story_check_runs_at_most_three_times_after_selection` |
| assert_clean raises on a leak | `util/gazetteer.py` | `test_masking::test_a_payload_about_to_be_sent_with_a_surviving_term_raises` |
| gazetteer: currency symbols | `util/gazetteer.py` | `test_masking::test_the_gazetteer_finds_every_term_that_names_the_country` |
| gazetteer: demonyms | `util/gazetteer.py` | `test_masking::test_the_gazetteer_finds_every_term_that_names_the_country` |
| gazetteer: cities | `util/gazetteer.py` | `test_masking::test_the_gazetteer_finds_every_term_that_names_the_country` |
| gazetteer: other countries' names | `util/gazetteer.py` | `test_masking::test_the_gazetteer_finds_every_term_that_names_the_country` |
| gazetteer: a money letter needs a digit | `util/gazetteer.py` | `test_masking::test_a_money_abbreviation_without_a_number_is_not_a_leak` |
| gazetteer: the dollar phrases are exempt | `util/gazetteer.py` | `test_replay::test_a_stored_week_rebuilds_byte_for_byte_from_its_manifest` |
| masking: a leak left after regeneration is redacted | `llm/mask_engine.py` | `test_masking::test_a_leaking_digest_is_regenerated_once_then_redacted_by_code` |
| masked payload: no publisher | `llm/payload.py` | `test_masking::test_the_masked_scorer_payload_has_no_publisher_and_no_country_field` |
| published watch title: no bracket | `llm/watch.py` | `test_watch::test_a_published_watch_title_carries_no_placeholder` |
| gate cache key: the model | `llm/relevance.py` | `test_caches::test_a_gate_verdict_is_served_to_the_same_model_and_never_to_another` |
| gate cache key: the input mode | `llm/relevance.py` | `test_caches::test_every_artifact_version_changes_with_the_model` |
| digest cache key: the model | `llm/digest_engine.py` | `test_caches::test_a_digest_is_served_to_the_same_model_and_mode_only` |
| masked digest cache key: the model | `llm/mask_engine.py` | `test_caches::test_every_artifact_version_changes_with_the_model` |
| rewrite cache key: the model | `llm/mask_engine.py` | `test_caches::test_every_artifact_version_changes_with_the_model` |
| artifact lookup: masked and named never cross | `data_upsert/store.py` | `test_caches::test_a_gate_verdict_is_not_served_across_mode_input_or_country` |
| a stamp refuses a different value | `data_upsert/store.py` | `test_safety::test_a_stamp_once_written_refuses_a_different_value` |
| an empty stamp does not erase a stored one | `data_upsert/store.py` | `test_safety::test_a_later_write_that_leaves_a_stamp_empty_does_not_erase_it` |
| schema drift refuses bootstrap | `data_upsert/schema.py` | `test_safety::test_bootstrap_refuses_a_table_in_the_wrong_shape` |
| prod with no PROD_DATABASE_URL fails | `util/db.py` | `test_safety::test_an_unnamed_or_empty_database_target_fails_before_connecting` |
| an unset target fails | `util/db.py` | `test_safety::test_an_unnamed_or_empty_database_target_fails_before_connecting` |
| the same-day guard | `util/pipeline.py` | `test_safety::test_a_country_already_scored_today_is_skipped_before_anything_is_paid_for` |
| measurement refuses production writes | `util/db.py` | `test_safety::test_measurement_code_refuses_to_write_production_tables` |
| measurement entry points run as measurements | `util/db.py` | `test_safety::test_every_measurement_entry_point_runs_as_a_measurement` |
| the weekly spend cap | `util/pipeline.py` | `test_safety::test_a_run_over_its_weekly_cap_scores_no_further_country` |
| noise floor: at least 1 point | `llm/forecast_eval.py` | `test_forecast::test_the_noise_floor_is_the_measured_spread_but_never_under_one_point` |
| -late: more than a week late is not on time | `llm/forecast_eval.py` | `test_forecast::test_a_horizon_is_graded_on_time_late_or_not_at_all` |
| -late: beyond 45 days is not graded | `llm/forecast_eval.py` | `test_forecast::test_a_horizon_is_graded_on_time_late_or_not_at_all` |
| -instrument: a scorer switch is marked | `llm/forecast_eval.py` | `test_forecast::test_a_forecast_across_a_scorer_switch_is_graded_as_instrument` |
| -late and -instrument are excluded downstream | `llm/forecast_eval.py` | `test_forecast::test_a_forecast_across_a_scorer_switch_is_graded_as_instrument` |
| the export takes production rows only | `llm/forecast_eval.py` | `test_forecast::test_only_on_time_same_instrument_grades_reach_the_export` |
| watch: High calendar rows are not capped | `llm/watch.py` | `test_watch::test_importance_is_nearness_question_persistence_and_clarity` |
| watch: a closed item is never re-resolved | `data_upsert/store.py` | `test_watch::test_a_closed_item_is_never_reopened_or_re_resolved` |
| run_ledger: readers take the latest attempt | `data_upsert/store.py` | `test_ledger::test_every_reader_takes_the_latest_attempt` |
| run_ledger: every attempt is kept | `data_upsert/store.py` | `test_ledger::test_a_retry_keeps_every_attempt` |
| meter: cached input at its own rate | `util/usage.py` | `test_ledger::test_cached_input_is_billed_at_the_cached_rate` |

A full run takes about five minutes (68 suites at 3–7 s each).

## Defects found

Each defect got a failing test committed first, then the fix in its own commit. Each fix was dry-run first over the dev database's stored rows (`RISK_DB_TARGET=dev`, `ep-round-brook… / neondb`). The dry runs used a read-only session and were rolled back; their output is not committed.

| # | Defect | Failing test | Fix | Stored rows the fix changes |
|---|---|---|---|---|
| 1 | A curated value whose source dates it after the run date reached the payload with an `as_of` later than the run, which `vintage.py` says cannot happen. It is only reachable when a week is rebuilt before the source published. | `9a60f82` | `47a50e4`: dropped as "not yet published" | none (25 snapshots, 335 indicators) |
| 2 | Re-writing a snapshot or an outlook with a stamp left empty erased the stored stamp. The stamp check lets a `None` through, and the upsert then set every column from `EXCLUDED`. | `2f06f21` | `c11a8dd`: `COALESCE` on the stamped columns | none; only future writes change |
| 3 | A watch title made only of placeholders (`[a city]`), or with an unclosed bracket, was published with its placeholder still in it. | `7dd97e3` | `dd221e7` | none (183 watch items) |
| 4 | Measurement code could write production tables; the rule was a docstring. No current measurement does. | `6f7df9e` | `e0468d7`: `db.measurement` / `measurement_entry` on 11 measurement mains, and a refusal in 11 production writers | none |
| 5 | The weekly run never checked its meter, so it had no spend cap. | `1c64dc9` | `9c4e214`: `WEEKLY_CAP_USD = 10.0` (about five weeks of Luna spend), checked before each country and before the canary and the alerts; the run closes as `budget_exhausted`. Prompt versions are unchanged. | none |
| 6 | The validator accepted ISO week dates (`2026-W51-2`), which `date.fromisoformat` reads and the schema pattern forbids. Found by the mutation run. | `0c93412` | `a73b0e7`: the date must match `EVENT_DATE_CONSTRAINT` | none (6 stored events, 1,355 recorded calls) |

**Defects 4 and 5 were Eli's calls.** Defect 4 refuses these tables: `risk_snapshot`, `country_outlook`, `watch_item`, `run_ledger`, `economic_calendar_event`, `market_price` and `news_alert`. Measurements may still write articles, `indicator_series`, `llm_artifact` and `snapshot_diagnostic`.

**What the dry runs showed besides "none":**
- **Watch titles.** Three closed watch items on dev were written before step 7a's published-title rule, and the store never re-titles a closed item:
  - TW `9076ad78…` "[a city] mayoral election"
  - TW `d33cf182…` "Nine-in-one elections"
  - PT `7cb684fd…` "University students will march…"

  Today's code, with or without fix 3, publishes them as "Mayoral election (2026-11-28)" and so on. Nothing was rewritten. Whether to re-title closed rows is Eli's call.
- **Null stamps.** 15 snapshots have no `scorer_input_sha256`, and all 25 outlooks have no `lessons_version`. These are legitimate nulls (older rows, and no memo yet); fix 2 only stops a later write from erasing a stamp that exists.

## Not done, and why

- **The replay sha check.** Eli chose to add it, but on reading the code it would change no verdict. A rebuild only runs when the stored scorer input is missing, and a row stamped with a `scorer_input_sha256` whose artifact is missing already fails the "scorer input stored byte for byte" check. So such a rebuild is never reported as verified. `test_replay` pins exactly that: six countries rebuild byte for byte, and are still not verified.

  Comparing the rebuilt bytes with the stamp would let a matching rebuild of a pruned artifact count as verified. That is a new capability, not a fix, so it is left for deferred.md.
- **The track record's frontend SQL** (`risk-server.ts`, `variant IN ('4w','12w')`) has no test. The frontend has no test runner yet; it goes with the frontend work.
- **Four pipeline-wiring greps stay producer-only.** They are in `test_invariants`: the census is written, it is in the snapshot, the gate decides what is scored, and the report reads history. No test runs the whole pipeline. These greps are the only thing that would notice a removed call, so they were kept and labelled.
- **`pipeline._parse_date_for_sort` is dead code.** Its test was deleted; removing the function is a product change.
- **The step 6 payload files are not today's bytes.** They predate sorted coverage blocks (285076f) and full-text titles from the masked digest. The replay test therefore uses them as data and rebuilds through today's run path; it does not compare against their stored hashes.

## Runtime and CI

The full suite runs 623 cases in about 6 s on Eli's machine (5.5–6.0 s in pytest, 7.3 s wall). The 90 s budget is not close.

CI is `.github/workflows/tests.yml`. It runs on `ubuntu-latest` with Python 3.12, installs `requirements.txt` and `requirements-dev.txt`, then runs `python backend/test.py -q`. It uses no secrets and sets no service variables.

The first run, on the push of `7f0fda2` ([run 46289463745](https://github.com/EliFebres/ai-country-risk/actions/runs/46289463745)), was green: 623 passed in 5.09 s, 48 s for the whole job. GitHub's one annotation says `actions/checkout@v4` and `actions/setup-python@v5` target the deprecated Node 20 runtime and were run on Node 24.

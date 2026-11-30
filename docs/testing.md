# Testing

[![tests](https://github.com/EliFebres/ai-country-risk/actions/workflows/tests.yml/badge.svg?branch=backend-update)](https://github.com/EliFebres/ai-country-risk/actions/workflows/tests.yml)

## Running the suite

    pip install -r backend/requirements.txt -c backend/constraints.txt
    python backend/test.py            # everything
    python backend/test.py -k vote    # pytest arguments pass straight through

There are about 1,330 tests. They run in about 20 seconds and spend nothing. GitHub Actions runs them on every push and pull request to `backend-update` and `main` (`.github/workflows/tests.yml`), with no secrets and no service variables.

## Ground rules

- **No network, database or model.** `backend/testing/conftest.py` enforces this for every test. `backend/.env` is never loaded, every variable that names a service is removed, and opening a socket, resolving a host, connecting to Postgres or constructing a model client raises. A test that needs one of these boundaries fakes it itself.
- **The store's SQL runs for real, in process.** The tables are created from the schema in an in-memory DuckDB, and the store's own SQL (`ON CONFLICT`, `DISTINCT ON`, the CHECK constraints) runs against it unchanged.
- **Models are faked at the client boundary.** A fake structured client stands in wherever a model client is built, and the vote is driven through the scorer's call function, so everything after the call is the real code.
- **Fixtures come from stored data.** Stored scorer calls, frozen payloads, the owner's label sheets, and fetcher samples recorded once by hand. Nothing a stored fixture covers is invented.
- **Tests are written from the consumer's side.** Each test asserts what the reader of a value needs, not what its producer happens to do, and is named after the contract it guards.

**Fetcher samples.** `backend/testing/record_fixtures.py` runs by hand only, and is the one script here that uses the network. It makes one request per source (World Bank WDI and SPI, IMF, RSF, PISA, the FMP calendar, Google News), trims each answer to what the parser needs, and writes it to `backend/testing/fixtures/` with a sidecar giving the source URL, the date and what was cut. The FMP key is stripped, and the script refuses to finish if the key appears anywhere in the folder. When a source changes format, rerun it and fix whichever test fails.

## The behaviour freeze

`backend/testing/test_behaviour_freeze.py` pins what the backend computes, stores and sends, so a change meant to alter nothing (a rename, a split, a comment pass) can prove it altered nothing. It records about 480 values in `backend/testing/fixtures/behaviour_freeze.json`, each under a stable key and each its own assertion:

| Prefix | What is pinned |
|---|---|
| `version.` | every version and stamp a row carries or a cache is keyed on, and the canary's references |
| `model.` | model ids, request parameters, client arguments, prices |
| `prompt.` | the exact bytes of every prompt template and filled prompt |
| `schema.` | every structured-output schema, in property order |
| `scoring.` | the scoring and outlook constants and the rule constants |
| `call.` | every model call through a fake client: messages sent, schema, cache keys read and written, what it returns |
| `hash.` | cache-key and fingerprint functions on fixed inputs |
| `arith.` | the arithmetic on stored scorer calls: the validator, the vote, carry-forward, the combine step, the canary |
| `payload.` | the serialized scorer payloads, the census, the outlook payload |
| `ddl.` | the DDL `bootstrap` runs, per table |
| `store.` | the SQL and parameters each writer sends |
| `cli.` | the commands and their arguments |
| `registry.` | roster, indicators, gazetteer, queries, data files |
| `mask.`, `watch.`, `forecast.` | the gazetteer on fixed text; watch ids, importance and titles; noise floor, grading and the memo |

Its stored inputs are copies under `backend/testing/fixtures/freeze/`, checked byte for byte; the inputs shared with the benchmark and the canary are read from `backend/benchmark/fixtures/`. Values that differ per machine or commit (git sha, library versions, hostnames, clocks) are left out.

**How a failure reads.** A moved value fails its own test with `<key> moved.` followed by the frozen and the produced value, so the failure names what changed. A key the code no longer produces, or a new one the fixture lacks, fails `test_the_freeze_covers_exactly_what_the_code_produces` with both lists.

**Re-recording.** Only when the change is meant to move that value: a new command, a deliberate change to the instrument, a new canary reference, stored data deliberately removed. Never to make a refactor pass.

    python backend/testing/test_behaviour_freeze.py --record <key prefix> --reason "<one line: why it moved>"

It re-records only the keys under that prefix (adding new ones, dropping ones the code no longer produces) and appends the date, the keys and the reason to the fixture's `updates` log. Both flags are required: there is no record-everything default and no update without a reason.

## The wiring test

The freeze pins the parts; `backend/testing/test_run_wiring.py` pins how the weekly run puts them together. It drives the real `pipeline.run_etl` three times against one in-process database:

1. A first run: PT takes the ordinary path, with a headline-only drop and refill and a post-selection story round; US fails during assembly on a database read; KW has a thin pool that fetches its second page, splits the vote, and its outlook raises.
2. The same run again on the same date: the same-day guard means nothing is fetched, paid for or written.
3. A run the next day whose first country spends past the weekly cap.

**What it records**, in order, against `backend/testing/fixtures/run_wiring.json`: every `store` and `feeds` write with its arguments and the SQL that reached the table, every model call (role, model, schema, a sha256 of the messages), every fetch, and every stdout line. Stderr is recorded too and must stay empty. A second pass sets every credential to a value of its own, has FMP and Crawlbase refuse the key with an error naming the URL, and asserts no value reaches stdout, stderr or a write.

**What it fakes**, at the boundaries only: the clock (frozen), the git sha, library versions, the hostname, the token counter, HTTP (World Bank, IMF, OWID, FMP, Crawlbase and article pages, answered from the stored fetcher samples), Google News (`fetch_links.gnews_rss`: the stored feed sample plus fixed articles), the model client (`client.make_client`: a fixed answer per role, chosen from what was sent) and the database (the store's own SQL in DuckDB). Each fake replaces every module-level binding of the real function, so it holds wherever the caller looks the name up. Logging is set up as `main.py` sets it up (`log.configure()`), so stdout holds the logger lines among the prints, as an operator reads them. Only the frozen clock's timestamps, durations, the temporary panel directory and the path separator are normalised.

**What it cannot see:** the real model's answers, the real Postgres server (types, locks, permissions, the read-only role), real HTTP behaviour (timeouts, redirects, rate limits), the supervisor's scheduling and alerts (`run --once` is tested apart, in `test_util.py` and `test_log.py`), and the frontend.

A difference fails with the first differing record. Re-record only when the run's wiring is meant to move, with a reason that is appended to the fixture's `updates`:

    python backend/testing/test_run_wiring.py --record --reason "<one line: why it moved>"

## The shapes test

`backend/testing/test_shapes.py` holds every `TypedDict` in `backend/util/shapes.py` against what its builder really returns in the wiring run (the pool, stories, selection, economics, census, payloads, scorer calls, the vote, combine, the snapshot row and manifest, the outlook row, watch items) and against the stored payloads, calls and merges: required keys present, no undeclared key, values of the declared kind. A shape is a plain dict at runtime, so this test is what keeps a shape and its builder from drifting apart.

## Every guard can fail: `mutate.py`

A test that passes on broken code is worse than none. `backend/testing/mutate.py` proves each guard has a test that catches it:

    python backend/testing/mutate.py            # all 85 mutations; one suite run each, several minutes
    python backend/testing/mutate.py -k quote   # only the guards whose name contains "quote"

It copies the git-tracked tree once into a temporary directory (so `backend/.env` and untracked files never come along), then for each mutation deletes a check, inverts a comparison or drops a key component in one place, runs the suite with `-x`, records the first failing test, and restores the file. The working tree is never written. A mutation the suite survives is a missing test: add one and rerun. All 85 are caught.

Each mutation's `old` text must occur exactly once in its file, or the script stops, so a mutation that silently stopped applying is never reported as caught. Two consequences when editing code: a line holding one of those strings must not be reformatted without updating `mutate.py`, and a file rename updates its path in `mutate.py` in the same change.

## The logging tests

`backend/testing/test_log.py` holds the one logging setup to its contract: `main.py` configures logging once, before the command's handler, and importing any backend module in a clean interpreter configures nothing; logger lines are bare and land on stdout among the prints, flushed; every quieted library logger is silent at INFO, with httpx and the OpenAI client exercised for real through a mock transport; keys and URL passwords are blanked; the scheduled task sends both stdout and stderr to the log; and `run` stamps its start and end in UTC, even when it crashes. `test_run_wiring.py` adds that no key reaches a whole run's log, and the secret check an operator runs on a real log (`python -m backend.util.log <logfile>`) is tested to print counts, never a value.

## What is covered

| Area | Contracts pinned | Test file |
|---|---|---|
| Scoring | the Kuwait worked example item by item; Rule A; the half-and-half blend; the 40/40/20 composite with renormalisation and rounding half up; edge weighs nothing; `score_3m` ±3 per event, capped at ±9, within 0–100 | `test_scoring.py` |
| Validator | evidence is ids that were sent; no evidence is null; the quote rule; headline-only evidence is null; event dates strict, written in the article, inside 90 days, not routine deadlines; the outlook's own rules | `test_validator.py` |
| Vote | 3 → 5 → 7 calls, plurality, a tie extends, the final tie takes the upper middle; three answers needed; events and flags by majority | `test_vote.py` |
| Data half | every scale linear and clamped; inflation as distance from 2%; missing values dropped, never filled; the age limit; unscored series never score; as-of dates never after the run or first sighting | `test_data_half.py` |
| Gate | the label is computed from exclusion and test; the stored verdicts reproduce 51 of 60 and 38 of 46; body mode reads 1,500 characters and falls back to the headline | `test_gate.py` |
| Caches | every cache version carries the model; no verdict or digest crosses model, mode, input or country | `test_caches.py` |
| Story check and selection | every id answered once or titles decide; the keep rule; at most three rounds; high-impact first, round-robin, newest first; at most two spillover; headline-only refill; the 500-character floor; the thin-pool second page; the shortfall | `test_selection.py` |
| What the scorer reads | a rejected article never reaches the payload; selection, digests, the economics block and the census from the reader's side; every prompt file loads, is LF and UTF-8, and is pinned to LF in git | `test_llm.py` |
| Masking | the gazetteer finds every term for all 48 countries; symbols flush against digits; the dollar exemption; regenerate then redact; the tripwire; no publisher or country field in either masked payload | `test_masking.py` |
| Replay | a stored week rebuilds byte for byte from its manifest; a rebuild is never reported as verified | `test_replay.py` |
| Forecast ledger | on time, `-late` or not graded; `-instrument` across a scorer switch; the noise floor's 1-point minimum; only on-time, same-instrument grades reach the memo and the export | `test_forecast.py` |
| Watch list | stable ids; ingest, resolve, supersede, expire in order; closed items never reopen; importance and the calendar rules; no placeholder in a published title | `test_watch.py` |
| Benchmark | production's own answers replayed read as production; a changed answer shows as a disagreement; the cost cap and `--project-only` refuse before any call; a database attempt fails the run; every canary reference loads against its frozen payload | `test_benchmark.py` |
| Safety | stamps refuse a change and an empty write never erases one; `bootstrap` refuses a drifted table; the same-day guard skips before paying; the weekly spend cap; the audit reads every earlier code layout | `test_safety.py` |
| Run ledger and meter | every attempt kept; readers take the latest; every row names its machine and database; reasoning and cached tokens billed at their rates | `test_ledger.py` |
| Database helpers | the roster is read back after seeding; schema provisioning is safe to rerun; cache lookups keyed on kind, version and mode; a changed body is a new article row; `transaction()` and `connection()` commit, roll back and close correctly | `test_data_upsert.py` |
| Prices loop | whether the day's references and yields were refreshed is read from the database, not the process | `test_data_fetching.py` |
| Retrieval | every theme has a query quoting the country once; query-name overrides reach the query; deduplication keeps what the duplicates knew; a page's own date is acted on | `test_news_fetching.py` |
| Fetchers | World Bank, IMF, RSF, PISA, FMP calendar and Google News parsed from the recorded samples | `test_fetchers.py` |
| Utilities and the supervisor | the due-check and the stale-week alert; the content hash; period ends; as-of dates; direction words | `test_util.py` |
| Run wiring | the real `run_etl` over three runs, offline, every write, call, fetch and stdout line in order | `test_run_wiring.py` |
| Logging | see [The logging tests](#the-logging-tests) | `test_log.py` |
| Shapes | see [The shapes test](#the-shapes-test) | `test_shapes.py` |
| Package rules | every module parses; the import graph has no cycle; one project-root definition; the command table and `--help` agree; the census is written and travels in the snapshot; the gate decides what is scored; no file names a retired database variable; the scoring model named once | `test_invariants.py` |
| Behaviour freeze | about 480 values | `test_behaviour_freeze.py` |

Not covered: the frontend's SQL, including the track record's filter to production grades, because the frontend has no test runner yet.

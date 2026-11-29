# Testing

[![tests](https://github.com/EliFebres/ai-country-risk/actions/workflows/tests.yml/badge.svg?branch=backend-update)](https://github.com/EliFebres/ai-country-risk/actions/workflows/tests.yml)

## Running the suite

    pip install -r backend/requirements.txt -c backend/constraints.txt
    python backend/test.py            # everything
    python backend/test.py -k vote    # pytest arguments pass straight through

The suite runs in a few seconds and spends nothing. GitHub Actions runs it on every push and pull request to `backend-update` and `main` (`.github/workflows/tests.yml`), with no secrets and no service variables.

## Ground rules

- **No network, database or model.** `backend/testing/conftest.py` enforces this for every test. `backend/.env` is never loaded, every variable that names a service is removed, and opening a socket, resolving a host, connecting to Postgres or constructing a model client raises. A test that needs one of these boundaries fakes it itself.
- **The store's SQL runs for real, in process.** The tables are created from the schema in an in-memory DuckDB, and the store's own SQL (`ON CONFLICT`, `DISTINCT ON`, the CHECK constraints) runs against it unchanged.
- **Models are faked at the client boundary.** A fake structured client stands in wherever a model client is built, and the vote is driven through the scorer's call function, so everything after the call is the real code.
- **Fixtures come from stored data.** Stored scorer calls, frozen payloads, the owner's label sheets, and fetcher samples recorded once by hand. Nothing a stored fixture covers is invented.
- **Tests are written from the consumer's side.** Each test asserts what the reader of a value needs, not what its producer happens to do, and is named after the contract it guards. Every bad defect this project shipped had passed a producer-side test.

**Fetcher samples.** `backend/testing/record_fixtures.py` runs by hand only. It made one request per source (World Bank WDI and SPI, IMF, RSF, PISA, the FMP calendar, Google News), trimmed each answer to what the parser needs, and wrote it to `backend/testing/fixtures/` with a sidecar giving the source URL, the date and what was cut. The FMP key is stripped, and the script refuses to finish if the key appears anywhere in the folder. When a source changes format, rerun it and fix whichever test fails.

## The behaviour freeze

`backend/testing/test_behaviour_freeze.py` pins what the backend computes, stores and sends, so a change meant to alter nothing (a rename, a split, a comment pass) can prove it altered nothing. It records 479 values in `backend/testing/fixtures/behaviour_freeze.json`, each under a stable logical key and each its own assertion:

| Prefix | What is pinned |
|---|---|
| `version.` | every version and stamp a row carries or a cache is keyed on |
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

Its stored inputs are copies under `backend/testing/fixtures/freeze/`, checked byte for byte. Values that differ per machine or commit (git sha, library versions, hostnames, clocks) are left out.

**How a failure reads.** A moved value fails its own test with `<key> moved.` followed by the frozen and the produced value, so the failure names what changed. A key the code no longer produces, or a new one the fixture lacks, fails `test_the_freeze_covers_exactly_what_the_code_produces` with both lists.

**Re-recording.** Only when the change is meant to move that value: a new command, a deliberate change to the instrument, stored data deliberately removed. Never to make a refactor pass.

    python backend/testing/test_behaviour_freeze.py --record <key prefix> --reason "<one line: why it moved>"

It re-records only the keys under that prefix (adding new ones, dropping ones the code no longer produces) and appends the date, the keys and the reason to the fixture's `updates` log. There is no record-everything default and no update without a reason.

## Every guard can fail: `mutate.py`

A test that passes on broken code is worse than none. `backend/testing/mutate.py` proves each guard has a test that catches it:

    python backend/testing/mutate.py            # all 68 mutations, about five minutes
    python backend/testing/mutate.py -k quote   # only the guards whose name matches

It copies the git-tracked tree once into a temporary directory (so `backend/.env` and untracked files never come along), then for each mutation deletes a check, inverts a comparison or drops a key component in one place, runs the suite with `-x`, records the first failing test, and restores the file. The working tree is never written. A mutation the suite survives is a missing test: add one and rerun. All 68 are caught.

Each mutation's `old` text must occur exactly once in its file, or the script stops, so a mutation that silently stopped applying is never reported as caught. Two consequences when editing code: a line holding one of those strings must not be reformatted without updating `mutate.py`, and a file rename updates its path in `mutate.py` in the same change.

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
| Masking | the gazetteer finds every term for all 48 countries; symbols flush against digits; the dollar exemption; regenerate then redact; the tripwire; no publisher or country field in either masked payload | `test_masking.py` |
| Replay | a stored week rebuilds byte for byte from its manifest; a rebuild is never reported as verified | `test_replay.py` |
| Forecast ledger | on time, `-late` or not graded; `-instrument` across a scorer switch; the noise floor's 1-point minimum; only on-time, same-instrument grades reach the memo and the export | `test_forecast.py` |
| Watch list | stable ids; ingest, resolve, supersede, expire in order; closed items never reopen; importance and the calendar rules; no placeholder in a published title | `test_watch.py` |
| Safety | stamps refuse a change and an empty write never erases one; `bootstrap` refuses a drifted table; the same-day guard skips before paying; the weekly spend cap | `test_safety.py` |
| Run ledger and meter | every attempt kept; readers take the latest; every row names its machine and database; reasoning and cached tokens billed at their rates | `test_ledger.py` |
| Fetchers | World Bank, IMF, RSF, PISA, FMP calendar and Google News parsed from the recorded samples | `test_fetchers.py` |
| Wiring | the census is written and stored in the snapshot, the gate decides what is scored, the report reads history | `test_invariants.py` (source checks, kept because no test runs the whole pipeline) |

Not covered: the frontend's SQL, including the track record's filter to production grades, because the frontend has no test runner yet.

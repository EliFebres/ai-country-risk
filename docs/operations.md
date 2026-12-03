# Operations

How to run the backend in production, keep it healthy and recover it. [how-it-works.md](how-it-works.md) explains what a run computes; this page is what an operator does.

Every command is `python -m backend.main <command>`, run from the repository root with the project's virtual environment.

## The database and the configuration

There is one database, the production one: its own Neon project, `ai-country-risk-prod`. The backend reaches it through **`DATABASE_URL`** in `backend/.env`, the owner's connection string. The weekly run and the prices poll write the product; `bootstrap` builds the schema, `forecast-report` writes its grades and ledger row, `readonly-role create` changes the role, and `replay` writes only its own diagnostic kinds. The backup, the audit and the week report read it through read-only connections, so the server refuses a write even if their code attempted one.

`backend/.env` also holds:

| Variable | Used by |
|---|---|
| `OPENAI_API_KEY` | every model call: `etl`, `run`, `replay`, `benchmark` |
| `FMP_API_KEY` | the economic calendar and live prices: `etl`, `run`, `prices` |
| `CRAWLBASE_TOKEN`, `CRAWLBASE_JS_TOKEN` | a missing image or publication date for each country's three top articles; optional, a run without them just has fewer images |

A command stops at launch and names every required variable that is missing. `backend/.env.example` lists them all.

**Production started clean**, with nothing copied from the old development database; its first week is 2026-11-30. In that week carry-forward had nothing to carry and every quality-report comparison said "first run". The forecast ledger grades its first 4-week outlooks from 2026-12-28 and its first 12-week outlooks from 2027-02-22. The noise floor was measured on the first week's test set (a median spread of 0, so it stays at its 1-point minimum).

## Pointing the frontend at the database

The frontend reads one variable, `DATABASE_URL` in its own environment, and every route goes through that one connection pool. It gets the read-only role's login, never the owner's string, and the backend does not keep a copy of it:

1. Run `python -m backend.main readonly-role create --rotate`. It sets a new password on `frontend_ro`, prints the role's connection string once, and then proves the role is read-only.
2. Copy the printed string into the frontend's environment as `DATABASE_URL`, wherever the frontend is deployed. It is not stored anywhere else and is not shown again; if it is lost, rotate again.

The read-only role is `frontend_ro`. It can log in, connect, and SELECT every table, including tables the owner creates later. It cannot INSERT, UPDATE, DELETE or CREATE. The owner may act as it (`SET ROLE`), which is how `readonly-role prove` and `readonly-role outlook` check it without its password. `readonly-role create` without `--rotate` reapplies the grants and changes no password, so the frontend's login keeps working.

## What runs and when

One action, once a day: `backend\scheduled_run.cmd`. It runs `python -m backend.main run --once`, which does three things:

1. **One prices tick.** The reference closes refresh if they are due, and live quotes are fetched for open markets.
2. **Is the week due?** It reads the newest `run_date` in `risk_snapshot`. The week is due when that date is more than 7 days old, or when there is none. If it is due, the whole weekly ETL runs for all 48 countries (the same as `etl`): panels, calendar and IMF refresh, then per country retrieval, the gate, digests, masking, the scorer, the snapshot, the outlook and the watch list; then the canary, the global alerts, the forecast ledger and the quality report. The run stops between countries if its metered spend passes $10.
3. **The alert check** (next section). The command exits 0 when all is well and 1 after an alert.

**Why daily, not weekly.** The supervisor decides from the database whether the week is due, so on the six days it is not, the task reads two dates and a price tick and spends nothing on models. A machine that was off on the due day catches up the next day it is on, not a week later. A run that scored nobody leaves the newest snapshot old, so the next day's check tries again. A run that scored some countries is not retried: the alert names the missing ones, and they are re-run by hand.

A full week costs about $2 in model calls for 48 countries.

## Scheduling the weekly run on Windows (Task Scheduler)

1. Open Task Scheduler, then **Create Task…** (not "Basic Task", which hides the settings below).
2. **General:**
   - Name it `ai-country-risk weekly run`.
   - Choose **Run whether user is logged on or not**. Tick **Do not store password** only if the repository and the virtual environment are on a drive the task can read without your login; otherwise leave it unticked and enter your password when you save.
   - Leave **Run with highest privileges** unticked; it needs none.
3. **Triggers → New:**
   - **Daily**, recur every 1 day, at a time the machine is usually on (for example 07:00). Daily, because the supervisor decides from the database whether the week is due.
   - Under Advanced, tick **Stop task if it runs longer than** 12 hours.
4. **Actions → New:**
   - Action: **Start a program**.
   - Program/script: `D:\Coding\ai-country-risk\backend\scheduled_run.cmd`
   - Start in: `D:\Coding\ai-country-risk`

   The wrapper changes to the repository root itself, sets UTF-8, unbuffered output and runs `<repo>\.venv\Scripts\python.exe -m backend.main run --once`. It sets no database target: the database is whatever `DATABASE_URL` in `backend/.env` names. If the repository moves, both paths move with it; the virtual environment's Python is always `<repo>\.venv\Scripts\python.exe`.
5. **Conditions:**
   - Untick **Start the task only if the computer is on AC power**.
   - Tick **Wake the computer to run this task** if it sleeps.
6. **Settings:**
   - Tick **Run task as soon as possible after a scheduled start is missed**.
   - Set **If the task is already running** to **Do not start a new instance**.
7. **The log.** The wrapper appends everything to `backend\data\logs\run-YYYY-MM-DD.log`, one file per day (gitignored): stdout and stderr both (`>> … 2>&1`), so a crash's traceback is in the file too. Each run starts with a `===== … run --once =====` line and ends with `===== exit N =====` (the wrapper's, in local time), and inside them the command stamps its own start and end in UTC: `=== 2026-11-29T22:15:03Z run --once: started ===` and `=== 2026-11-29T22:15:09Z run --once: finished, exit 0 ===` (or `aborted by <Error>, traceback on stderr`). The weekly run adds its own `=== AI Country Risk run started at … UTC ===` and `=== Run finished at … UTC ===`. Everything between is bare lines, with no timestamp or level prefix: the run's progress lines and the backend's logger lines read alike, in the order they happened (one logging setup, `backend/util/log.py`, called once by `main.py`). Library request logging (httpx, OpenAI, urllib3, LangChain) is held at WARNING, and any `apikey=`/`token=` value or URL password in a logged line is written as `<redacted>`. Task Scheduler's **Last Run Result** shows the same exit code: `0x0` is fine, `0x1` is an alert.

   To check a log holds no key, from the repository root: `python -m backend.util.log backend\data\logs\run-YYYY-MM-DD.log`. It reads the secret values from the environment and `backend\.env`, prints only a count per variable name, and exits 1 if any value occurs.

Test it once from Task Scheduler with **Run**. On a day the week is not due, the log shows `ETL: last ratings … -> skip.` and `exit 0`.

## The alert when a week is missed

After every `run --once` the supervisor raises an alert when either holds (the continuous `run` loop checks only after a tick that ran the ETL):

- the week was due and ran, but a roster country has no snapshot for that date. Each country's failure is caught so the others still run, so a run can finish with countries missing;
- no snapshot newer than 8 days exists at all: the week was due a day ago and nothing landed.

Each alert writes a `run_ledger` row with `job_type='alert'` and `status='error'`, prints a line starting `ALERT:` to the log, and makes the command exit with code 1. To find out what happened, read the `ALERT:` line in that day's log, then the `[run] FAILED XX: …` lines and the country's `etl` row in `run_ledger`, whose `error` column holds the first 500 characters of the failure. Check that the run actually reached the country before concluding anything about its data.

The quality report's first line says the same thing from the other side:

    [report] 0 days since the last complete week (2026-11-29, 48/48 scored)

A **complete week** is a date on which all 48 countries have a snapshot. Normally the line says 0 to 7 days. More than 8 means a week was missed, and the supervisor will have alerted too. "none yet" means no date has all 48.

## Reading the quality report

The ETL prints the report at the end of every week; `report` prints it again for the newest week. After the first line and the header (`=== Weekly quality report — <date> ===`):

- **One row per country:** `pool` (candidates after deduplication), `pass` (the gate's pass rate), `sel` (articles selected of the budget of 20), `ind` (indicators resolved of those expected), `cov` (evidence coverage), bodies by status, and any ledger with no articles. `not scored` means that country failed this week.
- `[report] N/48 countries scored`, then coverage, schema violations, digest failures and walls caught.
- **Flags last**, between rows of `!`. A flag is one of:
  - a schema violation in the scorer's answer, even one the validator repaired, and even on a first run;
  - an instrument change against the previous week: `scoring_params`, `prompt_version`, `data_version` (a scale end, a data source or the inflation source rule changed), or the model the API says it answered as (the **returned-model flag**, see below);
  - a change against the country's own recent history: the pool or the gate's pass rate fell, or a ledger resolved fewer indicators;
  - a country that failed two runs in a row.

"NO FLAGS — first run for every country" is what a first week says. A flag is a question to answer, not necessarily a defect: Taiwan resolves almost no indicators every week, and that does not flag because it does not change.

**The noise floor.** The forecast ledger calls a change a direction only beyond the noise floor: the median spread of `score_12m` across repeated merges of unchanged payloads, read from `repeat` rows. To add a week's worth, after the week has run:

    python -m backend.llm.forecast.noise repeat --date YYYY-MM-DD [--countries US,PT] [--cap 0.5]

It makes one more production-mode merge on each country's stored scorer input (the exact bytes, never a rebuild), combines it with the week's own data half and history, and stores the pair as a `repeat` row; about half a cent a country (the first week's five cost $0.025).

`forecast-report` prints the forecast ledger (coverage, hit rates, Brier scores, calibration, the late and cross-instrument plumbing rows, the watch list's precision) and records itself in `run_ledger`, which is what the frontend's forecast report page serves. `forecast-export` writes the matured outlooks with their payloads and grades as JSONL under `backend/data/exports/`; it is empty until outlooks mature.

## Backup and restore

**Backup.**

    python -m backend.main backup --label before-<what>

It writes every one of the twelve tables to its own CSV with a header in `backend\data\backups\`, through read-only connections, named `YYYY-MM-DD-<database>[-<label>]-<table>.csv` (the UTC date and the database's name). The label takes letters, digits, `-` and `_`. The folder is gitignored. It refuses to overwrite, so a second backup on the same day needs a different `--label`.

Take one before anything that changes the database other than the weekly run: a schema change, a hand-written UPDATE or DELETE, a re-run of a country you are unsure of.

**Restore.**

1. **First choice: Neon's point-in-time restore.** In the Neon console open the project `ai-country-risk-prod`, then **Branches**, then **Restore** (or create a branch from a past point in time). It restores the whole database to a moment, roles and grants included, and needs no files. Restore to a new branch first, check it, then make it the primary.
2. **Fallback: the CSVs**, into a freshly built database (a new Neon branch, never the live one). Point `DATABASE_URL` at the new branch's owner string, then:

       python -m backend.main bootstrap
       psql "<the new branch's owner URL>" -c "\copy country FROM 'backend/data/backups/<date>-<database>-<label>-country.csv' CSV HEADER"

   Repeat the `\copy` for each table, `country` first, since every other table references it. Then run `readonly-role create --rotate`, because roles do not travel in CSV, and copy the string it prints into the frontend's environment as `DATABASE_URL`.

## Running one country again

When the alert or the report says a country is unscored:

    python -m backend.main etl --countries XX

It runs the same ETL for that country alone; an unknown code is refused, not skipped. A country already scored today is skipped before anything is paid for, so re-running one that succeeded costs nothing, and one that failed has no snapshot and runs. The run date is the UTC date the command starts on: re-run on the same UTC day if the week's dates should agree. After the date turns, the re-run writes a new date. The global alerts already stored for the date are kept, so the re-run country's new top articles do not enter that day's feed (a run of part of the roster ranks alerts only on a date that has none yet).

**A country scored wrongly because of a bug.** A snapshot's stamps can never be rewritten and the same-day guard skips a scored country, so the stored week has to be removed before it can be scored again. In this order:

1. **Fix the bug and commit it.** Every row is stamped with the commit it ran at, so the re-run must run from the commit that holds the fix.
2. **Back up and delete that country's rows for that date, in one command line**, so the delete cannot run without the backup:

       python -m backend.main backup --label before-rerun-XX && psql "%DATABASE_URL%" -c "BEGIN; DELETE FROM snapshot_diagnostic WHERE country_iso2='XX' AND run_date='YYYY-MM-DD' AND kind IN ('scorer-calls','outlook-arm','watch-eval'); DELETE FROM watch_item WHERE country_iso2='XX' AND first_seen_run_date='YYYY-MM-DD'; DELETE FROM country_outlook WHERE country_iso2='XX' AND run_date='YYYY-MM-DD'; DELETE FROM risk_snapshot WHERE country_iso2='XX' AND run_date='YYYY-MM-DD'; COMMIT;"

   These are the rows a run writes for one country and date: the snapshot, the outlook, the watch items it saw first, and its diagnostics (the raw scorer calls, any outlook arm, the watch list's grade). Leave `run_ledger` alone: it keeps every attempt by design and is the record of what happened. `replay` and `rescore` diagnostics of that date are measurements, not the run's, and stay. Watch items first seen in an earlier week keep the sighting the bad run gave them. If the bad snapshot was also the realization of an earlier outlook, that grade (kind `outlook-eval`, stored under the earlier outlook's date) was made against the wrong score; check for it before re-running.
3. **Re-run** with `etl --countries XX`, on the same UTC date as the week being replaced. On a later day the re-run is written under the new date and the old week stays missing.

## What never to run against the production database

- **Destructive SQL without a backup in the same command line.** Any DROP, TRUNCATE, DELETE, UPDATE or migration runs as `python -m backend.main backup --label before-<what> && <the change>`, so the change cannot happen without the backup.
- **A reset.** There is no reset command and there should not be one. `bootstrap` only creates what is missing, and refuses a table in the wrong shape rather than replacing it.
- **`replay` without meaning to.** It re-scores stored weeks through another model from the database alone. It never writes `risk_snapshot`, but it pays for model calls and writes its results into `snapshot_diagnostic` (kind `replay` or `rescore` for the scorer, `replay-gate` for the gate) beside production's own diagnostics. Run it with `--project-only` first and a `--cap-usd`.
- **The owner's connection string anywhere the frontend can read it.** The frontend's `DATABASE_URL` is the `frontend_ro` string `readonly-role create --rotate` prints.

The benchmark never opens a database connection, so it is safe to run at any time.

## Running the benchmark when a model changes

`gpt-6-luna` has no dated snapshot, so the model behind the name can change without notice. The API reports which model actually answered (stored per call in the `scorer-calls` diagnostics), and the quality report flags a country whose answering model differs from the previous week's. The weekly canary also warns when its Kuwait re-score drifts more than a point from the reference.

When the flag or the canary fires, or before choosing a new model:

    python -m backend.main benchmark --model <id> [--effort <level>]

The model must be priced first (`PRICES_USD_PER_1M` in `backend/util/usage.py`); an unpriced model is refused before anything else. `--effort` sets the scorer's reasoning effort, and the gate's unless `--gate-effort` is given. The command prints a cost projection (about $0.34 for `gpt-6-luna`) and refuses one above `--cap-usd` (default $1); `--project-only` prints the projection and stops. It makes five production-mode merges on each of six frozen masked payloads (US, PT, KW, HK, TW, RU) and runs the gate on the 60 hand-labelled articles, compares both with the stored production references, and writes `backend/benchmark/reports/<model>_<effort>[_gate-<effort>]_<date>.json` with a Markdown summary beside it ([backend/benchmark/README.md](../backend/benchmark/README.md)). The lines, and what the production model passed (`gpt-6-luna`, scorer at `low`, gate at `none`):

| Line | Pass | `gpt-6-luna` |
|---|---|---|
| Worst `score_12m` SD across five merges | ≤ 1.0 | 0.548 (US) |
| Face validity | RU highest, PT lowest or second lowest | RU 57 > KW 40 > US 26 > HK 25 > TW 21 > PT 19 |
| Share of levels nulled by the quote rule | ≤ 0.15 | 0.073 |
| Failed calls and merges | none | none |
| Gate agreement with the labels | no worse than 51 of 60, and 38 of the 46 non-examples with recall at least 31 of 34 | 51 of 60, 38 of 46, 31 of 34 |

**Making a switch.** If a candidate passes and you decide to switch:

1. Change the role's entry in the `MODELS` block (`backend/llm/models.py`): the model id, its effort and its output caps. If the API refuses a parameter at that effort, add it to `UNSUPPORTED_PARAMS` beside it.
2. Give the canary a reference for the new scorer. No command does this; it is a hand edit from the benchmark report:
   - In the report's JSON, `scorer.per_country.KW.reference` is already in the canary's reference format: the payload's hash, the prompt version, the first merge's answer and `all_merges_score_12m` (the five merges' scores, whose median the canary compares with).
   - Save that object as a new file under `backend/benchmark/fixtures/`, for example `<model>/<effort>/reference_KW.json`.
   - Add an entry to `REFERENCES` in `backend/llm/canary.py`, keyed by the scorer's tag (`<model>@<effort>`, or the bare model id with no effort), with `payload` the existing `step5e/payload_KW.json`, `reference` the new file and `tolerance` in composite points (1 for every reference so far).
   - Re-record the freeze's `version.canary.references` key with a reason ([testing.md](testing.md#the-behaviour-freeze)).

   The benchmark must have run under the prompt in force: a reference whose `prompt_version` differs from the code's makes the canary report `reference_prompt_mismatch` instead of a score. Without a reference for its tag the canary reports `no_reference` and the run goes on.
3. Commit before the next weekly run. The switch is a step in the series: the next week's `scoring_params` and model stamps change, and the quality report flags it for every country. Carry-forward continues if the questions did not change, and each carried level names the model that produced it. Forecasts made before the switch and realized after it are graded `-instrument` and kept out of the track record.

Weeks scored by the old model stay in the database, stamped with what produced them.

## Refreshing the hand-built inputs

Three inputs are not fetched by the weekly run and go stale on their own calendars: PISA, RSF and the exposure cards. Each refresh changes the data half or the gate for some countries, so do it deliberately, commit it on its own, and expect the next quality report to show the change. The World Bank panel refreshes itself (below).

**Each hand-built series says when it is stale.** `indicators.CURATED_EDITIONS` states each series' latest published edition and when the next is due. When the stored edition is behind, or the next one's due date has passed, the run output and the quality report's first lines say so, one line per series (`[editions] OECD.PISA.MEAN: the stored edition is 2022, the latest published is 2025: …`), and the census names each country affected (`EDITION BEHIND`). The line fires every week until the series is rebuilt; after a rebuild, raise `expected`, `next` and `next_due` in `CURATED_EDITIONS` in the same commit.

**PISA (OECD).** The file in use is PISA 2025 (published 2026-09-08, statlink `stat.link/z1xqot`). The next round, PISA 2029, has no announced date. PISA is one of three `edge` indicators, so a new round moves `edge` and not the composite. The OECD site refuses scripted downloads, so the statlink spreadsheet is saved from a browser.

1. In `backend/data_fetching/curated_build.py`, update the PISA constants to the new round: `PISA_ROUND`, `PISA_PUBLISHED`, the statlink `PISA_XLSX_URL`, `PISA_SHEET`, `PISA_SOURCE_URL` and `PISA_SOURCE_TABLE`, the column of each domain (`PISA_COLUMNS`; the order changed in 2025), the OECD averages the new table prints (`PISA_OECD_AVERAGE`), new `PISA_SPOT_CHECKS`, `PISA_EXPECTED_ROWS`, and the name map and exclusions for economies that did or did not sit it.
2. Save the statlink spreadsheet from a browser and run `python -m backend.data_fetching.curated_build --pisa-xlsx <path>`. It rebuilds the whole curated file (RSF included) and refuses to write if the OECD averages, the row count, the check that the three domains differ, or a spot check fails. The checks are per edition by design, so running it against a new table with the old constants fails loudly.
3. Re-record the builder's test fixture from the same file (`python backend/testing/record_fixtures.py pisa=<path>`), raise `CURATED_EDITIONS` in `backend/util/indicators.py`, review the diff of `backend/data/curated.csv` and commit them together. The builder holds one PISA round at a time; values already stored in the database keep their own as-of date, so the new round arrives as a new vintage rather than a silent revision.

**RSF World Press Freedom Index.** Annual, published on World Press Freedom Day (3 May); the 2026 index (assessing 2025) is in use, and the next is due in early May 2027. Add the new index year to `RSF_YEARS` and a set of spot checks for it to `RSF_SPOT_CHECKS` (a year without spot checks loads unchecked), run the builder, review and commit. RSF is an `information` indicator, so it moves the composite.

**The World Bank panel, including the WGI vintage.** The weekly run keeps each country's World Bank panel (WDI, WGI and SPI series) in `backend/data/wb_panel_wide/`, which is not in git. It rebuilds a panel from the World Bank API when the panel is missing, lacks a column the indicator registry expects, has no recorded fetch date, or was fetched more than 90 days ago (`panels.PANEL_MAX_AGE_DAYS`). The fetch date is in each partition's `fetched.json`, beside each column's latest year. A rebuild replaces the partition only once the new one is written, so a failed fetch keeps the old panel. The census lists each resolved series' period and fetch date (`[census]   series period/fetched: …`). So a new WGI or WDI release arrives within a quarter with no hand step, and every country's data half may move in the week it does. To force a rebuild sooner, delete that country's `fetched.json`.

**The exposure cards.** Yearly. The gate's spillover test reads each country's main trade partners, exports, neighbours and security rivals from `backend/llm/exposure_cards.json`, beside the gate's code. Rebuild with `python -m backend.data_fetching.exposure_cards_build`, which clones the Factbook data (`factbook.json` on GitHub) and rewrites that file; add `--clone <dir>` to reuse an existing clone. Re-read the hand-written sea neighbours and rivals in the builder, review the diff and commit. The cards' hash is part of the gate's cache version, so every gate verdict is re-earned on the next run: one gate call per candidate, a few cents.

## Trying a change before a week: the dry run

    python -m backend.main etl --dry-run [--test-set | --countries XX YY]

It runs everything the weekly run does (panels, calendar, IMF, retrieval, the gate, selection, digests, masking, the scorer, the combine, the outlook, the watch list, the canary, the alerts, the forecast ledger and the quality report) and pays for the model calls the same way, but against a **local stand-in**, never the database:

- Production is read once, through one read-only connection, to seed an in-process DuckDB with its tables (`backend/util/shadow.py`; `article` and `llm_artifact` only for their recent rows, so the caches still hit). The server would refuse a write on that connection, and the week itself never opens one: inside the run every connection is the stand-in.
- The World Bank panels are rebuilt, if due, in a temporary copy of `backend/data/wb_panel_wide/`, which is left as it was.
- It writes one JSON per country and a `summary.json` under `backend/data/reports/dry-run/<date>/` (gitignored): `score_12m`, the data-only score, each ledger as score, data and news, the data half and the inflation figure before and after, the panel's rebuild reason, the indicators resolved with their periods and fetch dates, editions behind, articles selected, masking tallies, schema violations, the stamps, the top five watch items, the outlook and the cost. The summary holds the rows seeded, production's schema drift and the edition warnings.

Use it before the first week after any change to the instrument, and to check a fix before re-running a country for real. It costs what the same countries cost in a week (about $0.05 a country); a dry run of the test set is about $0.25. It stops between countries at the weekly cap like a real run.

## The read-only tools

| Command | What it is for | Writes |
|---|---|---|
| `audit [--label <name>] [--only <checks>]` | Does the record say what the code means? Read-only checks named `schema`, `cadence`, `stamps`, `carry`, `rebuild`, `caches`, `indicators`, `watch`, `ledger`, `integrity` and `run_ledger`; `--only` takes a comma-separated list of them. The report is `audit_<label>.json`, the label defaulting to today's UTC date. Run it before and after any fix, with a label. | a JSON report in `backend/data/reports/` |
| `week-report <date> [--log <path>]` | One week across all 48 countries, per country: scores, data and news halves, the funnel from candidates to selected, the thin-pool rule, masking, calls and cost. `--log` points at that day's run log, from which it reads the story counts. | JSON and Markdown in `backend/data/reports/` |
| `readonly-role prove` | Acts as `frontend_ro` through the owner's connection (`SET LOCAL ROLE`, no password needed) and shows SELECT works while INSERT, UPDATE, DELETE and CREATE are refused with a permission error. One transaction, always rolled back, never committed. | nothing |
| `readonly-role outlook [--iso2 PT]` | Acts as `frontend_ro` the same way and runs the four queries the frontend's outlook route makes for one country: the latest outlook, the open watch items, the grade counts and the watch precision. Exits 1 if the country has no outlook. | nothing |
| `readonly-role create [--rotate]` | Creates `frontend_ro` if it is missing, then reapplies its grants (SELECT on every table now and later, and the owner's right to act as it) and runs the proof. **The one command here that writes**: it changes roles in the database. A new role, or `--rotate`, gets a new password and prints its connection string once, for the frontend's environment; without `--rotate` an existing role's password is unchanged and nothing secret is printed. Nothing is written to `backend/.env`. | the role |

`backend/data/reports/` is gitignored.

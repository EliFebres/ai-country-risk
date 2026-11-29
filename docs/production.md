# Production (step 7c, 2026-11-29)

This file is two things: the record of the session that ran all 48 countries for the first time and stood up the production database, and the operations guide for running it from here on (Part 5 onward is the guide).

## Status: stopped partway, 2026-11-29

The session was stopped before Part 1 finished. Where it stands:

- **Part 1 (all 48 into dev): incomplete.**
  - The dev ETL scored 19 of the 43 countries it ran, then ended partway through GB when the session's process exited. Those 19 run in roster order, from AU through CH.
  - No country failed, and the log has no traceback, `MaskLeak` or budget stop. The 19 cost about $0.88, at about 5 minutes and $0.045 each.
  - The 5 test-set countries were skipped by the same-day guard. Their dev rows for 2026-11-29 come from `0f22069`, the step 6 code before 7a, so they are not on the current instrument.
  - The 48-country table, the pre-set checks and the dev audit have not been run. Re-running `etl` on dev the same UTC day skips the 19 already scored and runs the rest. On a later day it runs all 48 again.
- **Part 2 (stand up prod): done.**
  - `bootstrap` made 12/12 tables, every one with verify true, and the drift check is clean.
  - `frontend_ro` is created, and `prove` passed: SELECT allowed; INSERT, UPDATE, DELETE and CREATE refused with 42501. Its default privileges cover future tables.
  - `backup --label first` wrote 12 empty CSVs named `2026-11-29-prod-neondb-first-*.csv`, and they are gitignored.
  - A measurement started with `RISK_DB_TARGET=prod` is refused live.
- **Part 3 (first prod week): not started.** Prod has no rows.
- **Part 4:** the variable is documented below. The read-only query for PT has not been run, because prod has no rows yet.
- **Part 5:**
  - `run --once`, the alert and the report's first line are built and tested.
  - `backend/scheduled_run.cmd` is the Task Scheduler action.
  - The not-due exit against prod has not been run: prod has no snapshot, so it would find the week due and run it.
- **Part 6:** the guide below.

## The production database

- **Where.** Its own Neon project, `ai-country-risk-prod`, not a branch of the dev project, so nothing done to dev can reach it. It sits on cell `c-8.us-east-2` (dev is on `c-7`). The backend reaches it with `RISK_DB_TARGET=prod`, which makes `util/db.py` read `PROD_DATABASE_URL` from `backend/.env`. There is no fallback: if `prod` is selected and `PROD_DATABASE_URL` is empty, the command stops (`test_prod_never_falls_back_to_the_dev_url`).
- **Prod starts clean.** Nothing was copied from dev.
  - Dev keeps the measurement record, the September to November history and the gpt-4o-era forecasts.
  - Prod's series, outlooks, watch list and forecast ledger begin with its first week, 2026-11-29, on one instrument (the step 7a/7b code) and one model (`gpt-6-luna`, `constants.MODELS`).
  - In prod's first week carry-forward has nothing to carry, every quality-report comparison says "first run", and the forecast ledger has nothing to grade. This is expected and lasts one week (carry, comparisons) or four and twelve weeks (the 4w and 12w grades).
- **Who can write it.** Only the weekly run, as the owner `neondb_owner`. Measurement code refuses to start with `RISK_DB_TARGET=prod` (`db.measurement_entry`, tested across all eleven measurement modules). The audit, the backup and the week report read prod through read-only connections (`db.read_only`), so the server refuses a write even if their code tried one.
- **The frontend's role.** `frontend_ro` has LOGIN, CONNECT, USAGE on `public`, SELECT on every table, and default privileges so a table the owner creates later is readable too. It cannot INSERT, UPDATE, DELETE or CREATE. `python -m backend.util.readonly_role create` made it (idempotent; re-running rotates the password); `... prove` shows what it can and cannot do. Its connection string is `PROD_READONLY_DATABASE_URL` in `backend/.env`, and only there.

## Pointing the frontend at prod

The frontend reads one variable, **`DATABASE_URL`** (`frontend/app/lib/risk-server.ts`, `pool()`): every route, `/api/outlook` and `/api/outlook/report` included, goes through that one `pg` pool. To point it at prod, set the frontend's `DATABASE_URL` to the value of `PROD_READONLY_DATABASE_URL` from `backend/.env`, wherever the frontend is deployed. It never needs the owner's string. The frontend's code was not changed.

## The weekly run

**What runs.** One command, once a day:

    backend\scheduled_run.cmd

It sets `RISK_DB_TARGET=prod` itself (so it does not depend on what `backend/.env` says) and runs `python -m backend.main run --once`:
1. One prices tick: the reference refreshes if they are due, and live quotes for open markets.
2. **Is the week due?** It reads `max(run_date)` from prod's `risk_snapshot`. The week is due when that is more than 7 days old, or when there is none.
3. If it is due, it runs the whole ETL for all 48: panels, calendar, IMF, then per country the news, gate, digests, scorer, snapshot, outlook and watch list. Then the canary, the alerts, the forecast ledger (`forecast_eval.run` grades matured outlooks; `write_lessons`) and the quality report. The ETL stops between countries if the metered spend passes `WEEKLY_CAP_USD` ($10).
4. **The alert.** It writes a `run_ledger` row with `job_type='alert'` and `status='error'`, and prints a line starting `ALERT:`, when either of these holds:
   - the week was due and ran, but a roster country has no snapshot for that date (`run_etl` catches each country's failure, so a run can finish "ok" with countries missing);
   - no snapshot newer than 8 days exists at all.
5. It exits 0 when all is well and 1 after an alert.

**When.** Daily, not weekly. The supervisor decides from the database whether the week is due, so the six days it is not cost two queries and a prices tick. A machine that was off on the due day catches up the next day it is on, rather than a week later. That one-day gap is what cost two weeks in November.

**Scheduling it on Windows (Task Scheduler).**
1. Open Task Scheduler, then **Create Task…** (not "Basic Task", which hides the settings below).
2. **General:**
   - Name `ai-country-risk weekly run`.
   - Choose **Run whether user is logged on or not**, and tick **Do not store password** only if the repo and the venv are on a drive the task can read without your login. Otherwise leave it unticked and enter your password when you save.
   - Leave **Run with highest privileges** unticked; it needs none.
3. **Triggers → New:**
   - **Daily**, recur every 1 day, at a time the machine is usually on (for example 07:00).
   - Under Advanced, tick **Stop task if it runs longer than** 12 hours.
4. **Actions → New:**
   - Action: **Start a program**.
   - Program/script: `D:\Coding\ai-country-risk\backend\scheduled_run.cmd`
   - Start in: `D:\Coding\ai-country-risk`

   The wrapper runs `<repo>\.venv\Scripts\python.exe -m backend.main run --once`. If the repo moves, both paths move with it; the venv's Python is always `<repo>\.venv\Scripts\python.exe`.
5. **Conditions:**
   - Untick **Start the task only if the computer is on AC power**.
   - Tick **Wake the computer to run this task** if it sleeps.
6. **Settings:**
   - Tick **Run task as soon as possible after a scheduled start is missed**.
   - Set **If the task is already running** to **Do not start a new instance**.
7. **The log.** `backend\data\logs\run-YYYY-MM-DD.log`, one file per day, appended to and gitignored. Each run starts with a `===== … run --once =====` line and ends with `===== exit N =====`. Task Scheduler's **Last Run Result** shows the same exit code: `0x0` is fine, `0x1` is an alert. Find the `ALERT:` line in that day's log.

Test it once from Task Scheduler with **Run**. On a day the week is not due, the log shows `ETL: last ratings … -> skip.` and `exit 0`.

## Reading the quality report

The ETL prints it at the end of every week. `python -m backend.main report` prints it again for the newest week. The first lines are:

    [report] 0 days since the last complete week (2026-11-29, 48/48 scored)
    [db] target=prod  host=…  database=neondb
    === Weekly quality report — 2026-11-29 ===

- **The first line is the one to read.** A complete week is a date on which every one of the 48 has a snapshot. Normally this says 0 to 7 days. More than 8 means a week was missed, and the supervisor will also have written an alert. "none yet" means no date has all 48.
- One row per country:
  - `pool`: candidates after dedupe;
  - `pass`: the gate's pass rate;
  - `sel`: selected of the budget of 20;
  - `ind`: indicators resolved of expected;
  - `cov`: evidence coverage;
  - bodies by status;
  - ledgers with no articles.

  `not scored` means that country failed this week.
- `[report] N/48 countries scored`, then coverage, schema violations, digest failures, and walls caught.
- **Flags last**, between rows of `!`. A flag is one of:
  - a schema violation in the scorer's answer. This fires even when the validator repaired it, and even on a first run;
  - an instrument change against the previous week: `scoring_params`, `prompt_version`, or the **model the API says it answered as**. The last is the returned-model flag; see below;
  - a change against the country's own recent history: the pool or the gate pass rate fell, or a ledger resolved fewer indicators;
  - a country that failed two runs in a row.

  "NO FLAGS — first run for every country" is what prod's first week says.

## Backup and restore

**Backup.**

    set RISK_DB_TARGET=prod
    python -m backend.main backup --label before-<what>

- It writes all twelve tables to CSV with a header, in `backend\data\backups\YYYY-MM-DD-prod-neondb[-label]-<table>.csv`, through read-only connections. The folder is gitignored.
- It refuses to overwrite: a second backup on the same day needs a different `--label`.
- Take one before anything that changes prod other than the weekly run: a schema change, a hand-written UPDATE, a one-country re-run you are unsure of.

**Restore.**
1. **First choice: Neon's point-in-time restore.** In the Neon console, open project `ai-country-risk-prod`, then **Branches**, then **Restore** (or create a branch from a past point in time). It restores the whole database to a moment, including roles and grants, and needs no files. Restore to a new branch first and check it, then make it the primary.
2. **Fallback: the CSVs**, into a freshly bootstrapped database (a new Neon branch, never the live one):

       set RISK_DB_TARGET=prod          (pointing PROD_DATABASE_URL at the new branch)
       python -m backend.main bootstrap
       psql "<that branch's owner URL>" -c "\copy country FROM 'backend/data/backups/<file>-country.csv' CSV HEADER"

   Repeat the `\copy` for each table, `country` first (the others reference it). Then rerun `python -m backend.util.readonly_role create`, since roles do not travel in CSV.

## Running one country again

When the alert or the report says a country is unscored:

    set RISK_DB_TARGET=prod
    python -m backend.main etl --countries XX

- It runs the same ETL for that country alone. An unknown code is refused, not silently skipped.
- The same-day guard reads the selected database only. A country already scored today is skipped, so re-running a country that succeeded costs nothing. One that failed has no snapshot and runs.
- After the UTC date turns, a re-run writes a new date. Do it the same UTC day if the week's dates should agree.

## Never against prod

- **Measurement modules** (`step5e`, `step6`, `step7a`, `scorer_measure`, the gate and blind-label modules, `payload_dump`). They refuse to start with `RISK_DB_TARGET=prod`; don't work around it.
- **Drop, truncate, delete or a migration** without a `backup` in the same command line, e.g. `python -m backend.main backup --label before-x && <the change>`.
- **A reset.** There is no `bootstrap --reset` and there should not be one. `bootstrap` only creates what is missing, and refuses a table in the wrong shape (`SchemaDrift`) rather than replacing it.
- **`replay` or `rescore`.** They write diagnostics for a model comparison; dev is where comparisons happen.
- The owner's connection string anywhere the frontend can read it. The frontend uses `frontend_ro`.

## When the model OpenAI serves changes

`constants.MODELS` names `gpt-6-luna`. The API reports which model actually answered (`response_model`), and the quality report flags a country whose answering model differs from the previous week's. When that flag appears:
1. Check `run_ledger` and the `scorer-calls` diagnostics for the new `response_model` string. Is it a dated snapshot of the same model, or a different one?
2. **Do not change `constants.MODELS` on prod in response.** Measure on dev first. The step 6 path (`replay --kind rescore` on dev, the frozen references, the noise floor) is how a model change was measured last time (`docs/model-switch-luna.md`).
3. Weeks scored by the other model stay in prod, stamped by `scoring_params`. The forecast ledger reports separately the outlooks pending across a scorer switch (`forecast_eval.pending_across_switch`).

## When PISA 2025 lands

`deferred.md` §1 explains this. PISA 2025 results are due in early December 2026. The OECD PISA series is curated by hand, and nothing polls it.
1. Build the new edition with `curated_build`. That needs new `PISA_*` constants, the statlink, and the spot checks §1 lists.
2. Do it on dev first and look at the change to `information` for a few countries.
3. Commit it. The next weekly run picks it up, and the series' `as_of` makes the change visible as a new vintage rather than a silent revision.

RSF's 2026 index follows the same path.

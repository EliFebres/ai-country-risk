# AI Country Risk: the backend

Once a week this backend scores 48 countries for investable risk and stores the result for the dashboard to read.

## What it produces

For each country, each week:

- **`score_12m`**: one number from 0 (no stress) to 100 (breakdown), and **`score_3m`**, the same number adjusted for dated events in the next 90 days.
- **Four ledger scores** on the same scale: `friction`, `order`, `information` and `edge`.
- **An outlook**: where `score_12m` is likely to be in 4 and in 12 weeks, as a range with probabilities.
- **A watch list**: the dated things that could move the score.
- **A forecast ledger**: each old outlook graded once its horizon has passed.

Each score has two halves. The data half scores published indicators on fixed scales in code. The news half comes from a language model that reads about 20 selected articles from the last 30 days and answers a 16-question checklist. The model never writes a number: it picks a level from 0 to 4 per question and cites its evidence, and code does the arithmetic.

[`docs/how-it-works.md`](../docs/how-it-works.md) walks through the whole instrument in about ten minutes, with one country's score worked out by hand. Read it before the code.

## Setup

You need Python 3.12 (the exact version is in `.python-version`) and a PostgreSQL database (the project uses Neon).

```bash
git clone https://github.com/EliFebres/ai-country-risk.git
cd ai-country-risk
python -m venv .venv
.venv\Scripts\activate            # Windows; on macOS or Linux: source .venv/bin/activate
pip install -r backend/requirements.txt -c backend/constraints.txt

copy backend\.env.example backend\.env      # then fill it in
python -m backend.main bootstrap            # builds the twelve tables and verifies them
python -m backend.main run --once           # runs the week if it is due
python backend/test.py                      # the test suite: no network, no database, no model
```

`backend/.env` holds five values:

| Variable | What it is |
|---|---|
| `DATABASE_URL` | The owner connection string of the one database. Every command that uses it prints the host and database name before doing any work. |
| `OPENAI_API_KEY` | Pays for every model call. A full week costs about $2. |
| `FMP_API_KEY` | Financial Modeling Prep: the economic calendar and live prices. |
| `CRAWLBASE_TOKEN`, `CRAWLBASE_JS_TOKEN` | Optional. Used to find a missing image or publication date for each country's three top articles. |

`requirements.txt` lists what the code imports. `constraints.txt` holds everything those packages pull in to known versions, so two installs behave the same.

## Commands

Everything runs through one entry point: `python -m backend.main <command>`.

| Command | What it does |
|---|---|
| `run [--once]` | The supervisor. It reads the newest score date from the database and runs the week only when it is more than 7 days old. `--once` checks once and exits; a daily scheduled task runs this. |
| `etl [--test-set \| --countries XX …]` | Runs the week now, for all 48 countries or the ones named. A country already scored today is skipped. |
| `prices [--once]` | Polls live market prices for the dashboard. |
| `bootstrap` | Creates any missing table and verifies the schema. It never drops or replaces anything. |
| `report` | Prints the weekly quality report again. |
| `forecast-report`, `forecast-export` | Grades matured outlooks and prints hit rates and calibration; exports them as JSONL. |
| `week-report <date>` | One week, every country, in one table. Read-only. |
| `audit` | Checks that the stored record is consistent with the code. Read-only. |
| `backup [--label]` | Writes every table to CSV under `backend/data/backups/`. Read-only. |
| `readonly-role {create,prove,outlook}` | Creates the dashboard's read-only login and proves it cannot write. |
| `replay …` | Re-scores stored weeks through another model, for comparison. Writes diagnostics only. |
| `benchmark --model <id>` | Measures a candidate model against stored reference answers. Costs money; never touches the database. |

[`docs/operations.md`](../docs/operations.md) is the operator's guide: scheduling, the alert when a week is missed, backup and restore, re-running one country, and what to do when a model changes.

## How to study this codebase

Read `docs/how-it-works.md` first. Then read these files in this order. Each one is a stage of the weekly run, and each is short enough to read in one sitting.

1. **`main.py`**: the command table. Every command is one line naming the function it calls, so this is the map of entry points.
2. **`util/pipeline.py`**: start at `run_etl`. It is under 60 lines and reads as the run's table of contents: open the run, refresh the feeds, score each country, then the canary, alerts, forecast ledger and quality report. Follow `_score_country` for what happens to one country.
3. **`news_fetching/retrieval.py`** and **`gather.py`**: how a country's pool of candidate articles is built. Look for the eight theme queries and why the country's name alone is not enough.
4. **`llm/gate.py`**: the question that decides whether an article counts as evidence. The prompt is `llm/prompts/gate.txt`; read it beside the code.
5. **`llm/stories.py`**, **`selection.py`** and **`settle.py`**: one story takes one slot, the budget of 20 is filled across ledgers, and the set is settled once article bodies are read.
6. **`llm/digest.py`** and **`masking.py`**: each article is summarised, then every name that would reveal the country is removed. `util/gazetteer.py` holds the names. Look for why the scorer must not know which country it is reading about.
7. **`llm/instrument.py`** with **`llm/prompts/scorer_checklist.txt`**: the 16 questions, the 0 to 4 levels and the constants (`SCORING`) every later step uses. This is the contract with the model.
8. **`llm/validate.py`**: what is checked in the model's answer before any arithmetic, and what is set to null when a check fails.
9. **`llm/combine.py`** with **`llm/data_score.py`**: the arithmetic. The module docstring of `combine.py` is the formula. Look for the vote (how several calls become one answer), the rule for unanswered questions, the blend of data and news, and the composite.
10. **`data_upsert/schema.py`** and **`store.py`**: the twelve tables and every SQL statement that writes or reads them. `schema.py` says why each column exists.
11. **`llm/outlook/run.py`**, **`llm/watch.py`** and **`llm/forecast/grade.py`**: the forecast made beside each score, the list that remembers dated items, and how an old forecast is graded.

Three files are worth knowing about before you change anything:

- **`testing/test_behaviour_freeze.py`** pins every prompt, version stamp, cache key and the scoring arithmetic. If a change is not meant to alter results and this test fails, the change is wrong.
- **`testing/test_run_wiring.py`** replays a whole run offline and pins every database write, model call and log line, in order.
- **`util/shapes.py`** defines the shape of every dict that crosses a folder boundary.

[`docs/testing.md`](../docs/testing.md) explains both tests and how to run the suite. [`docs/decisions.md`](../docs/decisions.md) records why the design is what it is, one line per decision.

## Layout

| Folder | What lives there |
|---|---|
| `data_fetching/` | Published numbers: World Bank panels, the IMF refresh, the hand-built PISA and press-freedom series, the economic calendar, live prices. |
| `news_fetching/` | Finding and reading articles. |
| `llm/` | Every model call and all the arithmetic: the gate, selection, digests, masking, the scorer, the outlook (`outlook/`), the forecast ledger (`forecast/`). Prompts are in `prompts/`. |
| `data_upsert/` | The database: the schema, every read and write, backup, audit and the week report. |
| `util/` | The run itself (`pipeline.py`, `supervisor.py`, `dry_run.py` with its stand-in database `shadow.py`) and what everything shares: the roster, the indicator registry, the database connection, logging, cost metering. |
| `benchmark/` | The model benchmark and its stored reference answers. |
| `testing/` | The test suite and its fixtures. |

## The twelve tables

| Table | One row is | Written by |
|---|---|---|
| `country` | A country in the roster. | The start of every run. |
| `article` | One version of one article's text, keyed by URL and content hash. | The run, for every candidate it read. |
| `llm_artifact` | One cached model output: a gate verdict, a digest, a masked rewrite. Keyed by content hash and prompt version, so a changed prompt never reads an old answer. | The run. |
| `indicator_series` | One value of one indicator for one country and period, with the date it became knowable. | The run. |
| `risk_snapshot` | **The product**: one country's scores for one week, with a manifest recording exactly what produced them. A row is never edited once written. | The run. |
| `snapshot_diagnostic` | A measurement of the instrument rather than of a country: the raw scorer calls, the canary, outlook grades, replays. | The run, the forecast ledger, `replay`. |
| `run_ledger` | One unit of work: what ran, on which machine and database, what it cost, whether it failed. Alerts are rows here. | Everything. |
| `market_price` | A live price for the dashboard's prices pane. | `prices`. |
| `news_alert` | One ranked global news alert for a week. | The run. |
| `economic_calendar_event` | One upcoming economic release, ranked by importance. | The run. |
| `country_outlook` | One country's 4- and 12-week forecast for one week. | The run. |
| `watch_item` | One dated or developing item that could move a country's score, with its lifecycle. | The run. |

The dashboard reads the database through a read-only login (`readonly-role`); it never needs the owner's connection string.

## Where the history is

This backend was simplified in November 2026. The measurement code, experiment records and earlier documents that led to the current design are kept at the git tag **`v2-research-archive`**.

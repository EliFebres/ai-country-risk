<div align="center">

![AI Country Risk Dashboard](assets/ai-country-risk-banner.png)

# Geopolitical Investment Risk Scores for 48 Countries

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Next.js](https://img.shields.io/badge/Next.js-15-black?logo=next.js&logoColor=white)](https://nextjs.org/)
[![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)](https://react.dev/)
[![TypeScript](https://img.shields.io/badge/TypeScript-5-3178C6?logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![OpenAI](https://img.shields.io/badge/OpenAI-LangChain-412991?logo=openai&logoColor=white)](https://platform.openai.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-Neon-4169E1?logo=postgresql&logoColor=white)](https://neon.tech/)

</div>

> [!NOTE]
> 🔗 **[View the live dashboard](https://www.elifebres.com/work/ai-country-risk-dashboard/live)**

---

## Overview

Once a week, a Python backend scores 48 countries for investable risk: how risky it is to hold a country's stocks or bonds, or to run a business exposed to it. Each country gets a score from 0 (no stress) to 100 (breakdown), built from published economic and governance data and from the last 30 days of news. A Next.js dashboard shows the scores on a world map.

The language model never writes the score. It reads about 20 selected articles and answers a 16-question checklist, picking a level from 0 to 4 for each question and quoting its evidence. Code checks the quotes and does all the arithmetic, so the same evidence gives the same score.

![The dashboard: the world map](assets/dashboard-world-map.png)

![The dashboard: a country's detail](assets/dashboard-country-detail.png)

**Key Capabilities:**

- **A score you can trace**: every weekly score stores the articles, quotes, indicator values and model versions that produced it
- **Two halves per score**: published indicators scored on fixed scales in code, blended with the model's reading of the news
- **Country-blind scoring**: country names, cities, currencies and people are removed from the articles before the model reads them, so it scores the evidence and not the country's reputation
- **A forecast beside each score**: a range for where the score will be in 4 and in 12 weeks, graded against what happened once that time has passed
- **A watch list**: the dated events and developing stories that could move each country's score
- **Live market context**: prices, an economic calendar ranked by importance, and a global alerts feed

## Use Cases

- **Comparing countries**: rank 48 countries on one scale, with four sub-scores (`friction`, `order`, `information`, `edge`) that say where the risk comes from.
- **Following one country**: see what changed this week, which articles drove it, and what is on the calendar.
- **Checking the model's work**: read the quote behind every answered question, and the record of how past forecasts turned out.
- **Studying an LLM pipeline**: the backend is written to be read. It has a reading guide, a plain-language description of the method, and a dated log of every design decision.

## Getting Started

**Prerequisites:**
- [Python](https://www.python.org/) 3.12
- [Node.js](https://nodejs.org/) 18+ and npm
- A PostgreSQL database ([Neon](https://neon.tech/) is what the project uses)
- An [OpenAI](https://platform.openai.com/) API key and a [Financial Modeling Prep](https://site.financialmodelingprep.com/) API key

```bash
git clone https://github.com/EliFebres/ai-country-risk.git
cd ai-country-risk

# Backend
python -m venv .venv
.venv\Scripts\activate            # Windows; on macOS or Linux: source .venv/bin/activate
pip install -r backend/requirements.txt -c backend/constraints.txt
copy backend\.env.example backend\.env      # then fill it in
python -m backend.main bootstrap            # builds the twelve tables and verifies them
python -m backend.main run --once           # runs the week if it is due

# Frontend
cd frontend
npm install
npm run dev
```

Open [http://localhost:3000](http://localhost:3000).

> [!TIP]
> A full week for all 48 countries takes about four hours and costs about $2 in model calls. To try it on five countries first, run `python -m backend.main etl --test-set`.

## How It Works

Each week, for each country:

1. **Retrieve**: six news searches by theme (taxes and inflation, government and courts, security, press freedom, investment, and the economy at large).
2. **Gate**: a model decides whether each article is evidence, by asking who acted and on whom. Sport, opinion, ordinary crime and company news are excluded.
3. **Select**: one article per story, up to 20, spread across the four sub-scores.
4. **Mask**: each article is summarised and every name that would reveal the country is removed.
5. **Score**: the model answers the 16-question checklist several times, and the answers are merged by vote. A validator drops any answer whose quote is not in the article.
6. **Combine**: code blends the news answers with the data half and computes the score.
7. **Forecast**: a second model call gives a 4-week and a 12-week range, and the watch list is updated.

[`docs/how-it-works.md`](docs/how-it-works.md) explains each step in about ten minutes, with one country's score worked out by hand.

## Features

### Backend
- One command runs everything: `python -m backend.main run --once` checks the database and runs the week only when it is due, so it can be scheduled daily
- An alert when a week is missed or a country goes unscored
- Article verdicts, summaries and masked rewrites are cached by content and prompt version, so an unchanged article is not paid for twice
- A weekly spend cap, and a cost meter that records what each country cost
- A benchmark command for testing a new model against stored reference answers before switching
- A test suite of about 1,400 tests that uses no network, database or model, including one that replays a whole weekly run offline

### Dashboard
- A world map with a risk marker per country, the selected country's score, indicators, summary and top articles, and the world's mean, distribution and category trends
- A country page with the score's history chart, the model's brief and watch list, the articles behind each category, the data inputs and the score's composition
- A bottom bar with live news, AI-ranked alerts, the economic calendar and market prices
- Every value is read from the database through a read-only login; what the database does not hold is shown as a dash ([`frontend/DATA.md`](frontend/DATA.md))

## Configuration

### Environment Variables

Copy `backend/.env.example` to `backend/.env` and fill in the values:

```bash
# The owner connection string of the one database
DATABASE_URL=postgresql://USER:PASSWORD@HOST:PORT/DBNAME?sslmode=require

# Pays for every model call
OPENAI_API_KEY=sk-...

# Financial Modeling Prep: the economic calendar and live prices
FMP_API_KEY=...

# Optional: finds a missing image or date for each country's three top articles
CRAWLBASE_TOKEN=...
CRAWLBASE_JS_TOKEN=...
```

The frontend reads one variable, `DATABASE_URL`, from `frontend/.env`.

> [!TIP]
> Give the frontend a read-only login, not the owner's. `python -m backend.main readonly-role create --rotate` creates one that can only `SELECT`, and prints its connection string once.

## Tech Stack

| Layer | Technologies |
|---|---|
| **Frontend** | Next.js 15 (App Router), React 19, TypeScript 5, CSS modules, MapLibre GL 5, Motion, Vitest |
| **Backend** | Python 3.12, LangChain with OpenAI (`gpt-6-luna`), pandas, DuckDB, pytest |
| **Database** | PostgreSQL on Neon: twelve tables, created and verified by one `bootstrap` command |
| **Data sources** | World Bank, V-Dem (via Our World in Data), RSF World Press Freedom Index, OECD PISA, Google News, Financial Modeling Prep |

## Project Structure

```
ai-country-risk/
├── backend/            # The weekly scoring run (Python)
│   ├── main.py         # The one entry point: every command starts here
│   ├── data_fetching/  # Published numbers: World Bank, IMF, calendar, prices
│   ├── news_fetching/  # Finding and reading articles
│   ├── llm/            # Every model call and all the arithmetic; prompts in llm/prompts/
│   ├── data_upsert/    # The database: schema, reads and writes, backup, audit
│   ├── util/           # The run itself, and what everything shares
│   ├── benchmark/      # The model benchmark and its reference answers
│   └── testing/        # The test suite
├── frontend/           # The dashboard (Next.js)
├── docs/               # How it works, decisions, operations, testing, open items
└── assets/             # Images for this page
```

## Documentation

| Document | What it covers |
|---|---|
| [`backend/README.md`](backend/README.md) | Setup, the command list, and the order to read the code in |
| [`docs/how-it-works.md`](docs/how-it-works.md) | The method from news feed to number, in plain language |
| [`docs/decisions.md`](docs/decisions.md) | Why the design is what it is: one dated line per decision, with its evidence |
| [`docs/operations.md`](docs/operations.md) | Scheduling the weekly run, backup and restore, re-running a country, changing models |
| [`docs/testing.md`](docs/testing.md) | Running the tests, and the two tests that guard against unintended changes |
| [`docs/deferred.md`](docs/deferred.md) | Known gaps and open items |
| [`frontend/README.md`](frontend/README.md) | The dashboard |

## License

This project is licensed under the MIT License. See [`LICENSE`](LICENSE) for details.

## Acknowledgements

The scores rely on open data from the World Bank, the V-Dem Institute (through Our World in Data), Reporters Without Borders and the OECD, on news found through Google News, and on market data from Financial Modeling Prep.

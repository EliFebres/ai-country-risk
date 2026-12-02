# Frontend

Two pages over the backend's database, built with Next.js 15, React 19 and TypeScript. Desktop
only: below 1200 px wide the pages show a notice instead.

- **World Map** (`/`): a risk marker per country, the selected country's score, indicators,
  summary and top articles, the world's mean, distribution and category trends, and a bottom bar
  with live news, AI alerts, the economic calendar and which stock exchanges are open.
- **Country Detail** (`/country/TR`): the score's history chart, the model's brief and watch
  list, the articles behind each category, the data inputs and the score's composition.

Both take `?week=YYYY-MM-DD` and show the latest week without it.

## Setup

```
npm install
cp .env.example .env    # then set DATABASE_URL to the read-only login
npm run dev
```

`DATABASE_URL` must be the `frontend_ro` login, which can only `SELECT`. Create it, or get a new
password for it, from the repo root with `python -m backend.main readonly-role create --rotate`.

`npm test` runs the shaping tests, `npm run typecheck` the types, and `npm run build` a production
build. None of them needs a database: the pages read it at request time.

## Where the data comes from

[`DATA.md`](DATA.md) lists every field of both pages with its table, column and conversion, and
what is shown when the database does not hold it (a dash). Nothing is invented and nothing is
written.

## Reading order

1. `app/lib/worldmap/types.ts` and `app/lib/country/types.ts`: what each page shows.
2. `app/lib/db.ts`: every SQL read.
3. `app/lib/worldmap/shape.ts` and `app/lib/country/shape.ts`: rows to page data, with their tests beside them.
4. `app/lib/worldmap/data.ts` and `app/lib/country/data.ts`: the cached reads the pages and the three `app/api` routes call.
5. `app/components/worldmap/WorldMapPage.tsx`: the World Map's layout, week switching and selection.
6. `app/components/country/CountryDetailPage.tsx`: the Country Detail page's layout and week switching.

Shared pieces (the header, the count-up number, the sparkline, the design tokens in
`app/lib/worldmap/tokens.ts`) live under `worldmap` and are used by both pages.

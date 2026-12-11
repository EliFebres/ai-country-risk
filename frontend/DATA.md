# Where the data comes from

Both pages read the backend's Postgres database through the read-only login `frontend_ro`
(`DATABASE_URL` in `frontend/.env`). All SQL is in `app/lib/db.ts`; the pure functions in
`app/lib/worldmap/shape.ts` and `app/lib/country/shape.ts` turn rows into the contract types in
the two `types.ts` files. Nothing is written, and nothing is invented: a value the database does
not hold is `null` in the contract and a dash (`–`) on the page.

## Rules that apply everywhere

| Rule | Conversion |
|---|---|
| Score | `risk_snapshot.score_12m` (integer 0–100) ÷ 100. World means, deltas and horizons use the same 0–1 unit. |
| Category level | ledger score (integer 0–100) ÷ 25, giving 0–4. `FRICTION` = `friction_score`, `ORDER` = `order_score`, `INFORMATION` = `information_score`, `EDGE` = `edge_score`. |
| Band | `bandOf(score)` in `tokens.ts`: high `> 0.70`, elev `0.50–0.70`, low `< 0.50`. |
| State | `stateOf(score)` in `tokens.ts`: chaotic `> 0.70`, active `0.40–0.70`, calm `< 0.40`. The Risk Pulse names the same three `high`, `medium`, `low`. |
| Week | A `run_date` in `risk_snapshot`. `weeks` is every distinct `run_date`, oldest first. The page shows the week in `?week=YYYY-MM-DD`, or the latest. |
| World mean | `AVG(score_12m) / 100` over one `run_date`. It is not stored. |
| Rank | Position by score that week, highest first; ties by country name. |
| Change | This week minus the week before (`delta`), or minus four weeks before (`delta_4w`, `move_4w`). `null` when that earlier week has no row. |
| Age | `2d ago`, `5h ago` from a timestamp to now. `null` when the timestamp is. |
| Conflict | `manifest.scoring.conflict`: `scale` 1 to 3 is `minor`, `medium`, `major`; `theatre` is `abroad` or `home`; `points` (0–100) ÷ 100 is what the conflict added to `score_12m`. `null` when it added nothing. The points are already inside the score. `facts` holds what the size was cut from (`party`, `deaths`, `attacks`, `outage_days`, `outage_reach`, `war`); the page does not show it. |
| Uninvestable | `risk_snapshot.restricted_badge` is an object: the week's news said foreign investors are barred. A badge only; it changes no score. |
| Edge | Shown as a category. It has weight 0 in `score_12m`, so it is never part of anything labelled the risk score. |

Regenerate `app/lib/indicators.json` (the backend's indicator registry, which is Python) from the
repo root:

```
python frontend/scripts/export_registry.py
```

## World Map: `WorldSnapshot`

| Field | Source | Conversion | Missing |
|---|---|---|---|
| `run_date` | the week shown | ISO date | never |
| `weeks` | `risk_snapshot.run_date` | distinct, oldest first | never (no weeks: the page says there is no data) |
| `header.title`, `header.repo_url` | constants | | never |
| `header.coverage.rated` | `risk_snapshot` | rows that week | 0 |
| `header.coverage.total` | `country` | row count | never |
| `header.model` | `risk_snapshot.scoring_model` | the week's most common value | `null` |
| `selected` | `countries` | the rank 1 country | `null` when no country is rated |
| `countries[iso2].name` | `country.name` | | never |
| `countries[iso2].score` | `score_12m` | ÷ 100 | never (unrated countries have no entry) |
| `countries[iso2].prev_score` | previous week's `score_12m` | ÷ 100 | `null` |
| `countries[iso2].delta` | | `score − prev_score` | `null` |
| `countries[iso2].rank`, `.band` | | rank, `bandOf` | never |
| `countries[iso2].uninvestable` | `restricted_badge` | the Uninvestable rule | `false` |
| `details[iso2].iso2`, `.name`, `.state` | `country`, `score_12m` | `stateOf` | never |
| `details[iso2].updated` | `risk_snapshot.created_at` | `UPDATED 2D AGO` | never |
| `details[iso2].score`, `.delta` | as `countries` | | `delta` `null` |
| `details[iso2].uninvestable` | as `countries` | | `false` |
| `details[iso2].conflict` | `manifest.scoring.conflict` | the Conflict rule | `null` |
| `details[iso2].world_mean` | world mean of the week | | never |
| `details[iso2].history_16w` | `score_12m` of the last 16 weeks up to this one | ÷ 100, oldest first, only weeks that have a row | one value in week 1 |
| `details[iso2].categories` | the four ledger scores | ÷ 25 | `null` per category |
| `details[iso2].gauges` | `manifest.scoring.indicators` for four fixed codes, one per category: `FP.CPI.TOTL.ZG`, `GOV_WGI_RL.EST`, `RSF.PRESS.SCORE`, `SE.XPD.TOTL.GD.ZS` | `title` = registry name; `value` formatted by unit (see key inputs); `progress` = the indicator's stored risk score ÷ 100; `as_of` = its period (`2025`, `SEP 2026`) | `value`, `progress`, `as_of` `null` when the country has no such indicator. A `progress` of 0 (the best reading) is drawn as a short green arc, so an empty ring means only that the indicator is missing |
| the indicator ranking (the modal a ring opens) | `details[*].gauges` for that ring, every rated country | lowest `progress` first, ties by name; equal scores share a rank (1, 1, 1, 4); the risk column is `progress` × 100, rounded | a country with no such indicator is listed last, unranked, with dashes |
| the category ranking (the modal a category trend row opens) | `details[*].categories[c]`, every rated country | lowest level first, ties by name; equal levels share a rank; the level is written to two decimals and colored by the band of level ÷ 4 | a country with no level in the category is listed last, unranked, with a dash |
| `details[iso2].ai_summary` | `risk_snapshot.bullet_summary` | the scorer's paragraph naming the conditions behind the country's risk; any list markers an older week stored are removed and its lines joined (`summaryParagraph`) | `null` |
| `details[iso2].news` | `risk_snapshot.top_articles` (up to 3, by `rank`) | `source`, `title`, `url`, `image` as stored; `age` from `published_at` | empty list; `image`, `age` `null` |
| `world.mean` | world mean | | `null` when no country is rated |
| `world.delta`, `world.delta_4w` | world means of earlier weeks | change | `null` |
| `world.series_16w` | world mean of the last 16 weeks | oldest first | one value in week 1 |
| `world.bands` | `countries[*].band` | count per band | 0 |
| `world.category_trends[c].mean_level` | `AVG(ledger score)` that week | ÷ 25 | `null` |
| `world.category_trends[c].move_4w` | the same four weeks before | change | `null` |
| `world.highest`, `world.lowest` | `countries` | the 7 highest and 7 lowest by rank | shorter lists |
| `bottom.live_news` | constant `LIVE_CHANNELS` in `lib/worldmap/channels.ts` | `live: true` | never |
| `bottom.alerts` | `news_alert` where `run_date` = the week, by `rank` | `iso2` = `country_iso2`; `age` from `published_at`; others as stored | empty list; `age`, `source`, `importance`, `rationale` `null` |
| `bottom.events` | `economic_calendar_event`, `importance` h or m, from a day ago to 7 days ahead, by `event_time`, at most 200 | `country` = `country_name`; `importance` h/m/l → high/medium/low. The page keeps today's earlier events (the visitor's own day) above the NOW line and drops anything from before their midnight | empty list |

The calendar is always the current one, whichever week is picked: the database keeps no history of
it. It is read on every request; everything else refreshes every three hours.

The World markets column is not data: each exchange's regular hours are constants in
`lib/worldmap/exchanges.ts`, and open or closed is computed from the visitor's clock (no holidays,
no lunch breaks).

## Country Detail: `CountrySnapshot`

The page for a country and week is built from that country's rows up to and including the week,
so the picked week is always the chart's last point. A country with no row in or before the week
has no snapshot, and the page says `NOT RATED`.

| Field | Source | Conversion | Missing |
|---|---|---|---|
| `run_date`, `weeks` | the country's `run_date`s up to the week | oldest first | never |
| `header.title`, `.repo_url`, `.coverage`, `.model` | as the World Map | | as the World Map |
| `header.country` | `country.iso2`, `.name` | | never |
| `series.risk` | `score_12m` per week | ÷ 100 | never |
| `series.categories[c]` | ledger score per week | ÷ 25 | `null` per point |
| `series.world_mean` | world mean per week | | never |
| `series.max_index`, `.min_index` | `series.risk` | index of the highest and lowest score before the latest week, within the default range | `null` with no earlier week |
| `readout.score` | `score_12m` | ÷ 100 | never |
| `readout.delta_wk` | previous week | change | `null` |
| `readout.rank`, `.rated` | all countries' scores that week | rank; row count | never |
| `readout.vs_world` | | `score − world mean` | never |
| `readout.uninvestable` | `restricted_badge` | the Uninvestable rule | `false` |
| `readout.conflict` | `manifest.scoring.conflict` | the Conflict rule | `null` |
| `pulse.conflict` | `manifest.scoring.conflict` | the Conflict rule; the row under the score composition | `null` (the row reads NONE) |
| `readout.repeat_spread` | `snapshot_diagnostic`, `kind = 'repeat'`, this country and week: `payload.spread_12m` | ÷ 100 | `null` when the country was not repeated that week |
| `readout.category_level[c]` | ledger score | ÷ 25 | `null` |
| `readout.category_delta_wk[c]` | previous week | change | `null` |
| `ranges` | `weeks` | each of 3M (16 weeks), 6M (28), 1Y (52), ALL with `enabled`: the history is at least that long; ALL is always enabled | never |
| `range_default` | | 3M when enabled, otherwise ALL | never |
| `brief.generated` | constant `GENERATED WEEKLY` | | never |
| `brief.current_state.text` | `risk_snapshot.bullet_summary` | the same paragraph as the World Map's `ai_summary` (`summaryParagraph`) | `null` |
| `brief.current_state.meta` | `run_date`, `readout.delta_wk` | `WK 49 // +0.01` (ISO week number) | `WK 49 // –` |
| `brief.headed.text` | `country_outlook.headed_text` for the week | as stored (it writes its range as integers, `59-66`) | `null` |
| `brief.headed.horizon_low`, `.horizon_high` | `country_outlook.horizon_4w.score_low`, `.score_high` | ÷ 100 | `null` |
| `brief.headed.meta` | the horizon | `4 WK VIEW // 0.59 - 0.64` | `4 WK VIEW // –` |
| `brief.watch_list.items` | latest week: `watch_item` where `shown_rank` is set, `ORDER BY shown_rank`. Earlier week: that week's `run_ledger` row (`job_type = 'watch'`), `detail.shown` item ids in their stored order. The backend chooses the five; the frontend never re-ranks. | `text` = `title`; `when` = `THIS WK` when due within the week, else `DEC 10`; `due_date` as stored | empty list; `when`, `due_date` `null` |
| `brief.watch_list.meta` | the items | `3 ITEMS` | `0 ITEMS` |
| `articles` | `risk_snapshot.manifest.selected` joined to `article` on (`url`, `content_sha256`), with `risk_snapshot.article_scores` by `id`. Only articles a question cited (weight above 0), heaviest first. | `title` from the manifest; `source` = `article.publisher`; `date` = `page_published_at`, else `published_at`, as `NOV 26`; `categories` = the ledgers of the questions that cited it (`F` friction, `O` order, `I` information, `E` edge); `impact` = weight ÷ 100 | empty list; `date`, `source` `null` |
| `category_order` | constant `CATEGORIES` | | never |
| `key_inputs` | every entry of `manifest.scoring.indicators`, in category then registry order; `manifest.indicators` for its source and `as_of`; `indicators.json` for names | `name` = registry name; `value` by unit (`%…` → `29.7%`, `z-score` → `-0.53`, others one decimal at most); `vintage` = source code + period (`WGI 2025`), or + days from `as_of` to the week for monthly series (`IMF 16D`) | empty list |
| `key_inputs[].trend` | `indicator_series`: the value the previous `as_of` gave for the same indicator | up, down, or flat when equal | `flat` when there is no earlier `as_of` |
| `pulse.state` | `score_12m` | `stateOf` → low, medium, high | never |
| `pulse.state_bands` | constants beside `stateOf` | | never |
| `pulse.composition[c].level` | ledger score | ÷ 25 | `null` |
| `pulse.composition[c].data_level` | `manifest.scoring.ledgers[c].data` | ÷ 25 | `null` |
| `pulse.composition[c].news_delta` | | `level − data_level` | `null` when either is |
| `pulse.composition[c].checklist_answered`, `.checklist_total` | `manifest.scoring.news_scores[c].n_answered`, `.n_questions` | | `null` |
| `pulse.evidence` | `risk_snapshot.article_scores` | `passed` = articles a question cited (weight above 0); `total` = articles the scorer read | 0 of 0 |
| `pulse.vintages` | `key_inputs` | the first three distinct vintages, joined with ` // ` | `null` |

## What the database does not hold

| Contract field | Treatment |
|---|---|
| `header.title`, `header.repo_url`, `brief.generated`, `pulse.state_bands`, `category_order` | constants |
| `bottom.live_news` | a constant channel list; the `live_tv_channel` table is gone |
| `selected` | derived: the rank 1 country |
| `BriefSection.meta` | written from the values named above; it is a display field with no column of its own |
| a current-state text in `country_outlook` | there is none; `bullet_summary` is the current state |
| World mean, rank, bands, changes | computed from `risk_snapshot` |

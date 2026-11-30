# Decisions

One line per decision: the date, the decision, and the evidence it rested on. The bracket at the end says where the full record is: `c` is a commit on this branch, and a file name is a document kept at the git tag `v2-research-archive` (`git show v2-research-archive:docs/<file>`). Where no measurement was recorded, the line says so. Lines whose date was not recorded come last in their group, marked "date not recorded".

## Retrieval and gate

- 2026-09-22: retrieval asks six theme queries per country (friction, order, security, information, edge, broad), ten results each over 30 days, instead of the country's name alone; evidence not recorded beyond the reasoning that a name query returns mostly sport, travel and culture. [c f9ce20e]
- 2026-09-22: an article's identity is the resolved publisher link, not the Google News wrapper; the same story arrives under several wrappers and could take three of twenty slots. [c f9ce20e]
- 2026-09-22: a query name is overridden only where measured (ten per theme over 30 days), and the name searched is stored per country as `country.query_name`: Hong Kong retrieved 1 article as "Hong Kong SAR, China" and 60 as "Hong Kong"; UAE 41 → 59 (×1.44); Czech Republic 31 → 44 (×1.42). [deferred.md §3; c f9ce20e]
- 2026-09-22: GB and US keep their formal names: "Britain" and "America" retrieve ×1.15 and ×1.09, under the 1.25 bar, and "America" also matches Latin America. [deferred.md §3]
- 2026-09-27: the owner's blind labels define a correct gate verdict, and which model agrees with which is not the question; the three candidate models agreed with each other on 69–75% of articles but with the labels on 7 of 30 at best. [deferred.md §4]
- 2026-09-27: a binary gate was given a pass line before any held-out article was scored (24 of 30 and 90% recall) and failed it (best cell 23 of 30); nothing was adopted and the line was not loosened. [deferred.md §15; c 73445f7, 42378dd]
- 2026-09-27: the gate asks who acted, and on whom, rather than what an article is about, because topic questions made the model match keywords ("press freedom" or "military" next to the country's name); the test was derived by reading all 60 labelled articles, 14 of which are the prompt's worked examples; it is answered as eight exclusions and five tests, with the label computed in code; 39 of 46 non-example articles agreed (85%), recall 33 of 34, 0 of 60 labels flipped over three passes. [deferred.md §17; c 0bb8a47, 0470721]
- 2026-09-27: the gate reads the title, outlet and first 1,500 characters of the body; on the held-out thirty `gpt-4o-mini` in body mode was the cheapest cell with recall 20 of 22, and from then on only the prompt changed. [deferred.md §15]
- 2026-09-27: E8 and T1 were reworded (people outside the country, bills introduced); 40 of 46 agreed (87%), recall 33 of 34, 0 flips. [scorer-measurement.md 1b]
- 2026-09-27: the spillover test reads a per-country exposure card from the CIA World Factbook; the failed binary gate's misses included spillover the definition did not reach (h23, h30, b27, b30). [deferred.md §15, §18; c 29b0e3d]
- 2026-09-27: high-impact events (coup, attack on the territory, default, killing of a candidate or official) take the first slots again; on the test set the flag fired once, in Kuwait. [deferred.md §16]
- Date not recorded: retrieval only fetches and the gate alone decides what is scored; a keyword heuristic deciding what the model may read was the failure being removed. Evidence not recorded beyond that.
- Date not recorded: depth stays at ten results per theme; a claim that depth 100 adds almost nothing on thin themes at five times the gate's cost could not be reproduced, so it stands as a claim, not a measurement.
- Date not recorded: Crawlbase's render waits were cut from 2,000 ms to 1,000 ms for the page and 300 ms for AJAX, with shorter connect and read timeouts and a cached robots.txt, as a speed fix; not measured.

## Selection and digests

- 2026-09-22: the scorer reads a digest of every selected article and the full text of only the first three; evidence not recorded beyond cost (twenty full bodies were judged unaffordable). [c 2fa10e9]
- 2026-09-25: the digest says what each body is (`full`, `partial`, `not_article`), chosen over a phrase list for walls because it works in any language. [deferred.md §17; c 37dd309]
- 2026-09-27: one story, one article: a model groups relevant articles by story before selection; with a list-of-clusters schema the model left 1 to 5 ids out in all five test countries, so every id became a required key. [scorer-measurement.md 1a]
- 2026-11-08: the story check runs again after selection on titles and gate sentences, up to three rounds; a headline-only article's sentence read "Kuwait's federal cabinet" for a Pakistani story, and after the change zero multi-article stories reached the scorer in all six test payloads. [scorer-checklist.md §28 Fix 1, §29]
- 2026-11-08: no headline-only article reaches the scorer: it is dropped and its slot refilled, repeating until the set is stable; the old rules sent 3 to 7 per country, the new ones 0. [scorer-checklist.md §28 Fix 2, §29]
- 2026-11-08: at most two spillover (T5) articles are selected, behind all others in their ledger; in a read of 1,200 citations T5 articles went uncited 76% of the time, and four of Kuwait's twenty slots had gone to other countries' statistics that no question cited. [scorer-checklist.md §28 Fix 6]
- 2026-11-08: nothing tops up from ineligible articles, so three of six test payloads went short of twenty; the shortfall is recorded. [scorer-checklist.md §29]
- 2026-11-09: digests are cached under a cache version that hashes the model as well as the prompt, so a model change never reads an old digest; a rebuild of an older week reads that week's cache version and falls back to its prompt version.
- 2026-11-28: a body under 500 characters is headline-only whatever the digest says; a 193-character page of headline, standfirst and "Previous Article Next Article" had been called `full`; on 2026-11-29 the floor fired 5 times across the test set, and the settle step counts each override. [deferred.md §17; model-switch-luna.md Part 3.4]
- 2026-11-29: the story check stays as it is on `gpt-6-luna`: 3 of 98 pairs it merged and `gpt-4o-mini` did not were different events (3.1%, line 10%), though 90 of the 98 were Taiwan's. [model-switch-luna.md 7a 2b]
- 2026-11-29: a country under 15 selected articles fetches results 11–20 per theme and gates only the new ones, stamped as `thin_pool_min` in the census (the owner chose "selected" over "eligible" as the trigger); replayed on Taiwan's 2026-11-29 week it went from 10 to 20. [model-switch-luna.md 7a 2b]
- 2026-11-29: the story check's prompt gets its own version stamp in the census; a change to it had moved nothing a week records. [model-switch-luna.md 7a]
- Date not recorded: selection never selects fewer articles when more are eligible; an earlier version did, and a test now holds the rule.

## Masking

- 2026-11-08: the scorer reads an anonymous payload, the same standard for a live week and any later backtest, so hindsight about a named country cannot leak and reputation is no shortcut; the prompt calls it "the country", and only the scorer's input is masked (retrieval, the gate, the story check, selection, the database and the frontend keep real names); the masked − named median score was within 1 point for all six test countries (US 0, PT −1, KW +1, HK 0, TW −1, RU −1). [scorer-checklist.md §28 Fix 8, §30]
- 2026-11-08: digests and full texts are rewritten in role language and the gazetteer checks in code that the rewrite held; a leaking text is regenerated once naming the terms, then redacted by code, and only clean text is cached; a payload-level tripwire refuses to send a surviving term; zero terms reached the scorer in any test payload. [scorer-checklist.md §28 Fix 8, §30]
- 2026-11-08: a rival's name is written as another country; Beijing, Chinese and PLA in Taiwan's own term list had written "[the country]" where "[another country]" belonged. [scorer-checklist.md §29; c 3451310]
- 2026-11-28: publishers leave the masked scorer and outlook payloads (they stay in the database and the frontend); the identifiability probe named Hong Kong from "South China Morning Post", and "Kuwait" appeared in Kuwait's payload only as a publisher, 12 times; on `gpt-6-luna` removing them changed no identifiability verdict. The census stamps `masked_publishers`, so a week sent with publishers can still be rebuilt. [model-switch-luna.md 2e, Part 3.3]
- 2026-11-29: masking stays although `gpt-6-luna` names all six test payloads at 0.99 from content alone; named against masked twins, `score_12m` differed by at most 1 point, with four ledgers more than 5 apart. [model-switch-luna.md 2e, 7a 2a]
- Date not recorded: the outlook's masked payloads are checked with the identifiability probe written for the scorer's, one definition, so both measurements ask the same question.

## Scorer and vote

- 2026-09-22: a "three-door" event test (capacity, cost, knowability) was written into the scoring prompt as a reconstruction, not a recovered definition, and removed on 2026-11-06 with the number it fed; never measured. [three-door-test.md]
- 2026-09-22: round numbers were measured across 48 countries: composites were multiples of 5 8% of the time, ledgers 27–88%, against 20% by chance. [series-integrity.md §3]
- 2026-09-27: the scorer stopped at the first measurement: asked for one 0–100 number, ten calls on one frozen Kuwait payload gave 47 six times, 54 three times and 48 once (SD 3.33), and 55% of scores sat within 2 of a prompt band edge; Kuwait's 58 → 54 between two runs had been scorer noise. [scorer-measurement.md M1, M2; deferred.md §10]
- 2026-11-06: the model is never asked for a number: it answers 16 questions at 0–4 and code does the arithmetic; the worst repeat SD fell from 3.33 to 1.58, and to 0.55 by the end of the day. [scorer-checklist.md 5b, §26]
- 2026-11-06: `score_3m` moves only by dated events (±3 each, ±9 cap); before, `score_12m − score_3m` was 2 in 60 of 60 calls whatever the payload said. [scorer-measurement.md M4; scorer-checklist.md 5b]
- 2026-11-06: evidence is article ids only, since an indicator cited by the model would be counted twice; indicator citations fell from 284 in 60 calls to 0 in 144 once the economic data left the scorer's payload. [scorer-checklist.md 5b, 5c; deferred.md §20]
- 2026-11-06: Rule A: a null question takes its ledger's data score, so silence reads as "what the data says"; the model answers 0 with no evidence on 6 to 12 questions a call, which the validator nulls and Rule A makes harmless. [scorer-checklist.md 5c; deferred.md §24]
- 2026-11-06: an event's date must be written in its article; the model gave the US midterms 2026-11-01 (held 11-03) and Taiwan's elections first-of-month dates that varied between calls. [scorer-checklist.md 5b M4, 5c]
- 2026-11-06: routine deadlines are dropped in code by 15 patterns; the prompt's instruction was ignored 15 of 15 times for one tax deadline, the only thing moving `score_3m`. [scorer-checklist.md §25]
- 2026-11-06: O5 got one geographic test per level ("near" against "on" the territory); Kuwait's repeat SD fell from 1.09 to 0.55. [scorer-checklist.md §24, §26]
- 2026-11-06: carry-forward takes a null question's last original level from 8 snapshots within 70 days on the same questions; evidence not recorded beyond the principle that a quiet week is not a good week. [deferred.md §21]
- 2026-11-08: seven instructions the model ignored moved into code (second story check, headline-only drop, quotes, evidence before level, the run date and retrieval window at the top of the payload, the spillover cap, the vote); `prompt_version` 982172f0 → 77c78687 with the questions unchanged, so carry-forward continued. [scorer-checklist.md §28]
- 2026-11-08: every answer quotes its evidence, checked as an exact substring after normalising; 47 of 1,918 levels were nulled (2.5%), all near-misses, so the fallback (90% of the words in order), set in advance to switch on only if 15–30% were nulled by near-misses, stayed off. [scorer-checklist.md §30]
- 2026-11-08: the schema puts evidence and quote before the level; no-evidence nulls fell from 5.6 to 2.6 a call on the old payloads and to 0.07 on the new. [scorer-checklist.md §30]
- 2026-11-08: the vote: three calls, the median if unanimous, else plurality over five, a tie extending to seven and a tie that survives seven taking the upper middle; the old median of three took the lower middle and read [0, 1, null] as 0; 40 of 66 merges extended and the worst masked SD was 0.71. [scorer-checklist.md §30]
- 2026-11-08: the six masked test payloads and their first merges were frozen as the benchmark, before any model comparison, so a later prompt change could not move the reference. [scorer-checklist.md §28]
- Date not recorded: the sanctions badge is observation only, recorded beside an untouched score, and the prompt says so; it had overwritten the model's score with 1.0, which made Russia's rating a constant carrying no information.
- Date not recorded: `replay` projects its cost at 4.2 scorer calls per merge, the vote's measured mean on the six test payloads.

## Data half

- 2026-09-22: every value carries the date it became knowable, through one function; the fetch date had made two-year-old figures read as fresh. [c fe46659]
- 2026-09-22: RSF press freedom and PISA are built by hand from the sources with their citations and checked against the sources' printed figures; neither publishes a feed. [c 0a5b4d2]
- 2026-09-22: each roster country's monetary regime and monetary sovereignty were reviewed against the IMF AREAER categories.
- 2026-09-25: an as-of date is never later than the day the value was first held; a 2025 WDI figure was estimated at July 2027 while in hand in September 2026. [c 455650a]
- 2026-11-06: ranking indicators as percentiles across the roster was dropped: it put Portugal above Taiwan and Hong Kong on unemployment and growth, and small gaps in a tight distribution became large score gaps; fixed scales took its place, the shape series (unemployment, Gini, growth) stopped scoring, four WGI series were added (two of them to friction, which now expects six indicators), and the order became RU 59 > KW 40 > US 28 > HK 26 > PT 19 > TW 18. [scorer-checklist.md 5b, 5c]
- 2026-11-06: the scales' ends were set by hand, not fitted, and not adjusted to pass the check; widening an end is a new `prompt_version`. [deferred.md §23]
- 2026-11-06: the economic data left the scorer's payload, because the model cited the numbers as evidence for the questions they answer, counting them twice; calls went from 10.9k to 8.7k input tokens, and the block stays in the manifest and census. [scorer-checklist.md 5c]
- 2026-11-28: a series may have an age limit, five years for interest payments; Russia's 2020 value had scored near zero risk, and its friction data half moved from 44.9 to 59.4; Egypt (2015) and Indonesia (2009) also drop, while China and Peru (2021) stay. [model-switch-luna.md Part 3.7]
- 2026-11-29: a value its source dates after the run date is dropped as not yet published; no stored indicator changed (0 of 335). [testing.md defect 1; c 47a50e4]
- Date not recorded: Russia stays on the roster although MSCI removed it from emerging markets in March 2022, for its weight in energy and commodity markets and its volume of risk news.
- Date not recorded: the `information` ledger gained SPI (a free World Bank series) and the curated RSF index because it was the thinnest ledger, and a one-indicator ledger cannot disagree with itself.
- Date not recorded: the IMF refresh reads the IMF Data API (SDMX 2.1, api.imf.org) because the legacy IFS host (dataservices.imf.org) was retired, and its values moved into `indicator_series`.
- Date not recorded: IMF GDP and unemployment are left out of the sub-annual refresh: the quarterly GDP cube has no pre-computed year-on-year change and patchy emerging-market coverage, and the national-accounts cube has 14 dimensions.
- Date not recorded: a World Bank panel missing a column the indicator registry expects is rebuilt; a series added to the registry after the panel was written had otherwise never been fetched, and resolved to nothing while the registry said it was expected.
- 2026-11-30: the weekly run rebuilds a World Bank panel fetched more than 90 days ago, or with no recorded fetch date, and the census lists each series' period and fetch date; a complete panel had never been fetched again, so Portugal's political stability and rule of law stayed on WGI 2024 beside four WGI series on 2025, and its rebuild brought all six to 2025. Every panel had no recorded date, so all 48 rebuild once in the first production week. [deferred.md §2, closed]
- Date not recorded: `edge` is a stress reading like the other three ledgers (0 is the most vitality) and is never in the composite; evidence not recorded.

## Outlook and watch list

- 2026-11-09: the outlook is a second instrument beside the scorer, versioned apart, one call per country a week, with ranges and band probabilities at 4 and 12 weeks; the frontend's country screen showed blocks nothing produced. [outlook-and-watchlist.md §2]
- 2026-11-09: the outlook payload is masked and checked like the scorer's; 0 leaks over the first 15 country-weeks. [outlook-and-watchlist.md §2, §8]
- 2026-11-09: calendar watch items are resolved by the feed's actual figure, not by the model; US had counted 53 unaddressed speeches as violations. [c e499e48]
- 2026-11-28: calendar items are scaled by the feed's impact (High 1.0, Medium 0.6, other 0.3) and capped at 0.5 without a question; the US top five had held four Fed speakers on nearness alone. [deferred.md §25; model-switch-luna.md Part 3.2]
- 2026-11-28: every roster country joined the economic calendar's country list beside the original G20, since one FMP call returns every country and the cost is only ranking tokens; FMP's "UK" was mapped to GB, which until then had matched nothing. [`backend/measurements/step6/calendar_coverage.json` at the tag]
- 2026-11-29: calendar items take a question code from their event name (F2 inflation, F3 policy rate, F6 fiscal, O2 elections; first whole-word match) and High is never capped; US CPI reached the top five at 0.73, at the cost of four versions of one release filling it; outlook prompt version cd2eab6c → c2118e28. [model-switch-luna.md 7a 3a]
- 2026-11-29: Low-impact calendar rows are stored and reach only the outlook's calendar block, for countries with no High or Medium row, unranked; the watch list and the frontend's calendar pane stay High and Medium; 18 roster countries have only Low rows. [model-switch-luna.md 7a 3e, Part 3.6]
- 2026-11-29: a published watch title is the item's own text with the country named, not the cited article's headline (the owner's call); on the one open item it would have changed, the headline was not the event ("Public hearing on proposed tariffs" would have become a Korean tariff headline); the headline is kept in the item's source, the masked text is kept as `watch_item.title_masked` and is what the outlook reads back, and a published title is never sent to a model; no published title carries a placeholder. [model-switch-luna.md 7a 3b; c ed0fd8b]
- Date not recorded: the outlook's validator is its own, apart from the scorer's, whose contract (quotes, headline-only evidence, routine deadlines) does not apply to a forecast.

## Forecast ledger

- 2026-11-09: a forecast is graded against the first snapshot 28 or 84 days on; up to 7 days late is a grade, 8–45 days late is a `-late` plumbing row kept out of everything downstream; the first such rows missed because the prompt had changed in between, not the world. [outlook-and-watchlist.md §4, §8]
- 2026-11-09: the calibration memo is written from the grades by a template, not a model, from production grades only; evidence not recorded. [outlook-and-watchlist.md §5]
- 2026-11-28: a forecast realized by a different scorer is graded `-instrument`, excluded like `-late`, and listed with the offset measured by re-scoring the forecast's own week under the new scorer; 35 pending horizons crossed the switch. [model-switch-luna.md Part 4]
- 2026-11-29: the noise floor is graded at max(measured, 1 point), and the measured value is reported as measured, not tuned; scores are integers, and `gpt-6-luna` measured 0, which made "flat" reachable only by an exact repeat; none of the 10 stored grades changed. [model-switch-luna.md 7a 3c]
- Date not recorded: the noise floor is read only from the repeat rows of the scorer in force, so a model switch never grades on the old model's spread.

## Models

- 2026-09-27: the gate's model stayed `gpt-4o-mini`; the rule picked another model on nine contested rows, but no model met the labels' bar. [deferred.md §4]
- 2026-11-09: each role has one spec carrying its model and request parameters; a parameter is dropped only where the API refused it (`temperature` above effort `none`, HTTP 400, found by calling it). [gpt-6-luna-evaluation.md §1; c 81942b0]
- 2026-11-09: `gpt-6-luna` was measured and not adopted: at effort `none` the scorer's worst repeat SD was 1.095 against 1.0; at `low` the gate failed recall and flips. [gpt-6-luna-evaluation.md §2]
- 2026-11-09: a weekly canary re-scores one frozen Kuwait payload; `gpt-6-luna` has no dated snapshot (checked on the model page) and the API reports no system fingerprint. [gpt-6-luna-evaluation.md §1, §5]
- 2026-11-10: a candidate prompt tells the model to write event dates as YYYY-MM-DD and the schema enforces it; `gpt-6-luna` had lost every event in 92 of 145 calls by writing "January 1, 2027"; after, 0 of 150 unparseable. [gpt-6-luna-evaluation.md §4, §7; c 630353b]
- 2026-11-28: every role moved to `gpt-6-luna` because `gpt-4o` and `gpt-4o-mini` retire on 2027-01-14; the comparison was a record, not a gate; the date candidate was promoted with it so the series took one step, `prompt_version` 77c78687 → f51cb7e7. [model-switch-luna.md; c f08d4c3]
- 2026-11-28: every model id, effort and output cap lives in one block (`llm/models.py`); production had built its spec from the model name while the stamps read the configured spec, and of four call sites carrying the model string, one had drifted to the undated alias, which made scores from two models indistinguishable. [model-switch-luna.md Part 1; c f08d4c3]
- 2026-11-28: the scorer and outlook run at effort `low`, every other role at `none`; at `low` the scorer's worst SD was 0.548, face validity held and 7.3% of levels failed the quote rule; the gate at `none` agreed on 38 of 46 with recall 31 of 34. [model-switch-luna.md 2a, 2b]
- 2026-11-28: the canary's reference was re-frozen under the new prompt from five merges, all of which scored Kuwait 40; its tolerance is the worst `score_12m` SD over five masked merges, rounded up (0.71 on `gpt-4o`, so 1 point). [model-switch-luna.md 2a; c 7e6a2be]
- 2026-11-28: every outlook row's manifest records the request parameters as sent and what the API said it answered as (`response_model`, `system_fingerprint`), since the model has no dated snapshot.
- 2026-11-29: the cost of a 48-country week fell from about $13.5 on `gpt-4o` to about $2.1 on `gpt-6-luna`. [model-switch-luna.md Part 5]

## Database and operations

- 2026-09-22: every command prints the database it resolved, and every ledger row stores the machine, database host and database name; two Neon projects with confusable names cost a day. [c 11ff3e0 for today's form]
- 2026-09-22: one run date is read once per run; a 48-country pass split 34/14 across midnight UTC, and because the census and the snapshot read the clock separately they disagreed by one country, leaving a score with no census to join. [c 4b8360b]
- 2026-09-22: the schema is code, built by one `bootstrap` that refuses a table in the wrong shape; a fresh database died on `relation "indicator" does not exist` while the DDL lived in a README and in constants. [deferred.md §8; c 69fdc51, bb84526]
- 2026-09-22: a stamp on a stored row can never be rewritten, and a conflicting write is refused; the project's previous version lost track of which weeks a change affected after a commit restamped `git_sha`. [series-integrity.md §1]
- 2026-09-22: integers are stored as computed, nothing is compressed at write, a missing value is never written as zero, and the census travels inside the snapshot (it had been a table of its own that nothing joined to); design intent, evidence not recorded. [series-integrity.md §4]
- 2026-09-22: one `.env` loader and one project-root resolver; there had been eight loaders in three styles across six modules and three resolvers that could disagree, so a panel's writer and reader could resolve different paths; a missing key now stops the command at launch, naming every missing key, where it had surfaced 57 times inside the per-country error handler of a run that exited as if successful. [c 0c3389e]
- 2026-09-25: the run's ledger row opens as `running` before any work; the 2026-09-23 run left nine country error rows and no sign the run never finished. [c b634046]
- 2026-09-25: four legacy tables were dumped and dropped, and 2,489 unreachable relevance rows deleted. [deferred.md §13, §14]
- 2026-11-09: the exact scorer input (`risk_snapshot.scorer_input_sha256`, the bytes in `llm_artifact`), its request parameters (`scoring_params`), the prompt text, every raw call and the pool's body hashes are stored, so a week can be replayed byte for byte after its model is retired; rows written before can be rebuilt but not proven byte for byte; all ten November rows rebuilt and matched their stamps; about 65 KB a country-week. [gpt-6-luna-evaluation.md §5; c 8ff8760]
- 2026-11-09: the census stamps what a replay needs beyond the model ids: each role's request parameters (every role's as sent, from 2026-11-28), the digest cache versions, the structural facts' hash and the client libraries' versions.
- 2026-11-28: a country already scored on the run date is skipped before anything is fetched or paid for; the stamp check had refused it only after the scorer was paid, so a re-run paid for every country and then refused every one. [c 4d599d2]
- 2026-11-28: the payload writes its coverage blocks in sorted key order, and the manifest keeps each selected title as the run read it, because the masked digest's cache key hashes the title and a later fetch can rewrite the article row; a rebuild from parts went from 0 of 5 to 5 of 5 byte-identical, and a Taiwan rebuild of 2026-11-09 had missed without the title. [model-switch-luna.md 2f, Part 6; c 285076f, 7e6a2be]
- 2026-11-29: `run_ledger` keeps every attempt (`started_at` is in the key) and readers take the latest; a same-day retry had overwritten the failure it retried. [model-switch-luna.md 7a 3d]
- 2026-11-29: 1,511 orphan articles from before October were deleted after a backup; the audit had counted the empty hash of body-less articles as a reference, so 727 of them had never been counted as orphans. Old cache versions were kept as the record of what those models said. [model-switch-luna.md 7a 3f; deferred.md §26]
- 2026-11-29: the weekly run stops between countries at $10 of metered spend, about five weeks of normal spend, checked before each country's paid work so what was scored stays scored; the meter had never been checked. [testing.md defect 5; c 9c4e214]
- 2026-11-29: the run is triggered daily and decides from the database whether the week is due; nothing ran for 19 days in November. [production.md; model-switch-luna.md Part 0; c 0c78a89]
- 2026-11-29: a missed week (no snapshot newer than 8 days) or an unscored country writes an `alert` ledger row, prints `ALERT:` and exits 1. [c 0c78a89]
- 2026-11-29: production got its own Neon project and starts clean, with a SELECT-only role for the frontend proved to refuse INSERT, UPDATE, DELETE and CREATE. [production.md; c a6462e9]
- Date not recorded: twelve tables, one key per kind of fact. `country_outlook` is its own table rather than columns on `risk_snapshot`, because a snapshot is an observation never graded while an outlook is a claim graded against later snapshots; `watch_item` is its own table because its rows outlive the run that wrote them; the grades of both go in `snapshot_diagnostic` under their own kinds.
- Date not recorded: `indicator`, `yearly_value` and `recent_indicator` (one fact keyed three ways and joined by display name) became `indicator_series`, keyed by the source's own code with its vintage; `risk_snapshot_article` became `risk_snapshot.top_articles`; `payload_census` became the snapshot's manifest.
- Date not recorded: the `article` table holds only facts true whatever run read it; stored there, a Greenland story "belonged" to Denmark when the US run read it, and a week that read a headline overwrote the status of a week that read the body.
- Date not recorded: `market_price` holds live quotes and the quarter and year-start reference closes in one table keyed by symbol and timestamp, with a role; the references had their own table keyed by symbol alone, which could hold one row per symbol.
- Date not recorded: JSONB parameters encode dates as strings; the first week-one run lost every country it reached to the database driver's default encoder raising on a date, after the model had been paid.
- Date not recorded: the quality report compares each country with its own history, not a fixed floor: Taiwan resolving no indicators is normal for Taiwan, while Portugal going from twenty to twelve is a source break.
- Date not recorded: a schema violation in the scorer's answer is flagged on a first run too, since it is a defect in the answer, not a change; Hong Kong's first week printed "NO FLAGS" with ten articles unscored.
- Date not recorded: the audit opens every connection read-only, so the server refuses a write; it had been guarded by an `assert`, which `python -O` skips.
- Date not recorded: the prices loop tries each daily reference refresh at most 3 times per US Eastern day, rather than marking the day done even on total failure, which had cost a day of quarter and year-to-date figures on one transient error.
- Date not recorded: whether the day's price references and yields were refreshed is read from the database each time, not remembered by the process, so a restart cannot lose it.

## Testing

- 2026-11-29: tests are written from the consumer's side; every bad defect so far had passed a test that asserted what the producer did. [testing.md]
- 2026-11-29: the suite refuses sockets, Postgres and model clients and never loads `backend/.env`; fixtures come from stored data. [c 22b821f]
- 2026-11-29: a defect gets a failing test first, then its fix in its own commit, after a dry run over stored rows; six defects, no stored row changed. [testing.md]
- 2026-11-29: every guard is broken on purpose to prove a test fails; 62 of 68 were caught on the first run and 68 of 68 after (85 mutations today, all caught). [testing.md Part 3; c a0b4bea]
- 2026-11-29: the suite runs on every push and pull request; the first run passed 623 cases in 5.09 s. [c 9ceea3d]
- 2026-11-29: a behaviour freeze pins 479 values (versions, prompt bytes, cache keys, arithmetic on stored calls, payloads, DDL, the CLI) before the cleanup; re-recording needs a key prefix and a reason. [c 8ba6322]

## The 10 lessons that shaped the design

**1. Never ask the model for a number.** Asked for one 0–100 rating, the scorer picked from a short menu of band edges and switched picks between calls on identical input. Asked sixteen narrow questions with evidence, and with code doing the arithmetic, the same model became repeatable to within a point.

**2. An instruction the model ignores becomes code.** "Do not list routine deadlines" was ignored 15 times in 15. "Null is expected" did not stop it answering 0 with nothing behind it. Dates, quotes, deadlines, headline-only evidence and the spillover cap are all enforced by the validator or selection now, and the prompt keeps saying the same thing.

**3. The median of a coin flip is still a coin.** When Kuwait's O5 split 8 to 7 between two levels on the same articles, more calls did not help; rewording the level descriptions did. Fix the question before adding calls.

**4. Freeze the input first, measure the scorer second.** Every scorer measurement ran on frozen payloads, so a change in the answer was the scorer and not the week. The six masked payloads frozen before any model comparison are still the benchmark.

**5. Write the pass line before the result, and stop at the first line that fails.** The binary gate failed its pre-registered line and was not adopted; the first scorer measurement stopped at its first decision. Loosening a line after seeing the result turns a measurement into a story.

**6. Labels define correct, and the screen must not leak them.** The owner's hand labels decided what the gate should do; models agreeing with each other did not. Examples shown in the prompt are scored apart from the articles that decide. In a measuring session, counts go on screen and verdicts go in files, so a later blind check stays blind.

**7. A ranking is not a risk scale.** Ranking indicators against a roster that is half emerging markets made Portugal look riskier than Taiwan on unemployment. A fixed scale per indicator means a country's score does not move when another country's data does.

**8. Test from the consumer's side, and trust code over prose.** Rows nothing read, a cache nothing called and a meter nothing checked all passed tests that asserted what the producer did. The schema documented in a README was wrong on the first fresh database. The code is the record.

**9. Absence is absence.** A missing value is left out and named, never written as zero, because a zero reads as reassurance. Nothing is compressed at write: a question you cannot answer later because a row was trimmed costs more than storage.

**10. A model with no dated snapshot needs stamps and a canary.** `gpt-6-luna` can change under the same name, so every row records the model, its parameters and what the API said it answered as, and a weekly canary re-scores a frozen payload to show drift.

## Where the full record is

The git tag `v2-research-archive` holds everything this cleanup removed: the measurement modules (`step5e`, `step6`, `step7a`, the gate bake-offs and blind-label tools, `scorer_measure` and others), the measurement outputs under `backend/measurements/`, the experiment write-ups (`scorer-measurement.md`, `scorer-checklist.md`, `gpt-6-luna-evaluation.md`, `model-switch-luna.md`, `outlook-and-watchlist.md`, `series-integrity.md`, `three-door-test.md`, `roster-run.md`, `production.md` and the full `deferred.md` and `testing.md`), and the blind-label pages and keys. Read any of it with `git show v2-research-archive:<path>`, or check the tag out in a separate worktree.

## This cleanup (step 7d, 2026-11-29)

- 2026-11-29: everything deleted in this cleanup stays reachable at the git tag `v2-research-archive`, already pushed.
- 2026-11-29: one database, reached through `DATABASE_URL`, replaces the dev/prod switch; the dev database is retired after a final backup (the `dev-final` CSVs in `backend/data/backups/`), and production starts clean with nothing copied from dev. Every database command prints the host and database first; `replay` and the benchmark run restricted (no production table, only their own diagnostic kinds); `audit`, `week-report` and `readonly-role` are commands. [c 11ff3e0]
- 2026-11-29: the 14 measurement modules and the 35 MB `backend/measurements/` folder are replaced by one `benchmark` command, which re-measures a model on the six frozen payloads and the 60 labelled articles, caps its cost and never touches the database; its 1.5 MB of fixtures live under `backend/benchmark/`. [c e5f8614]
- 2026-11-29: `backend/requirements.txt` lists only the 20 direct dependencies (119 lines before), `backend/constraints.txt` pins what they pull in to the versions the stored data was produced with, and `.python-version` pins Python. [c b0fd890]
- 2026-11-29: eight stored values that only repeated a value kept beside them in the same write are no longer written, after checking that nothing in the backend or the frontend read them: in `risk_snapshot.manifest`, `per_ledger_articles`, `payload_tokens`, `census.versions.payload_tokens` and `census.articles.rejected`; `{"superseded_by": …}` in `watch_item.resolution_evidence` (now NULL for a superseded item); `line` in the `canary` diagnostic; `detail.watch` in the `outlook` ledger row; and `sha256` in the `scorer_input` artifact. [c ace9f0d]
- 2026-11-29: `article.harvested_at` stays although the code never writes it: 2,393 of 3,550 article rows in the pre-step-7a backup (972 of 3,149 in `dev-final`) carry a harvest time earlier than `created_at`, so in stored data it is not a copy. [c ace9f0d]
- 2026-11-29: modules are renamed and split so each name says the job it does (fifteen renames; the instrument, the model table, the client, the gate, the outlook and the forecast ledger split by job; every prompt a file under `llm/prompts/`), with every function body unchanged; `run_etl` reads as a list of stages. [c 51984c3, 959055e, 9fe359b, e6dd181, 3d01153]
- 2026-11-29: the audit's code reader keeps every earlier layout of the version constants (`llm/constants.py`, then `llm/models.py`, `llm/instrument.py` and the outlook's instrument; `util/constants.py` before its split), so it can still read the versions at any stamped commit. [c 959055e, 3d01153]
- 2026-11-29: the backend no longer stores the frontend's read-only login; `readonly-role create` prints it once (for a new role, or with `--rotate`), and `prove` and `outlook` act as the role through the owner connection (`SET LOCAL ROLE`, granted `WITH SET TRUE`) in a transaction that is always rolled back. [c ac8f164]
- 2026-11-29: one logging setup, `util/log.configure()`, called once by `main.py` and nowhere else, since an import-time `basicConfig` in the prices loop had put a `[prices]` prefix on every module's lines: one handler on stdout, bare `%(message)s` at INFO, so logger lines read like the prints among them and `week-report`'s parsing is unchanged; httpx, httpcore, openai, urllib3, requests, the LangChain loggers and trafilatura's helpers are held at WARNING or above, so request URLs and keys never reach the run log, and a formatter blanks any `apikey=`/`token=` value or URL password that does; `run` stamps its start and end in UTC. [c 3b6561c]
- 2026-11-29: the dict shapes that cross folders are `TypedDict`s in `util/shapes.py` (a plain dict at runtime, so nothing stored or sent changes), and `test_shapes.py` holds them against the wiring run and the stored payloads, calls and merges. [c 3b6561c]
- 2026-11-29: two tests refereed the refactor: the behaviour freeze (about 480 values the code computes, stores and sends) and the wiring test (a whole offline run, every database write, model call and log line in order); a change meant to alter nothing had to leave both unchanged. [c 8ba6322, e6dd181]
- 2026-11-29: every product file follows one template: a short module docstring, Google-style docstrings and full type hints on all 724 functions, comments that say why with the history moved into this file, explicit raises in place of data asserts, and the module logger in place of progress prints. [c e1c5dcc]
- 2026-11-29: a run that scores part of the roster keeps the alerts already stored for its date; a one-country re-run had replaced all 48 countries' feed with one country's articles (found by reading the code; no stored week was affected: production had no rows)
- FIRST PRODUCTION WEEK: (placeholder for the orchestrator: the date, the countries scored, the cost and anything the week showed.)

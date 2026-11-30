# Deferred

Open items only: things known to be wrong, thin or due, deliberately not acted on yet. Each says what it is, why it matters and what would close it. When an item closes, delete it and add a line to [decisions.md](decisions.md).




## 4. Taiwan resolves almost nothing

Taiwan is not a World Bank member and is absent from the World Bank API, IMF SDMX and most OWID series, so it scores on RSF (75.44) and PISA (533.21) and little else: `information` and `edge` are its only well-fed ledgers, the opposite of most countries. The census shows the gaps every week, and the alarm fires only on change, so this does not flag.

*Closes when:* national sources fill it: DGBAS for national accounts, prices and unemployment; the Ministry of Finance for fiscal data and interest payments; the central bank for rates and reserves. WGI has no Taiwan equivalent. *Also check:* whether any other country resolves under about half the registry.

## 5. GB and US retrieve more `information` coverage under their colloquial names

Measured 2026-09-22: "Britain" retrieves ×1.15 the articles of "United Kingdom" and "America" ×1.09 of "United States", under the 1.25 bar for an override. But the `information` theme goes from 0 to 4 (GB) and 3 to 8 (US), and it is the thinnest ledger. "America" also matches Latin America, which the totals cannot see.

*Closes when:* both names are run through the gate on a live week and compared on relevant articles, not fetched ones.

## 6. The exposure cards go stale

The gate's spillover test reads each country's trade partners, exports, neighbours and rivals from `backend/llm/exposure_cards.json`, built from the CIA World Factbook with sea neighbours and rivals written by hand. *Closes each year* when the cards are rebuilt and the hand-written lists re-read ([operations.md](operations.md#refreshing-the-hand-built-inputs)).

## 7. The data half's scales are fixed by hand

The ends of every scale were set by hand, not fitted, so both ends are floors countries sit on: inflation near 2% clamps to 0 for most developed countries, statistical performance above 90 clamps to 0, Russia's press freedom clamps to 100, and FDI inflow rewards entrepôts (Hong Kong's 30.8% of GDP, mostly pass-through, scores as the most vitality). A value that is stale for its cadence still scores as current; the payload flags it, but the data half does not read the flag.

*Closes when:* the scales are revisited as one change (a new `data_version`), with a net or non-financial FDI series considered for `edge`.

## 8. Masking does not hide the country from the model

`gpt-6-luna` names all six frozen masked test payloads at probability 0.99 from their content alone: the US midterms and the National Guard, Kuwait's named institutions, Russia's strikes on Ukraine. Masking still keeps names out of the scorer's text, and on named and masked twins `score_12m` differs by at most 1 point. But four ledgers differ by more than 5: `edge` on US, PT and KW (+12 to +14), all through E1, which the masked twin answers 1 and the named twin 0 on the same sentence; and US `order` (+6), where the named twin reads the same evidence as less risky, which is reputation read in the direction of a reputable country.

*Open:* whether `edge`, which weighs nothing, should be read from masked weeks only (and re-baselined from `gpt-6-luna` weeks if it is ever weighted), and whether the US `order` gap deserves a larger twin run before anything changes.

## 9. Scorer misreadings left alone

- **A spillover article whose own country the model takes as "the country".** The masked digest prompt now says to open `what_happened` with the relation when an article is mainly about another country, and Kuwait's spillovers do (Iran as "a regional rival", Japan as "a major power"). But a masked digest of Canada's budget, admitted to the US payload under the spillover test, still opens "The country's government unveiled a budget" in 5 of 5 runs, with the US as "a major trading partner", and the scorer can cite it for US fiscal questions. Naming the country twice in the instruction fixes it (3 of 3) but makes US domestic articles open "In the country, …" and raises first-draft gazetteer hits from 10 to 16 on seven test articles; adding "an article about the country itself opens with what happened" turned a US Supreme Court article into "a major trading partner's supreme court". *Closes when:* a wording passes all three on the same articles (spillovers open with their relation, own articles do not, first-draft hits no higher), or the gate marks a spillover's own country for the digest in code.
- **Russia's O2 = 2** reads a stage-managed election as "serious irregularities alleged", below what the data says. A candidate for a wording pass.
- **One partisan or trade source read as a high level.** In week one (2026-11-30), Germany's I1 = 3 rests on a single Morning Star opinion piece about the harassment of its sister paper Junge Welt (and I3 = 2 on the same article), and F1 = 2 on a RailFreight.com report of a cut of about €65 million to rail freight subsidies in the 2027 budget; together they put Germany 9 points above its data-only score (20 against 11). Switzerland sits 10 above (13 against 3) on four level-2 answers over a data half near zero, which is how the blend is meant to work. A candidate for the same wording pass.
- **The model still answers 0 with no evidence** on some questions instead of null. The validator nulls them and Rule A gives them the data level, so it is harmless unless a measurement shows it moving a score.

## 10. The story-check share hangs on Taiwan

The story check on `gpt-6-luna` merged 3 of 98 pairs wrongly (3.1%, under the 10% line), but 90 of the 98 were Taiwan's, 83 inside one election. Outside Taiwan, 3 of 8 were wrong, all Portuguese protests. Counting one county race as its own event flips 13 pairs and the share becomes 16%.

*Closes when:* the check is measured on more weeks. If Portugal-style merges recur, the story prompt's definition of "the same event" is the candidate fix.


## 12. Calendar rows have no vintage

The calendar upsert deletes rows a day after they pass, so a release can be confirmed only by the run within that day; every other calendar watch item expires as "calendar row pruned before confirmation", and a backfill confirms nothing.

*Closes when:* past rows are kept with their actual figure, a schema change.

## 14. Outlook votes and fine-tuning wait for graded weeks

The outlook makes one call per country a week. A vote, like the scorer's, is worth it only if the ledger shows the outlook is noisy, which needs at least four matured 4-week grades (production's first is 2026-12-27). Fine-tuning on `forecast-export` needs twelve matured 12-week grades: the first is due 2027-02-21, the twelfth about 2027-05-09. Until then the export is empty by design.

## 15. The frontend reads the old schema

Most of the frontend's risk queries (`frontend/app/lib/risk-server.ts`) read tables and columns that no longer exist: `risk_snapshot.as_of` (now `run_date`) and `score` (now `score_12m`, an integer 0–100 rather than a 0–1 float); the tables `indicator`, `yearly_value`, `recent_indicator` (now `indicator_series`, keyed by indicator code), `risk_snapshot_article` (now `risk_snapshot.top_articles`) and `live_tv_channel`; and `news_alert.as_of` and `.global_rank`. Those queries fail or return empty. The reads that work are the outlook, the watch list, the outlook and watch grades, the forecast report, the economic calendar and market prices. `edge_score` is now a stress reading like the other three, and `article_scores` and `subscore_evidence` changed shape. The frontend has no tests. The owner has said the frontend is not touched on this branch until the backend is completely done.

*Closes when:* the frontend is rewritten against the current schema (the indicator labels live in the backend's indicator registry; there is no table to join to), and its README with it. The rewritten watch list reads `ORDER BY shown_rank` over the rows where it is set and never re-ranks, so the top-five rule (one calendar release per slot) lives in the backend only; today's query (`risk-server.ts`, `ORDER BY importance DESC … LIMIT 5`) can still show four items of one release.

## 16. A rebuilt week can never be verified

A week is replayed from the exact bytes stored for it. When those bytes are missing, the replay rebuilds the payload from the manifest's parts and marks it unverified, even when the rebuild is byte-identical. Comparing the rebuilt bytes with the stored hash would let a matching rebuild count as verified. That is a new capability, not a fix, and it matters only if stored inputs are ever pruned.

## 17. Small oddities found during the cleanup

None of these changes a score; each is small enough to fix in passing.

- **Crawlbase never retries.** `news_fetching/crawlbase.py` sets `MAX_ATTEMPTS = 1`, so its retry and backoff code never runs. Either raise the limit or remove the loop.
- **Late arm rows print under the wrong heading.** In `forecast-report`'s plumbing block (`llm/forecast/report.py`, `_plumbing_lines`), late rows of outlook arms print after the cross-scorer heading, not under the late one, and the late heading's "none" counts them.
- **A link that can be None.** `llm/selection.py` keys second tellings (and the rejected articles' URLs) by `publisher_link or link`, which can be `None`, where its sort key and its fallback helper use an empty string.
- **Two title groupings.** `stories.duplicate_story_report` groups titles differently from the story check's title fallback. It only affects the report.
- **A bare `ValueError` from the identifiability probe.** `llm/outlook/backfill.py` takes the newest stored snapshot when no date is given, and with none stored, `max()` of an empty list raises a bare `ValueError` rather than a message.
- **The legal badge can switch itself off.** `llm/legal.py` returns no rules if `legal_restrictions.yaml` (or PyYAML) fails to load, logging only a warning, so the RESTRICTED badge silently disappears for every country. A test checks that the file loads with entries.
- **History words in stored and printed strings.** The noise floor's `floor_reason` stores "(step 7a)", and the forecast report's cross-scorer heading says "the step 6 re-score". Changing either moves a frozen value or a stored string, so it is a deliberate re-record.
- **A key the economics block never writes.** `panels.series_rows` reads `ind.get("ledger")`, but the economics block's indicator entries carry no `ledger` key, so every row falls back to the registry's ledger. The result is right; the first branch is dead.

## 18. The audit's stale-series check is mostly noise

`audit`'s `indicators` check called 47 scored series stale in week one, and almost none are. It judges each (country, code) on `max(as_of)` against the cadence of `max(freq)`: since inflation stores the World Bank's annual rows beside the IMF's monthly ones, an annual row is held to the 31-day monthly cadence (Qatar's 2025 value, 151 days old). And the cadence ignores publication lag, so a World Bank series published 18 months after its year always fails a 365-day cadence: education spending (`SE.XPD.TOTL.GD.ZS`) for 41 countries and interest payments (`GC.XPN.INTP.RV.ZS`) for AU, CN, IN and PE. The one real case is Egypt's education spending, last published for 2008. No score is affected: the resolver applies `max_age_years`, and the check only reports.

*Closes when:* the check groups by frequency and compares age with cadence plus the source's publication lag (`vintage.LAG_DAYS`), so a week with nothing late reports nothing.

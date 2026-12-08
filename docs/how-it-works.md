# How it works

Once a week the backend scores 48 countries for investable risk: how risky it is to hold a country's stocks or bonds, or to run a business exposed to it. Each country gets a **`score_12m`** from 0 (no stress) to 100 (breakdown), a **`score_3m`** that adds the dated events of the next 90 days, and four **ledger** scores on the same scale. Beside them sit an **outlook**, a **watch list** and a **forecast ledger** (sections 14 to 16).

A ledger is one of four groups of risk, each asked as one question:

| Ledger | The question | In the composite |
|---|---|---|
| `friction` | What is taken, and how well does effort convert? | 40% |
| `order` | Will the rules hold? | 40% |
| `information` | Can what you know about the country be trusted? | 20% |
| `edge` | Is the system learning? | 0%: reported, never weighed |

Every ledger has two halves. The **data half** scores published indicators on fixed scales in code. The **news half** comes from a language model answering a 16-question checklist about the last 30 days of articles: it picks a level from 0 to 4 per question and cites its evidence, and code does all the arithmetic.

This page follows one country through a run, in order. Every model call uses `gpt-6-luna`, the scorer and the outlook at reasoning effort `low` and every other role at `none`.

## 1. Retrieval

Retrieval asks Google News eight questions per country, each quoting the country's name with a set of risk words: `friction` (tax, inflation, currency, corruption…), `order` (government, elections, courts, protests…), `security` (conflict, military, sanctions…), `conflict` (war, invasion, airstrike, ceasefire, cyberattack, sabotage…), `investability` (sanctions, investment ban, foreign investors, capital controls…), `information` (press freedom, censorship, audit…), `edge` (investment, startups, education…) and `broad` (economy, politics). A query for the name alone returns mostly sport, travel and culture. `security` has no ledger; conflict reaches the score through `order`. `conflict` and `investability` have none either: they bring in the articles the two readings beside the questions are made from (section 12).

Each query keeps ten results from the last 30 days, so a country starts with up to 60 **candidates**, deduplicated on the publisher's own link. Hong Kong, the UAE and Czechia are searched under the names the press uses, which retrieve far more.

## 2. The gate

The **gate** decides which candidates count as evidence. A model reads each candidate's title, outlet and the first 1,500 characters of its body (or the headline alone) and answers one question: **who acted, and on whom?** Topic alone never decides.

It first checks eight **exclusions**, E1 to E8: sport and lifestyle; academic programmes; explainers of rules in force; outside opinion on nothing an authority has proposed; ordinary crime; a company's own business; the country as only the place where something happened to others; people abroad acting about the country. If none applies, it looks for the first **test** that passes, T1 to T5: the state acts officially; a measurement of the economy or institutions; the political process; an outside state acts on the country; or **spillover**, news about a main trade partner, export, neighbour or rival, read from a per-country **exposure card** built from the CIA World Factbook.

The model names the exclusion and the test; code computes the label, **relevant** only when no exclusion applies and a test passed. The model also flags a **high-impact event** (a coup, an attack on the territory, a default, the killing of a candidate or senior official) and names the ledger the article bears on most. Verdicts are cached per article and country, since one story can be relevant for Germany and not for Portugal.

## 3. The story check

Five outlets reporting one shooting would read to the scorer like a trend. So before selection a model reads the gate's one-sentence account of every relevant article and, for each, names the first article telling the same story. Code joins those links into stories and keeps one article each: a full body first, then the newest, then an outlet not yet used. If the answer cannot be read, title overlap decides, and the record says so.

## 4. Selection

The **budget** is 20 articles. High-impact events go first. The rest are taken round-robin across the ledgers, newest first, preferring an outlet not already chosen, so a busy ledger cannot crowd out a quiet one. Spillover articles go last in their ledger, at most two. **Nothing tops up from rejected articles**: if six pass the gate, six are scored, and the shortfall is recorded.

Selection then **settles** once bodies are read. An article whose body is missing, a paywall or under 500 characters is **headline-only**: it is dropped and its slot refilled from the ranking. The story check runs again on the selected titles, up to three rounds, until the set stops changing.

A country left with fewer than 15 articles gets a **second page**: results 11 to 20 of each theme query, gated (only the new ones), story-checked and selected again.

## 5. Digests

A **digest** is a short extraction of one article, written "not stated" rather than filling a gap: what happened, the institutions named, the direction for the country (`improving`, `deteriorating`, `mixed`, `unclear`), the figures stated, and what the body is (`full`, `partial`, `not_article`). The scorer reads digests, and the first three bodies called `full` in full (up to 12,000 characters each).

## 6. Masking

The scorer is never told which country it is reading about. It should judge the evidence, not the country's reputation, and a model asked about a named country in a past week already knows what happened next. Only the scorer's input is masked; everything else uses real names.

For every selected article a second, **masked digest** is written, and the three full texts are rewritten with only the names changed. Names become role words: "[the country]", "[a city]", "[local currency]", "a neighbouring country".

The **gazetteer** is the check in code. For each of the 48 countries it lists names, codes, demonyms, main cities, currency names and symbols, a few proper nouns that name the country as surely (its parliament, national companies, office-holders), and the other roster countries' names. A masked text that still holds a term is **regenerated** once with the leaked terms named; whatever survives is **redacted** by code. Only clean text is cached.

The payload carries no country name and no publisher, and it is scanned whole just before it is sent: this **leak tripwire** fails the country for the week rather than send a named text. Masking removes names, not events, and a recent model can often tell the country from what happened.

## 7. The checklist

The **scorer** reads the masked payload: the run date, structural facts (region, income group, currency regime), each article's id (`a1`, `a2`…), date, masked title and digest, and the three masked full texts. The economic data is not in it.

It answers 16 questions:

| Ledger | Questions |
|---|---|
| friction | F1 taxes and fiscal policy, F2 inflation, F3 currency and capital, F4 regulation and courts for business, F5 corruption, F6 sovereign debt |
| order | O1 government stability, O2 elections and transfer of power, O3 rule of law, O4 protest and unrest, O5 armed conflict and external threat, O6 political violence |
| information | I1 press freedom, I2 official statistics and audit, I3 transparency and information access |
| edge | E1 business formation and investment |

Every question has a **level** from 0 to 4, described in words per question: broadly, 0 is normal functioning, 1 minor friction, 2 a problem an investor would price, 3 a threat to the rules, the currency or public order, and 4 breakdown. Null means the articles say nothing, and the prompt says null is expected for many questions.

For every question the model writes, in this order: the **evidence** (article ids), a **quote** of up to 25 words copied from a cited article, a one-sentence note, and only then the level, so it commits to evidence before a number. It also lists **scheduled events** (dated, within 90 days, with a question and a direction: up, down or unclear), a summary and six condition flags.

## 8. The validator

A schema enforces shape, not meaning, so code checks every answer before any arithmetic and counts every correction:

- Evidence must be article ids that were sent. Anything else is dropped.
- A level with no surviving evidence becomes null. The model often answers 0 with nothing behind it.
- The quote must be at least four words and, after normalising case, quotes and dashes, appear in a cited article's text as sent. Otherwise the level becomes null.
- A level resting only on headline-only articles becomes null.
- An event is dropped if its date is not `YYYY-MM-DD`, is past or more than 90 days out, is not written in the cited article, or reads as a routine deadline (a filing date, a tax payment, a data release, a regular session, earnings). The model invents first-of-month election dates and lists tax deadlines when told not to.

## 9. The vote

Answers flip between calls on identical input, so the **vote** makes three calls. If every question has the same level (null included) in all three, that is the answer. Otherwise two more calls are made, and each question takes the most common level among the five if at least three calls answered it, else null. A tie gets one more call, up to seven; a tie that survives seven takes the median of the answered levels, upper middle on an even count. An event is kept when more than half the calls list it, at the earliest date given; a flag is raised by a majority.

## 10. Carry-forward

A quiet week is not a good week. A question still null after the vote takes the most recent level the country had for it, from its last 8 snapshots no older than 70 days, if those answered the same questions. Only an originally observed level is carried, never a carried one, so nothing persists past the window, and a carried level's evidence is prefixed with its date, so it gives no weight to this week's articles.

## 11. The data half

Thirteen indicators are scored. Each maps linearly onto 0–100 between two fixed ends written in the indicator registry, and is clamped outside them, so a value scores the same whatever other countries' data says.

| Ledger | Indicator (source) | Scores 0 at | Scores 100 at |
|---|---|---|---|
| friction | Inflation, % y/y (World Bank WDI), as distance from 2% | 1 point | 25 points |
| friction | Interest payments, % of revenue (WDI) | 2% | 30% |
| friction | Regulatory quality; control of corruption (World Bank WGI) | +2 | −2 |
| order | Political stability (WGI) | +1.5 | −2.5 |
| order | Rule of law; government effectiveness (WGI) | +2 | −2 |
| information | Statistical performance (World Bank SPI) | 90 | 40 |
| information | Press freedom (RSF index) | 85 | 25 |
| information | Voice and accountability (WGI) | +1.5 | −2 |
| edge | FDI inflow, % GDP (WDI) | 5% | 0% |
| edge | Education spending, % GDP (WDI) | 6% | 2% |
| edge | PISA mean score (OECD) | 525 | 400 |

A ledger's data score is the mean of its scored indicators that resolved. A missing indicator is left out and named, never filled in. Four further series describe an economy's shape rather than its risk (Gini, unemployment, GDP-per-capita growth, V-Dem corruption) and are never scored.

Every value carries an **as-of date**, when the number became knowable: the source's own publication date where it gives one, otherwise the period's end plus the source's publication lag, and never later than the day the backend first held the value. A value dated after the run date is dropped as not yet published. A series may have an **age limit**: interest payments are dropped once their latest year is more than five years old.

The World Bank values come from a per-country panel on disk, rebuilt when it is more than 90 days old; RSF and PISA from a hand-built, committed file ([operations.md](operations.md#refreshing-the-hand-built-inputs)). **Inflation** is scored on the IMF's monthly year-on-year figure when its month ends after the World Bank's latest year, and on the annual World Bank figure otherwise, on the same scale and under the same as-of rule (the IMF's lag is 45 days); the manifest names which source each indicator came from.

## 12. From levels to a score

**Rule A.** In the news half each question is an **item**: 25 × its level when answered (0, 25, 50, 75 or 100), and the ledger's data score when null, so silence means "what the data says", never "no stress". The ledger's news score is the mean of its items, so one answered question moves its ledger by a fraction of the gap. If the ledger has no data score either, null questions are left out.

**The blend.** A ledger score is half data, half news, or the one half that exists.

**The composite.** `score_12m` = 0.4 × friction + 0.4 × order + 0.2 × information, rounded half up. `edge` is computed and stored but weighs zero. If a ledger has no score at all, the remaining weights are rescaled to sum to one.

**Conflict.** Beside the sixteen questions the scorer reads, from the same articles and under the same evidence rules, the facts of any conflict the country is fighting in or is the target of, for the last 30 days: deaths on its side, separate damaging attacks, the longest outage and how much it covered, and whether its army is fighting another. The scorer does not judge the size; `instrument.conflict_scale` applies fixed cutoffs (`SCORING["conflict_cutoffs"]`) and the largest size with a test that is met is taken. Minor: 1 death, or anything out of action for 3 days. Medium: 25 deaths, or 3 damaging attacks, or a city's or region's service out for 7 days. Major: armies fighting (a front line, mobilisation), or 83 deaths (the pace of 1,000 a year), or a national service out for 14 days. A country that is a party with nothing reaching a cutoff has no reading, and one that is only affected by someone else's conflict reads none. A conflict is an armed one, against a state or organised armed groups, or a hostile campaign by other means: cyberattacks on infrastructure, banks, government or companies, sabotage, a blockade. Sanctions, tariffs and ordinary crime are not; the questions score those. The theatre is `home` when any of the conflict's damage lands inside its borders, including strikes, sabotage and a conflict with armed groups there; `abroad` only when all of it is elsewhere). The composite is the weighted sum above; `score_12m` is the composite plus the conflict's points, kept within 0–100:

| | minor | medium | major |
|---|---|---|---|
| abroad | +5 | +10 | +15 |
| home | +10 | +20 | +30 |

The ledgers are not changed by it, so they still say what the questions and the data said. The reading is voted across the calls and carried forward through a quiet week like a level: a conflict does not end because one week's articles were about something else.

**Investability.** The scorer also reads whether foreign investors can buy, hold and sell the country's securities and take the money out: `open`, `restricted` or `barred`. `barred` puts an UNINVESTABLE badge beside the score (`risk_snapshot.restricted_badge`). It is a statement about access, not about risk, and it moves no score: a rating pinned at the maximum would be a constant carrying no information. There is no hand-maintained sanctions file; the reading comes from the week's news alone.

**`score_3m` and events.** Each valid scheduled event moves `score_12m` by +3 (up) or −3 (down); `unclear` counts 0. The total is capped at ±9, and the result stays within 0–100. With no events, `score_3m` equals `score_12m`.

Each article's **weight** is the sum of the levels of the questions that cite it, and the three articles read in full are the ones published as the country's top articles.

## 13. Worked example: Kuwait's 38

This is one stored scorer call on a frozen Kuwait payload dated 2026-09-27, replayed through today's code by `test_scoring::test_kuwait_worked_example_scores_38`. Six of the fifteen stored calls on that payload gave exactly these answers and 38; eight gave 39 and one 41. The call predates the quote rule, so it carries no quotes, and a weekly run would merge three to seven calls (section 9) before this step. Everything after the answer is the same arithmetic.

**The data half.** Eleven scored indicators resolved. Kuwait had no interest-payments value.

| Ledger | Indicator | Value | Score |
|---|---|---:|---:|
| friction | Inflation | 2.362% | 0.00 (0.36 from 2% is under the 1-point end) |
| friction | Regulatory quality | 0.358 | 41.05 |
| friction | Control of corruption | 0.283 | 42.92 |
| order | Political stability | 0.294 | 30.15 |
| order | Rule of law | 0.231 | 44.23 |
| order | Government effectiveness | 0.256 | 43.60 |
| information | Statistical performance | 63.38 | 53.25 |
| information | Press freedom | 40.44 | 74.27 |
| information | Voice and accountability | −0.919 | 69.12 |
| edge | FDI inflow | 0.263% | 94.74 |
| edge | Education spending | 6.436% | 0.00 (above the 6% end) |

The data halves: friction (0 + 41.05 + 42.92) / 3 = **27.99**; order (30.15 + 44.23 + 43.60) / 3 = **39.33**; information (53.25 + 74.27 + 69.12) / 3 = **65.55**; edge (94.74 + 0) / 2 = **47.37**.

**The news half.** The answered levels, each item at 25 × level, and each null at its ledger's data score:

| Ledger | Items | News score |
|---|---|---:|
| friction | F1 0 → 0; F2 null → 27.99; F3 1 → 25; F4 2 → 50; F5 1 → 25; F6 0 → 0 | 127.99 / 6 = **21.33** |
| order | O1 0 → 0; O2 null → 39.33; O3 1 → 25; O4 null → 39.33; O5 3 → 75; O6 null → 39.33 | 217.99 / 6 = **36.33** |
| information | I1, I2, I3 null → 65.55 each | **65.55** |
| edge | E1 1 → 25 | **25.00** |

O5 = 3 rests on article a5, an Iranian drone strike on US troops inside the country. Nothing in the week bore on information, so that ledger's news half is its data half.

**The blend.** friction (27.99 + 21.33) / 2 = **24.66**; order (39.33 + 36.33) / 2 = **37.83**; information **65.55**; edge (47.37 + 25) / 2 = **36.19**. Stored as integers: 25, 38, 66 and 36.

**The composite.** 0.4 × 24.66 + 0.4 × 37.83 + 0.2 × 65.55 = 9.864 + 15.132 + 13.110 = **38.106**, which rounds to **38**. There were no valid scheduled events, so `score_3m` is also 38. Edge's 36 is stored and plays no part.

## 14. The outlook

After the snapshot is written, the **outlook** makes one call per country: a forecaster beside the scorer, versioned apart. Its masked payload holds this week's reading and checklist, up to 16 weeks of trend, the indicators, the dated items of the next 90 days (events, open watch items, calendar releases), its previous outlook and grade, base rates of 4- and 12-week score changes across all countries, and a **calibration memo** from its graded record.

For 4 and for 12 weeks it gives a direction (up, flat or down), a range for `score_12m`, and probabilities over three **bands**: low (0–33), elevated (34–66) and high (67–100). It names up to five drivers, each a checklist question with cited articles, writes a headline, judges each open watch item and proposes new ones. A validator enforces the contract (the band holding the range's midpoint is the most likely, dates inside 90 days, cited ids that were sent, no country names) and counts every repair.

## 15. The watch list

A **watch item** lives across weeks: a scheduled event from the scorer, a release from the economic-calendar feed, or a development the outlook proposed. Its id is stable, so an item seen again is the same row. Each week items are ingested, then resolved (`happened`, `did_not_happen`), superseded by a later date, or **expired** (14 days past due, or 56 days after first sight if undated). The feed's actual figure, not the model, confirms a calendar release; a closed item never reopens.

Importance is computed in code: 0.4 × nearness to the due date + 0.3 × the question's ledger weight + 0.2 × weeks seen (up to 4) + 0.1 × whether a direction is given. A calendar item is scaled by the feed's impact and takes a question code from its name (CPI → F2, rate decision → F3); without one it is capped at 0.5 unless High and not yet due. The top five open items are published, with one calendar release (a question code and a due date: CPI, CPI seasonally adjusted and core inflation are one release) taking at most one of the five; the others stay listed below. Each shown item's place is stored as `watch_item.shown_rank` (1 to 5), which a reader orders by instead of ranking again.

## 16. The forecast ledger

An outlook **matures** once a snapshot exists 28 days (or 84) after it was made; the first such snapshot is the realization. Up to 7 days late it is a production grade. From 8 to 45 days late it is written as `-late`, and if the scorer model, `prompt_version` or `data_version` changed in between, as `-instrument`. Both prove the plumbing and are kept out of every rate, the memo, the frontend's track record and the training export. Later than 45 days, it is not graded.

A grade records whether the realized score fell inside the range, whether the direction was right, the error against the range's midpoint, and a Brier score over the bands. A change no larger than the **noise floor** counts as flat: the median spread of `score_12m` across repeated scoring of unchanged payloads, never less than 1 point (1 point with no stored repeats).

`forecast-report` prints hit rates, Brier scores, calibration and systematic errors; a template, not a model, turns the errors into the memo the next outlook reads. The watch list is graded on how many resolved items actually happened.

## 17. Around the score

The run also ranks the economic calendar and the week's top articles as global alerts, and a **canary** re-scores one frozen Kuwait payload to catch the model changing under its name. Every snapshot is **stamped** with what produced it (models and request parameters, `prompt_version` as a hash of prompt, schema and scoring constants, `data_version` as a hash of what the data half scores: each indicator's ledger, source, scale, scored flag and age limit, and the inflation source rule; the payload's fingerprint, the git commit), and a stamp can never be rewritten, so two weeks with the same stamps are the same instrument. The exact bytes sent and every raw call are stored, so any week can be replayed through another model.

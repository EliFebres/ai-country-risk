# Deferred

Decisions taken and deliberately not acted on, with the reasoning attached so
the next session does not re-derive it. Items marked HIGH or **broken** are owed
rather than elective.

Resolved items are removed rather than annotated. If it is here, it is still
true.

Started 2026-09-22, during the v2.0 payload work (Parts 1–6).

---

## 1. The two curated series go stale on their own cadence, and nothing notices

`RSF.PRESS.SCORE` and `OECD.PISA.MEAN` are acquired by running
`python -m backend.data_fetching.curated_build` and committed as data. Nothing
polls them, nothing warns when they age, and `payload_health` will report them
as resolved right up until someone notices the year is wrong.

This is the same shape as every other "written once, read forever" problem in
this codebase: the file loads, the census counts it, and the number is from
three years ago.

| Series | Cadence | Current edition | Next expected |
|---|---|---|---|
| RSF World Press Freedom Index | annual, published on World Press Freedom Day | 2026 index (assesses 2025) | **early May 2027** |
| OECD PISA | triennial | PISA 2022 (published 5 Dec 2023) | **PISA 2025 results, early December 2026** |

PISA 2025 is the nearer one and it lands inside this project's normal working
life. When it does, `curated_build.PISA_*` constants need the new round, the new
statlink, and a new set of spot checks — the validation anchors are per-edition
by design, so a new round fails loudly rather than loading against the old
table's expectations.

The cheap fix, when someone wants it: have `payload_health` compare each curated
indicator's `period` against the edition the registry says is current, and say
so in the run output. That is a consumer for a fact nobody currently reads.

## 2. Taiwan resolves almost nothing, and only from curated sources

Taiwan is in the roster (MSCI EM) and is not a World Bank member. It is absent
from the World Bank API, from IMF SDMX and from most OWID series, so nine of the
eleven panel-fed registry codes will resolve to nothing for it, permanently.

What it does have: **RSF 2026 gives Taiwan 75.44** and **PISA 2022 gives Chinese
Taipei a mean of 533.21**, so `information` and `edge` are the two ledgers Taiwan
can actually score on — which is the opposite of every other country, where
those two are the thin ones.

Where the missing data would come from, if someone wants to close it:

- **DGBAS** (Directorate-General of Budget, Accounting and Statistics) —
  national accounts, CPI, unemployment, the bulk of what WDI would give.
- **Taiwan Ministry of Finance** — fiscal position, tax revenue, interest
  payments.
- **Central Bank of the Republic of China (Taiwan)** — policy rate, reserves.

Governance z-scores (WGI political stability, rule of law) have no Taiwan
equivalent at all; V-Dem does cover Taiwan, so `OWID.VDEM.CORRUPTION` may be
recoverable through a different OWID join.

**Handled, not fixed:** the census shows Taiwan's zeros in every run, because
state that is always the same is still information. The alarm is separate and
fires on *change* against a country's own recent runs, so Taiwan resolving zero
does not shout every week. An alarm that always fires stops being read.

**Also check:** whether any other roster country resolves under about half the
registry. That is the same problem at a smaller scale and nobody has looked.

## 3. GB and US retrieve more `information` coverage under their colloquial names

`roster_name_probe`, 2026-09-22, ten per theme over a 30-day window:

| | roster name | colloquial | total | `information` theme |
|---|---|---|---|---|
| GB | United Kingdom 47 | Britain 54 | ×1.15 | **0 → 4** |
| US | United States 53 | America 58 | ×1.09 | **3 → 8** |

Neither total clears the 1.25 materiality bar, so neither is overridden. But
`information` is the thinnest ledger, and both names roughly double or better
its retrieval — GB retrieves *nothing at all* for press freedom, transparency
and official statistics under "United Kingdom".

Why it is not simply changed: recall is not the whole question. "America" also
matches Latin America, South America and Central America, and the totals cannot
see the precision cost. The relevance gate can — it labels every candidate —
so the honest way to settle this is to run both names through the gate on a live
week and compare *eligible* counts rather than fetched ones.

That belongs with Part 7's verification, where the gate is being measured
anyway.

## 4. The three candidate gate models agree with each other on only 69–75% of articles — **closed 2026-09-27**

Closed by Eli's blind labels (`docs/blind-labels.csv`, v2 draw, 30 full
articles): 2 structural, 17 incident, 11 irrelevant. Which model is right is
not the question the labels answer, because none of them draws Eli's line.

| labeller | vs Eli, all rows | vs Eli, Eli's structural+incident rows | vs Claude's sealed labels |
|---|---:|---:|---:|
| `gpt-4o-mini-2024-07-18` | 7/30 | 5/19 | 21/30 |
| `gpt-4.1-mini-2025-04-14` | 0/9 | 0/5 | 5/9 |
| `gpt-4.1-nano-2025-04-14` | 3/9 | 0/5 | 1/9 |
| Claude, sealed | 7/30 | 5/19 | — |

The two 4.1 models have labels on the nine "models disagreed" rows only;
`blind_sample` ran them over eight fixed countries, and the other 21 rows are
`gpt-4o-mini` alone. On those nine, `gpt-4o-mini` is 1/9.

**The mechanism is the bar, not the model.** Of the articles each model called
structural, Eli called none structural: `gpt-4o-mini` 0 of 8 (6 incident, 2
irrelevant), `gpt-4.1-mini` 0 of 7, `gpt-4.1-nano` 0 of 4. Eli's two structural
rows (b20, b24: Russian drone strikes at the Poland–Ukraine border) are ones the
gate called `incident`, by the prompt's own rule that a single occurrence
"however dramatic" is an incident. Claude's sealed labels, read against the
prompt's definitions, agree with `gpt-4o-mini` 21/30 and with Eli 7/30. The gate
is executing its prompt faithfully, and the prompt does not describe Eli's line.
7/30 is below the ~11 that chance would give from the two label mixes. The
labelling page is id-keyed and its ids match the key, and no shifted alignment
does better, so this is not a misalignment.

The decision rule, applied as written, picks `gpt-4.1-nano` (3/9 against 1/9
and 0/9). It was not applied. The comparison covers nine contested rows, nano's
three agreements are all `irrelevant`, and it uses `incident` on none of the
nine, which is the collapse the tie-break exists to prevent. A model switch
does not fix a bar that no model meets. `DEFAULT_MODEL` stays
`gpt-4o-mini-2024-07-18`, already pinned, so the relevance cache key is
unchanged. The open question moves to §15.

## 5. `_rank_ids_by` raises on mixed timezone-awareness — **closed 2026-11-28**

Closed by deletion, not by a fix: `_rank_ids_by` and its pinned test
`test_rank_ids_by_mixed_tz_raises` were removed when the Top-3 became the
gate's own order (`backend/testing/test_util.py` says so), so there is no
function left to make timezone-safe. The stale reference in `_dt_repr`'s
docstring was corrected on 2026-11-28. The original note follows.

A pinned bug, recorded rather than fixed, and inherited rather than introduced.
Two articles with equal impact and differing tz-awareness reach a datetime
comparison and raise `TypeError`. Equal impacts are routine, because the caller
fills missing scores with `setdefault(aid, 0.0)`.

`backend/testing/test_util.py::test_rank_ids_by_mixed_tz_raises` pins it, so a
fix is a deliberate, visible act rather than an accident. The Top-3 selection
this function serves is being replaced when the scorer is rewritten, which may
delete the problem rather than fix it.

## 6. Masking is not built, and the seam is marked — **closed 2026-11-08**

Built in step 5e, for the scorer's input only (`docs/scorer-checklist.md`,
Step 5e §28, Fix 8): masked digests and rewritten full texts cached under
`mode = 'masked'`, a gazetteer check in code, and the masked payload as what
production sends. Retrieval, the gate, the story checks, selection, the
database and the frontend keep real names. The six masked payloads and the
first masked merge per country under `backend/measurements/step5e/` are the
reference set for step 6. The rest of this entry is the seam as it was marked.

Not a decision this session was asked to make. The seam is `llm_artifact.mode`,
which is in the artifact primary key and carries `'named'` throughout, plus the
point between payload assembly and the scorer call where a `mask_payload()`
would sit.

Keeping `mode` in the key now means masking can be switched on later without a
migration and without a stale cache serving a named digest to a masked run —
which would put a country's name into a prompt that was supposed not to have
one, with every other check passing.

## 7. `risk_snapshot.score` changes meaning and the front-end has not been told

When the scorer is rewritten, `score` goes from a 0–1 float to a 0–100 integer,
and the dashboard reads that column directly
(`frontend/app/lib/risk-server.ts`). The dashboard will show wrong numbers until
the front-end session catches up. This was accepted deliberately rather than
worked around; it is recorded here so it is not rediscovered as a bug.

**Step 5b, 2026-11-06, changed three more columns' meaning** (no DDL change):

- `edge_score` is now a **stress** reading like the other three ledgers: 0 is
  the most vitality in the roster, 100 the least. Before 5b it was vitality
  (high = learning). It still never enters the composite.
- `article_scores` is now `[{id, weight, questions}]`, where `weight` is the sum
  of the levels of the checklist questions that cited the article. `door` and
  `bearing` are gone. `top_articles[].impact` carries the same weight.
- `subscore_evidence` is one computed line per ledger (data score, news score,
  mode, the levels), not the model's prose.

The model's answers themselves, the percentiles and every intermediate value
are in `manifest.scoring`.

## 8. Both READMEs now describe an instrument that no longer exists

`README.md` and `backend/README.md` still document the pre-v2.0 product, and
several sections are now actively wrong rather than merely incomplete:

- the coverage universe is given as 56 countries; it is 48
- the AI prompt is reproduced in full, and it is the old 0-1 `conflict_war`
  prompt, not `RISK_PROMPT`
- the schema table lists `indicator` / `yearly_value` / `recent_indicator` and
  omits `article`, `llm_artifact` and `payload_census`
- `backend/README.md` reproduces the DDL for seven tables, and that copy is now
  stale: `country` and `risk_snapshot` have both gained columns

The DDL half of this is **fixed**, and not by choice. Prose does not run: the
first end-to-end run on a fresh database reached the upsert and died on
`relation "indicator" does not exist`. `indicator`, `yearly_value`,
`risk_snapshot` and `risk_snapshot_article` are now provisioned by
`data_upsert/schema.py` like everything else, so the code is the record.

What is left is the prose itself. Both READMEs still describe the old
instrument, and a README rewrite belongs with the front-end work, where
`risk_snapshot.score` changing meaning has to be dealt with anyway (item 7).

## 9. The no-round-numbers instruction is followed about two-thirds of the time — **closed 2026-11-06**

Closed by step 5b (`docs/scorer-checklist.md`): the model no longer returns a
number, so there is no instruction to follow. The composite is arithmetic over
sixteen 0–4 levels and thirteen percentiles.

The prompt says never to return a multiple of 5, because a 55 or a 70 usually
means a band was picked rather than a country assessed. Measured on the first
two live runs:

| | round numbers returned |
|---|---|
| first wording (framed around "a rating") | 5 of 8 |
| after tightening it to cover every score returned | 4 of 12 |

The composites obey it (38, 36, 54, 52). The residue is entirely in the **ledger
scores** — 20, 45, 40 — which suggests the model treats a ledger reading as a
coarser judgement than the rating, whatever the prompt says.

Left as measured rather than tuned further. Two more prompt rewrites would move
the number without anyone knowing whether the scores got better or just less
round, and the round-number share is exactly the kind of thing that should be a
line in the determinism study rather than something chased by hand. Re-measure
it there, across more than two countries.

**Re-measured 2026-09-27** (`docs/scorer-measurement.md`, M2): 60 repeat calls
over six countries, plus the 5 stored snapshots. Composites 31 of 130 (24%),
ledgers 180 of 260 (69%): friction 32%, order 68%, information 82%, edge 95%. The
composites dodge the rule by sitting one point inside a band edge (38, 54, 68),
and 55% of `score_12m` values are within 2 of one. The fix is the anchors
(step 5b item 1), not this sentence.

## 10. Kuwait scored 58 and then 54 on consecutive runs a few minutes apart — **closed 2026-09-27**

Measured properly in `docs/scorer-measurement.md` (M1): ten calls on one frozen
KW payload returned 47 six times, 54 three times and 48 once, an SD of 3.33. The
4-point move was the scorer, not the week.

Same week, near-identical evidence — the article set differed by one, and the
payload fingerprint changed accordingly, so this is not a clean repeat. It is
recorded because a 4-point move on an unchanged week is the shape of the problem
the determinism study exists to size, and because it is the first live
observation of it on the v2 payload.

Do not quote it as a noise measurement. A real one needs the same fingerprint
scored N times, which is Session B's smoke check and a later session's proper
study.

## 11. The front-end now reads three things that no longer exist

The ten-table schema renamed and removed columns the dashboard queries directly.
`frontend/app/lib/risk-server.ts` is the only file involved and nothing under
`frontend/` was touched this session, by instruction.

| Query | Breaks on |
|---|---|
| `fetchJoinedLatestRisks` (`/api/risk`) | `risk_snapshot.as_of` is now `run_date`, and `score` is a 0–100 integer rather than a 0–1 float |
| `fetchLatestSummaries` (`/api/risk-summary`) | the same `as_of` rename |
| `fetchLatestArticlesForLatestSnapshots` (`/api/articles`) | `risk_snapshot_article` is gone; the top three are `risk_snapshot.top_articles` JSONB |
| `fetchLatestIndicatorValues` (`/api/indicators`) | `indicator`, `yearly_value` and `recent_indicator` are all gone; values are in `indicator_series`, keyed by code rather than joined by display name |
| `fetchIndicatorAverageTrends` | the same table swap |
| `fetchMarketPrices` (`/api/prices`) | `market_price` is keyed `(symbol, ts)` now, so the query needs `DISTINCT ON (symbol) ... WHERE role = 'quote' ORDER BY symbol, ts DESC` |
| `fetchEconCalendarEvents` | `id` is now a derived `event_id`; the query selects columns rather than the key, so this one may survive |

The first two are the ones that previously worked, so this session broke them.
That was accepted deliberately when the key was decided — the brief specifies
`(country, run_date)` — rather than discovered afterwards.

The indicator labels the front-end used to join on live in
`constants.INDICATOR_REGISTRY` now. Either hard-code the code→label pairs in the
front end or expose them from the backend; there is no table to join to.

## 12. `snapshot_diagnostic` ships empty, on purpose

It is created by `bootstrap` and nothing writes it. That is the one case where a
table with no writer is correct: it is where the measurement session puts repeat
runs, benchmark arms and probe results, and creating it now means that session
is not also a schema change. If it is still empty after the measurement session,
that is a finding.

**Still empty after step 5 and step 5b** (2026-11-06). Both briefs put the
measurement results in files under `backend/measurements/`, and they are easier
to diff there. Drop the table or give it a writer; it should not stay in the
schema as a promise.

**It has writers since 2026-11-09.** The forecast ledger puts its grades there
(`outlook-eval`, `outlook-arm`, `watch-eval`), and the step 5e masked merges
were loaded as `repeat` rows so the noise floor is a query rather than a file
read. See `docs/outlook-and-watchlist.md` §1.

## 13. Four legacy tables remain until the week is verified — **closed 2026-09-25**

Week one passed its six checks on dev on 2026-09-25 (final run at `37dd309`), and the
four tables were dumped to `backend/data/backups/2026-09-25-neondb-legacy-*.csv`
and dropped from dev (`neondb` on `ep-round-brook`): `indicator` 11 rows,
`yearly_value` 4,765, `recent_indicator` 46, `payload_census` 48. The database
now holds exactly the ten tables in `schema.py`.

## 14. Dead relevance rows in `llm_artifact` — **closed 2026-09-25**

The relevance artifacts written before `country_iso2` joined the key were
dumped to `backend/data/backups/2026-09-25-neondb-dead-relevance-llm_artifact.csv`
and deleted from dev: **2,489 before, 0 after**. All of them went, not only the
ones week one had re-labelled. Their country existed only inside the content
hash, so which of them the five-country run replaced cannot be established, and
no lookup could reach any of them. The 909 digest rows, where `''` is correct,
were not touched.

## 15. The gate's structural bar is not Eli's — **closed 2026-09-27**

Found closing §4. On the 48-country roster run of 2026-09-22/23 the gate called
1,236 of 2,444 candidates structural and 919 were selected, which puts the median
country at the full budget of 20. Applying the rates from Eli's labels (0 of 8
gate-structural rows kept, 2 of 14 gate-incident rows promoted) projects a median
of about 1 structural article per country, 3 at most (SA), and no country near
20. If the true keep rate on gate-structural were 1 in 8, the median would be about
4.5. Both of Eli's structural rows are one kind of story from one country, in the
disagreement stratum, so the promotion rate is not general.

The score is sensitive to volume, so a stricter bar changes what every country
is scored on and not only which articles pass. The prompt is unchanged until Eli
decides where the line is. Any prompt edit changes `RELEVANCE_PROMPT_VERSION`,
and every verdict is re-earned on the next run.

### The binary gate: pass line, pre-registered 2026-09-27

Written and committed before any held-out article was scored.

The gate is now binary (`relevant` / `irrelevant`), against Eli's definition:
material to the target country's investable risk. The prompt carries ten of the
v2 thirty as worked examples, and was tuned against the other twenty (the dev
set). Neither can report accuracy. The held-out set is the v3 draw
(`docs/blind-labels-v3-key.json`, sealed), labelled by Eli on
`docs/blind-labels-v3.html`.

The grid is run **once**: four models (`gpt-4o-mini-2024-07-18`,
`gpt-4.1-mini-2025-04-14`, `gpt-4.1-2025-04-14`, `gpt-4o-2024-08-06`) by two input
modes (`snippet`, `body`), with the old gate's stored labels as the baseline row.

- **Pass** means agreement with Eli of at least **24 of 30** (80%) **and** recall on
  Eli's `relevant` of at least **90%**. A failed call counts as `irrelevant`, as it
  does in the pipeline.
- Recall is the guard because a missed relevant article is evidence the scorer
  never sees. A false admit costs one digest call.
- Among the cells that pass, adopt the **cheapest** by projected weekly cost for 48
  countries. The volume is the 2026-09-22/23 roster run's 2,444 candidates, and the
  cost is the cell's metered cost per call. A tie on cost goes to higher agreement.
- A winning `body` cell needs bodies before the gate. Retrieval already fetches
  them, so report the added fetches per week, which should be none, and check it.
- If **no** cell passes, report the table and the disagreements and stop. The line
  is not loosened. The held-out thirty are not re-run under a revised prompt,
  because a revised prompt needs a new held-out draw.

### The binary gate: result, 2026-09-27 — **fail**

Run once on Eli's v3 labels (`docs/blind-labels-v3.csv`: 22 relevant, 8
irrelevant). Cost per call is metered. The weekly projection is 2,444 candidates.

| cell | agree | recall (rel) | precision (rel) | cost / 30 | weekly, 48 countries |
|---|---:|---:|---:|---:|---:|
| old gate (3-label, `structural` admitted) | 19/30 | 13/22 | 13/15 | ~$0.009 est. | ~$0.76 est. |
| gpt-4o-mini · snippet | 20/30 | 17/22 | 17/22 | $0.0103 | $0.84 |
| gpt-4o-mini · body | 22/30 | 20/22 | 20/26 | $0.0116 | $0.95 |
| gpt-4.1-mini · snippet | 18/30 | 14/22 | 14/18 | $0.0277 | $2.26 |
| gpt-4.1-mini · body | 21/30 | 18/22 | 18/23 | $0.0312 | $2.54 |
| gpt-4.1 · snippet | 17/30 | 12/22 | 12/15 | $0.1391 | $11.34 |
| gpt-4.1 · body | 22/30 | 19/22 | 19/24 | $0.1572 | $12.81 |
| gpt-4o · snippet | 22/30 | 17/22 | 17/20 | $0.1718 | $13.99 |
| gpt-4o · body | 23/30 | 20/22 | 20/25 | $0.1929 | $15.72 |

No cell reaches 24/30. The line is not loosened and these thirty are not
re-scored. Nothing was adopted, and the pipeline's gate settings are unchanged
(`gpt-4o-mini-2024-07-18`, `body`).

Of the best cell's seven misses, the written definition sides with the model on
four (h12, h13, h23, h30), with Eli on one (h01), and leans to Eli on two that
are one story (h11, h16). The definition is most of the gap. Edits proposed for
the next prompt version, which needs its own held-out draw:

- Press freedom and violence against journalists count when {country}'s own
  authorities act. Another state's treatment of a {country} national is not
  about {country}'s institutions (h12; b18 and b19 in v2).
- Proposals, recommendations and advocacy that no authority has adopted are
  irrelevant (h13).
- A {country} company's investment abroad is company news (h01).
- An event that only happened on {country}'s territory, with its consequences
  falling on other states, is a passing mention (h11, h16).
- Loosen spillover: a story about a major partner's or region's economy or trade
  policy counts when the consequence for {country} is evident, even if unnamed,
  such as energy demand for an energy exporter or tariffs {country} imposed (h23,
  h30; b27 and b30 in v2).

## 16. Selection lost the structural-events-first rule — **closed 2026-09-27**

The binary schema has no `is_structural_event`, so a coup or a default no longer
takes the first slots. Round-robin across ledgers is the fallback. Restore it
with the next gate prompt version and its own held-out draw. Adding an output
field now would change the prompt that was just measured.

Closed by the actor-test prompt, which carries `high_impact_event`. Selection
reads it first again. On the test set it fired once, in KW.

## 17. Truncated bodies pass as `full` — **closed 2026-11-28**

Closed by a length floor after all (step 6, Part 3.4): a cleaned body under
`digest_engine.WALL_MIN_CHARS` (500 characters) is read as `title-only`
whatever `body_quality` says, so selection drops and refills it (step 5e,
Fix 2). The override is counted in the census as `selection.wall_override`
with the digest's own word beside each article. The original note follows.

The digest's `body_quality` can call a wall `full`. Evidence: v3 held-out **h27**
(PT, The Times), 193 characters, which is a headline, a standfirst and "Previous
Article Next Article". It stays in the held-out set because it was already
labelled. No length floor was added: 37dd309 chose the digest's judgement over a
phrase list, and a floor would be the same kind of rule.

### The actor-test gate, 2026-09-27

The model is fixed at `gpt-4o-mini-2024-07-18` in `body` mode, and only the
prompt and the harness change. The prompt is Eli's actor test, used verbatim. It
asks who acted and on whom, as eight exclusions and five tests. The label is
computed in code: `relevant` only when no exclusion applies and a test passes.
Fourteen of Eli's articles are worked examples, in contrasting pairs.

**Measured on tuned data.** The rule was derived from all 60 labels, so no
held-out set exists, and Eli declined further labelling. The decision is taken on
the 46 articles that are not worked examples. All 60 are reported separately.

- **Adopt** if, on the 46, agreement is at least 80% **and** recall on relevant is
  at least 90%, **and** at most 2 of the 60 labels flip across three passes. The
  first pass reads and writes the cache, and passes 2 and 3 bypass it.
- If it fails, report it and stop. The prompt is not edited and re-run.

### The actor-test gate: result, 2026-09-27 — **adopted**

The measurement used tuned data. The rule was derived from all 60 labels, no
held-out set exists, and Eli declined further labelling.

| set | agreement | recall (relevant) | precision (relevant) |
|---|---:|---:|---:|
| 46 not used as examples (decides) | 39/46 (85%) | 33/34 (97%) | 33/39 |
| all 60 | 52/60 | 40/41 | 40/47 |

Across three passes (the first cached, the other two not), **0 of 60** labels
changed. All three lines pass, so the gate is `gpt-4o-mini-2024-07-18`, `body`, on
the actor-test prompt.

**Wording fixes, 2026-09-27: adopted.** E8 now excludes an article "when the
article's main subject is the people or groups outside {country}, not events
inside it", and T1 lists "bills introduced in the legislature". Re-checked the
same way: 40/46 (87%), recall 33/34, 0 of 60 flips. h16 now agrees. b18, the
example the E8 edit was written for, still comes out T1.

Of the eight misses, four are the ones Eli's hand rule also misses (b07, b17,
b25, h13). The other four are the model misapplying the rule:
- **b08** skipped E5 (extradition of a private person) and took T1.
- **b16** skipped E2 (research centres) and took T1.
- **h16** skipped E7 (only the place where it happened) and took T4. Its
  sibling h11 is a worked example marked E7.
- **b18** is a worked example, and the model contradicted it. E8 excludes a
  protest abroad only "when nothing new is happening inside {country}". This
  article reports more than 100 arrests inside Turkey that week, so by E8's own
  words it is not excluded. The prompt's line and its example disagree.

**Test set, gate only (fresh retrieval, no scorer):** 238 candidates, 197
admitted (83%), 41 rejected, 0 unclassified. Every country fills the budget of 20.

| country | candidates | admitted | rejected | high-impact | by test | by exclusion |
|---|---:|---:|---:|---:|---|---|
| US | 47 | 36 | 11 | 0 | T1 11, T2 7, T3 10, T4 5, T5 3 | E1 2, E2 3, E3 1, E4 3, E6 2 |
| PT | 45 | 31 | 14 | 0 | T1 17, T2 9, T3 2, T4 1, T5 2 | E1 8, E2 6 |
| KW | 58 | 49 | 9 | 1 | T1 26, T2 2, T3 2, T4 12, T5 7 | E1 3, E5 3, E6 1, E7 1, E8 1 |
| HK | 56 | 44 | 12 | 0 | T1 17, T2 11, T3 6, T4 6, T5 4 | E1 1, E3 1, E4 1, E5 2, E6 3, E7 2, E8 2 |
| TW | 44 | 37 | 7 | 0 | T1 11, T2 7, T3 1, T4 15, T5 3 | E1 1, E2 3, E4 1, E6 2 |

The pass rate is higher than the old gate's (about half) and a little above the
share of Eli's labels that are relevant (41 of 60). T1 carries it: "routine
official activity counts". Watch whether a full budget from T1 alone dilutes the
score.

## 18. Exposure cards go stale

`backend/llm/exposure_cards.json` holds each country's main trade partners,
exports, neighbours and security rivals, for the gate's spillover test (T5).
Refresh the cards yearly: rerun `python -m backend.data_fetching.exposure_cards_build`
and re-read the hand-written rivals and sea neighbours.

## 19. FDI % GDP rewards entrepôts

**The roster-table half of this item closed on 2026-11-06**: step 5c removed
the percentile ranking and the roster table. Each scored indicator now maps
onto a fixed scale in the registry (`risk_scale`), so no country's score
depends on another's data. A stale value still scores as if current: the
payload's `stale_for_its_cadence` flag is not read by the data half. RU's
interest payments are from 2020.

`FDI inflow (% GDP)` on the edge ledger rewards entrepôts. On the fixed scale
(0 at 5% of GDP, 100 at 0%) HK's 30.8% clamps to 0, the most vitality, because
pass-through investment counts as inflow. A net or non-financial FDI series
would read better, and that is a registry change with its own `PROMPT_VERSION`.

## 20. Evidence is articles only, and the prompt says otherwise — **closed 2026-11-06**

Closed by step 5c: the economics block left the scorer's payload and the
prompt's evidence line now says article ids only. The validator's rule is
unchanged and `evidence_dropped_non_article` should now read 0.

The checklist prompt, used verbatim from the brief, lets a level cite "the
article ids and/or indicator names". The validator keeps article ids only: the
indicators are scored in code from the same numbers, and a level that restated
one would count it twice. A level whose only evidence was an indicator becomes
null and is counted (`evidence_dropped_non_article`). On the first RU call the
model did this on 3 of 10 answered questions (F2 inflation, F5 corruption, I2
statistics), so the gap between the prompt and the code is real and measured.
Decided with Eli on 2026-11-06. Editing the prompt line to say articles only
would make the two agree, at the cost of a new `PROMPT_VERSION`.

## 21. Carry-forward semantics

A null question in production takes the most recent **original** level from
the last 8 snapshots, none older than 70 days, whose answers were to the same
questions (`manifest.scoring.questions_version`). A carried level is never
carried again, so nothing persists past the window. Carried evidence is
prefixed with the source date (`2026-10-30:a7`) so it weighs nothing in this
week's `article_weights`. None of this applies to the frozen payloads, which
have no history. Every row records what the carry-forward saw
(`manifest.scoring.carry`: ran, history rows, usable rows, carried) and the
run prints it per country; the first production week (2026-11-06, step 5d)
saw the 2026-09-25 snapshots, found none usable (older instrument) and
carried nothing, as week one should.

## 22. The four WGI columns exist only in panels built after 2026-11-06

Step 5c added `GOV_WGI_RQ.EST`, `GOV_WGI_CC.EST`, `GOV_WGI_GE.EST` and
`GOV_WGI_VA.EST` to the registry. The parquet panel is not in git, and
`ensure_missing_country_panels` only builds partitions that are missing, so a
host whose partitions predate this change resolves the four as `unmapped`
until the quarterly rebuild (first Monday of the quarter) or a manual
`country_data_fetch.ingest_panels_for_all_countries`. On this machine the
columns were added in place without refreshing the other series, which were
left at their September values on purpose. The new columns carry WGI's 2025
update while PV and RL are still 2024; the next rebuild aligns them.

## 23. The data half's scales are fixed by hand

The ends of every `risk_scale` are the step 5c brief's: inflation 1 → 25
points from 2%, interest 2% → 30% of revenue, WGI ±2 (PV +1.5 → −2.5, VA +1.5
→ −2.0), RSF 85 → 25, SPI 90 → 40, and the edge series on the vitality
direction flipped to stress. They were not fitted to anything and the brief
said not to adjust them to pass the check. Five of the six frozen countries
clamp to 0 on at least one series (inflation near 2%, SPI above 90, PISA above
525, HK's FDI) and RU clamps to 100 on RSF, so both ends of the data half are
floors countries sit on. Widening an end is a `PROMPT_VERSION` change.

## 24. Left over from the scorer measurement, 2026-11-06

One line each, so they are not lost. None blocks the weekly run.

- **2026-11-06. Clamps in the data half:** inflation near 2% clamps to 0 for four of six countries (KW, US, PT, HK); SPI above 90 clamps to 0 for US and PT; RU's RSF clamps to 100; HK's FDI (30.8% of GDP, entrepôt, §19) clamps to 0 on edge. Scales not yet adjusted (§23).
- ~~**2026-11-06. RU's interest-payments series (`GC.XPN.INTP.RV.ZS`) is from 2020.**~~ **Closed 2026-11-28:** no fresher WB or IMF value; the series has `max_age_years: 5` and drops out like a missing value for RU, EG and ID (RU friction data 44.9 → 59.4; docs/model-switch-luna.md Part 3.7).
- **2026-11-06. The four new WGI series** were merged into all 48 panel partitions without refreshing the other columns, so they carry the 2025 update while PV and RL are 2024. The panel is not in git: a production host needs the same merge or the quarterly rebuild (§22).
- **2026-11-06. The model answers 0 with no evidence instead of null,** 6 to 12 questions a call (PT 181 of 240 in step 5c). The validator nulls them and the null takes the data level, so it is harmless under Rule A. Leave it unless a later measurement shows it moving a score.
- **2026-11-06. RU O2 = 2** for a stage-managed Duma election reads below what the data says (WGI PV −0.90). Candidate for a wording pass later, not now.
- **2026-11-06. PISA 2025 results are due early December 2026:** the curated PISA series needs a manual rebuild when they land (§1; already listed, kept here so the date is next to the others).


## 25. Left over from the outlook and watch list, 2026-11-09

See `docs/outlook-and-watchlist.md` for what was built. None of these blocks
the weekly run.

- **Fine-tuning on the forecast export.** `forecast-export` writes the
  supervised set (masked payload, structured forecast, realized outcome,
  grade). Blocked until the ledger holds twelve matured 12-week weeks; the
  first 12w grade can exist on 2026-12-18, so the earliest date this is worth
  opening is March 2027. Until then the export has zero lines by design.
- **Outlook votes.** One call per country per week. Blocked until the ledger
  shows the instrument is noisy (range hit rate or direction hit rate moving
  between adjacent weeks on an unchanged reading). Four matured 4w weeks
  needed first (2026-12-05 at the earliest).
- ~~**Calendar coverage for the test set.**~~ **Closed 2026-11-28:** one FMP
  call returns every country, so the allowlist now holds the whole roster at no
  fetch cost, and FMP's `UK` is read as GB (every UK event had been dropped).
  What remains is §26: PT, KW and HK have only Low-impact rows.
- **Calendar rows have no vintage and are pruned.** `upsert_economic_events`
  deletes rows a day after they pass, so a release can be confirmed only on
  the ETL that runs within that day (`watch.confirm_calendar` runs before the
  prune for this reason). Every other calendar item expires with the note
  "calendar row pruned before confirmation". A backfill confirms nothing. The
  fix is a vintage on the table (keep past rows with their `actual`), which
  is a schema change and was out of scope here.
- **The noise floor is 0.5 points.** From six masked repeat rows of five runs
  each; three countries did not move at all and the ledger integers never
  did. A floor that small makes almost any change a direction call. Remeasure
  it with more runs before reading the direction hit rates as anything other
  than "did the sign agree".
- **The 09-25 to 11-07 gap.** Forty-three days between the first two
  production weeks. Every 4w grade of a 09-25 outlook is therefore a `-late`
  plumbing row, excluded from everything downstream. The ledger assumes a
  weekly cadence; a skipped week in future widens the realization lag the
  same way and the report says so in its coverage block.
- ~~**`langchain_llm._parse_iso_date` references `datetime` without importing
  it**~~ **Closed:** fixed in 96b08e1 and re-checked 2026-11-28 (RU: no badge on
  2022-06-05, badge from 2022-06-06).
- **The 2026-09-25 outlook rows read named-era text.** Their reading block came
  from snapshots made before masking; `gazetteer.redact` replaced 15 to 26
  strings per payload and the tripwire passed, but a term the gazetteer lacks
  would have gone through. The identifiability probe on those weeks is the
  check; its verdicts are in the doc: PT not identified either week, HK
  identified through the publisher "South China Morning Post", US through
  the Iran operations it is exempt from masking for. **Publishers closed
  2026-11-28:** removed from both masked payloads; see §26 for what the probe
  says on gpt-6-luna without them.
- **Importance gives calendar speeches the US top five.** A re-seen calendar
  row due within a week scores 0.65 (nearness 1, question weight 0.5, no
  direction), above every undated development at 0.65 or below, so the US
  screen would show four Fed speakers. The formula is the brief's and has no
  term for the feed's `h`/`m` or the AI importance the calendar ranker already
  computes; adding one is a one-line change to `watch.importance` and a
  `lessons`-independent `OUTLOOK_PROMPT_VERSION` bump. **Closed 2026-11-28:**
  calendar items are scaled by the feed's impact and capped at 0.5 without a
  question code; the US top five now holds none (see §26 for the cost).


## 26. Left over from the switch to gpt-6-luna, 2026-11-29

See `docs/model-switch-luna.md`. None of these blocks the weekly run. Each would
change the instrument, the schema or what is published, so each was reported
rather than fixed.

- **Masking does not hide the country from gpt-6-luna.** **Measured 2026-11-29 (step 7a 2a), moved to §27:** `score_12m` within 1 point on all six twins, but four ledgers more than 5 apart (US order, `edge` on US PT KW through E1). Masking stays. With publishers
  removed, the probe names all six frozen payloads at p=0.99 from content alone
  (US midterms and the National Guard; KW's named institutions and Equate; RU's
  strikes on Ukraine), against three of six for gpt-4o-mini. Masking still keeps
  names out of the scorer's text. Whether the scorer reads reputation into the
  evidence is the question that matters, and it is untested. *Proposed:* an arm
  that scores the named and masked twins on Luna and compares the levels, as
  step 5e did for gpt-4o; only if they differ is masking's scope worth
  revisiting.
- ~~**The noise floor is 0 points on gpt-6-luna**~~ **Closed 2026-11-29:** the ledger grades on `max(measured, 1)`; the measured 0 is kept and the report states both (step 7a 3c). (six countries, five merges
  each, worst spread 1). The forecast ledger reads every non-zero move as a
  direction, so "flat" can only be hit exactly. *Proposed:* floor the floor at
  1 point, or measure it on live weeks (two same-day merges) rather than the
  frozen six. That is a ledger rule, Eli's call.
- **Every Luna merge extends past three calls** **Decided 2026-11-29: leave.** (30/30, k mostly 5; gpt-4o
  16/30). It costs 5.3 calls per merge and about 50 s per country, not money.
  The vote splits most on F1, E1, F3 and F4. *Proposed:* leave the vote rule;
  revisit if latency matters at 48 countries.
- **E1 answers 1 where gpt-4o answered 0,** **Decided 2026-11-29: leave.** Step 7a 2a found it is masking inside Luna too: named twins answer 0 (§27). lifting `edge` by 12–25 points on
  most country-weeks (2a, 2f, and the 11-29 run). `edge` is outside the
  composite. *Proposed:* nothing now; if `edge` is ever weighted, re-baseline it
  from Luna weeks only.
- ~~**TW selected 10 of 20 articles on 11-29.**~~ **Closed 2026-11-29:** the story check measured against gpt-4o-mini wrongly merges 3 of 98 Luna-only pairs (3.1%), so it stays; TW's week was one election. A thin-pool rule (under 15 selected: results 11-20 per theme) would have taken TW to 20 (step 7a 2b). Luna's story check merges more
  aggressively than gpt-4o-mini's: 37 relevant articles in 21 stories, then 6
  more second tellings set aside after selection. The pool ran out, and TW
  answered 2 of 16 questions (9 carried). *Proposed:* measure the story check
  on Luna against the stored gpt-4o-mini clusters before the next TW week; a
  prompt change is a new instrument step.
- ~~**The calendar cap keeps every High-impact release out of the top five.**~~ **Closed 2026-11-29:** calendar items take a question code from the event name and High is never capped; US CPI reaches the screen. Its cost (four CPI variants fill the US five) is in §27. No
  calendar row has a question code, so each is capped at 0.5, below every 0.65
  development. US CPI cannot reach the screen. *Proposed:* let a High item map
  to its question (CPI → F2) so the cap does not apply. That is a watch-list
  formula change and an `OUTLOOK_PROMPT_VERSION` step.
- ~~**FMP has only Low-impact rows for PT, KW and HK**~~ **Closed 2026-11-29:** Low rows are stored and reach the outlook's block, labelled, only where no High or Medium row exists; the pane and the watch list stay High and Medium. (TW: one Medium), and the
  feed keeps High and Medium only, so their calendar block stays empty. Eighteen
  roster countries are Low/None only (`measurements/step6/calendar_coverage.json`).
  *Proposed:* keep Low for non-G20 countries in the outlook's block only, not
  the frontend's calendar pane. That is a publication decision.
- ~~**Watch-item titles can carry mask placeholders**~~ **Closed 2026-11-29:** `title_masked` keeps the model's text; the published title fills `[the country]` and drops other placeholders (Eli chose the event text over the cited article's headline). (TW: "[a city] mayoral
  election"). Scheduled events come from the masked scorer answer, and their
  text reaches the frontend. *Proposed:* unmask event titles from the cited
  article's real title before publishing. That changes what is published.
- ~~**`run_ledger`'s key is `(job_type, country_iso2, run_date)`,**~~ **Closed 2026-11-29:** `started_at` is in the key; every attempt is a row and readers take the latest. so a same-day
  retry overwrites the failed row and the failure leaves no trace. *Proposed:*
  add `started_at` to the key (a schema change).
- ~~**1,026 articles are referenced by no snapshot or cache,**~~ **Closed 2026-11-29:** the count missed 727 body-less articles (empty hash); 1,511 pre-October orphans named nowhere were deleted after a backup. 1,008 of them from
  September (pre-reshape candidates). They are kept. *Proposed:* prune after
  the next backup only if no measurement folder names them.
- **Dead cache versions:** **Decided 2026-11-29: leave (keep them all).** 19 versions (4,109 rows) that no code path
  produces any more. Eight are referenced by no stored row; seven of those are
  gpt-4o-mini's outputs from September to November, and one is the 2026-11-09
  Luna `low` gate run. All are kept as the record of what those models said.
- **Outlook rows before 2026-11-29 carry no `params` stamp** **Decided 2026-11-29: leave.** (10 rows since
  11-09). The code at their SHA implies `gpt-4o-2024-08-06;temperature=0.0;
  seed=42`. A backfill would rewrite manifests, so it was not done.
- **TW 2026-11-09 cannot be rebuilt byte-for-byte:** **Decided 2026-11-29: leave.** the article title its
  masked digest was keyed on was overwritten later. The manifest keeps titles
  from 11-29, so this cannot recur. That week's re-score is marked unverified.
- **Digests are ~40% longer on Luna** **Decided 2026-11-29: leave.** On 11-29 every test country still sent its three full texts (the cap). (861 vs 615 characters), and 18 of 104
  bodies change `body_quality`, mostly full → partial. Fewer bodies are read
  in full. Report only.

## 27. Left over from step 7a, 2026-11-29

See `docs/model-switch-luna.md`, Step 7a. Masking stays; each item is Eli's call.

- **Luna reads some ledgers differently when the country is named.** Six twins, three merges each
  (`measurements/step7a/twins_compare.json`). `score_12m` masked − named: US +1, PT 0, KW 0, HK +1, TW +1,
  RU +1. Ledgers beyond 5 points:
  - **`edge`, US +13, PT +14, KW +12, all E1.** Masked answers 1, named 0, on the same evidence (KW: "Direct
    investment inflows into the country rose to local currency 948 million" against "... into Kuwait rose to KD 948
    million"). The E1 lift step 6 attributed to Luna is this.
  - **US order +6.** O3, the same sentence ("A federal judge on Wednesday granted a request by prosecutors to dismiss
    those charges"), is levelled 1 masked and 0 named; O1 and O5 are answered masked (the opposition's majorities;
    temporary airspace restrictions for military activity) and left null named. Named, the evidence reads less
    risky for the US: reputation in the direction of a reputable country.
  - RU runs the other way on one question (O5 3 masked, 2 named; the Kyiv assault).
  *Open:* whether `edge` (outside the composite) should be read only from masked weeks, and whether the US order
  gap is worth a larger twin run before anything changes.
- **Four versions of one CPI release fill the US top five.** With the question map, US CPI, CPI s.a., core
  inflation MoM and inflation MoM (all 2026-12-10, F2, High) score 0.73 beside the Fed rate decision, and every
  0.65 development drops off the screen (`measurements/step7a/calendar_check.json`). A past-due High item with no
  code (Empire State, due 11-16) reads 0.70 until it expires. Eli: report only until the 12-06 screen is seen.
  *Option:* keep one calendar item per (question, due date) in `watch.top_items`.
- **The story-check share hangs on two readings.** 3 of 98 Luna-only pairs are wrong merges (3.1%), but 90 of
  the 98 are TW's, 83 inside one election. Outside TW, 3 of 8 are wrong (all PT protests). Counting the Changhua
  race as its own occurrence rather than part of the 11-28 vote flips 13 pairs (16%). If PT-style merges recur,
  the prompt sentence in the step 7a brief is the candidate.

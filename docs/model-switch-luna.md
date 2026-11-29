# Step 6: every model call on gpt-6-luna

Written 2026-11-29, on branch `backend-update`, dev database only. Eli's
decision (2026-11-28): switch everything to `gpt-6-luna` now, because OpenAI
retires `gpt-4o-2024-08-06` and `gpt-4o-mini-2024-07-18` on 2027-01-14, and
document how it compares with gpt-4o. The comparison is a record, not a gate.
None of the hard stops fired, so the switch went ahead, and the first Luna week
ran on 2026-11-29.

Two decisions were taken with Eli before any code changed:

- **The date-format candidate was promoted with the switch.** On the old prompt,
  Luna wrote event dates as "January 1, 2027" and lost every scheduled event
  (92 of 145 calls). The 2026-11-09 candidate adds the sentence "Write the date
  as YYYY-MM-DD." and a date pattern in the event schema. It is now production:
  `PROMPT_VERSION` moves 77c78687 → f51cb7e7, `QUESTIONS_VERSION` stays
  e018391f. The previous prompt is kept as `constants.PREVIOUS` for re-measuring
  old weeks. Promoting it means the series takes one step instead of two.
- **Forecasts that cross the switch are tagged `-instrument`,** as the brief said.
  There is no gpt-4o shadow run.

Session spend **$0.59 of the $10 cap** (`backend/measurements/step6/spend.json`).

## Where the brief and the repo disagreed

The brief was written against `cafbd0a`. Five commits since then
(81942b0 → 260752a) had already done part of it, and two of its premises were
false.

| Brief says | The repo, 2026-11-28 |
|---|---|
| Model ids are scattered and need one place | `ModelSpec` per role existed (81942b0). The single block is new: `constants.MODELS`. |
| Find out whether temperature and seed are accepted | Already measured on 2026-11-09. This session re-confirmed it per role (see Part 1). |
| Add the gpt-6-luna price and meter reasoning tokens | Already there. The $0.01 cached-input rate was missing and is now metered. |
| Check every cache key covers the model | Digest, masked digest, rewrite and relevance already hashed the spec tag. **But production never passed a spec:** it built `ModelSpec(DEFAULT_MODEL)` at call time, while the census stamps read `DEFAULT_SPEC`. Fixed. |
| §3.1: `_parse_iso_date` lacks its import | Fixed in 96b08e1. Re-checked here. |
| §3.5: fix `_rank_ids_by` and flip its test | Both were deleted earlier. §5 is closed by deletion. |
| "Respect the existing same-day guard" | **There was none.** `StampConflict` fired after the scorer had been paid. Added (4d599d2). |
| HEAD is `cafbd0a` or later | HEAD was 260752a. The tree was clean. |

## Part 0: what ran since 2026-11-09

| Date | Job | Countries | Status | Cost |
|---|---|---|---|---|
| 2026-11-09 | etl (at 345131) | US PT KW HK TW | ok | $0.62 |
| 2026-11-09 | outlook-backfill (at c5933ff) | 15 country-weeks | ok | $0.91 |
| 2026-11-10 | etl (at 0c93f66), canary ok | US PT KW HK TW | ok | $1.41 |
| — | nothing | — | — | — |

`etl --test-set` was **not run** in the weeks of 2026-11-16 and 2026-11-23:
19 days passed between the 11-10 run and this session's 11-29 run.

- **Forecast ledger:** the first 4w grades of the 11-07, 11-09 and 11-10
  outlooks fall due 2026-12-05 to 2026-12-08. The gap breaks none of them. They
  become `-instrument` anyway, because their realization will be a Luna week.
- **Carry-forward:** the 11-10 levels were 19 days old tonight, inside the
  70-day window, and were carried (see Part 5).

## Part 1: the switch

`backend/llm/constants.MODELS` holds every production model id. Each entry
carries its reasoning effort, its visible-output cap and its reasoning budget.
`langchain_llm.spec_for(role)` builds the spec every caller uses.

The refused-parameter table is `constants.UNSUPPORTED_PARAMS`: a parameter is
dropped only for the model and effort the API refused it at. The run logs the
roles once at startup: `models: scorer=gpt-6-luna@low (drops temperature); ...`.

One smoke call per role went through its production function with its real
strict schema, first sending `temperature=0` and `seed=42`
(`backend/llm/step6.py smoke`, results in `measurements/step6/smoke.json`):

| Role | Effort | Sent | Refused | Schema-valid | Output tokens (reasoning) | Cap (visible + budget) |
|---|---|---|---|---|---|---|
| scorer | low | seed 42 | temperature | yes | 925–1483 (0–541) | 6000 + 4000 |
| outlook | low | seed 42 | temperature | yes | ~1500 (158–258) | 6000 + 4000 |
| gate | none | temperature 0, seed 42 | — | yes | ~110 | 400 |
| story | none | temperature 0, seed 42 | — | yes | ~30 | 2000 |
| digest | none | temperature 0, seed 42 | — | yes | ~180 | 800 (the runaway guard) |
| masked_digest | none | temperature 0, seed 42 | — | yes | ~180 | 800 |
| rewrite | none | temperature 0, seed 42 | — | yes | ~840 | 6000 |
| calendar_ranker | none | temperature 0, seed 42 | — | yes | ~40 per event | 32000 |
| alert_ranker | none | temperature 0, seed 42 | — | yes | ~50 per alert | 16000 |
| probe | none | temperature 0, seed 42 | — | yes | ~60 | 1000 |

The API answers `model: gpt-6-luna` on every call, and `system_fingerprint` is
null on every call. The answered model is stamped per call (`scorer-calls`, and
from now on the outlook manifest). The quality report flags a change in it, in
`scoring_params` or in `prompt_version` against the previous week. On
2026-11-29 it flagged all three for every country, as it should.

Reasoning tokens are inside `output_tokens` and are also metered apart. Cache
hits are metered and billed at $0.01/1M. The scorer's 30k-token user turn is
mostly cached between calls: 1.30M of the 2a arm's 1.34M input tokens were
cache hits.

**Cache keys that did not cover the model (latent bugs):**

1. **The gate, story, digest, masked digest and rewrite calls.** Their cache
   version formulas hashed the spec tag, but the call fell back to
   `ModelSpec(DEFAULT_MODEL)` while the stamp read `DEFAULT_SPEC`. With an
   effort set, the stamp and cache version would have disagreed with the call.
2. **The census's `gate_cache_version`** used the model rather than the tag.
3. **The outlook's same-week check** (`_existing`) had no model check. A
   production row stays immutable whoever wrote it, and the check now says who
   did. An arm row is read for its own model only.
4. **`reconstruct` read cached digests under the prompt versions,** not the
   `*_cache_version` stamps, so a fallback rebuild of any week after 2026-11-09
   would have missed every digest.

No gpt-4o-era cache row was deleted.

Carry-forward: `questions_version` did not move, so levels carry across the
switch. Each carried question now records `carried_model`, and the carry log
records `model`.

## Part 2: how gpt-6-luna compares with gpt-4o

### 2a. The scorer on the six frozen masked payloads

Five production-mode merges per country, effort `low`, the promoted
instrument, against the step 5e gpt-4o references
(`measurements/step6/scorer_low/compare.json`).

| Line | gpt-4o (step 5e) | gpt-6-luna @ low |
|---|---|---|
| M1 worst `score_12m` SD (≤ 1.0) | 0.71 (US) | **0.548** (US; TW 0.447; PT KW HK RU 0): pass |
| Face validity | RU 56 > KW 40 > US 28 > HK 25 > TW 23 > PT 20 | RU 57 > KW 40 > US 26 > HK 25 > TW 21 > PT 19: pass |
| Quote-null | 4.2% (34/806) | 7.3% (51/698): pass (≤ 15%) |
| No-evidence nulls, title-only nulls | — | 0, 0 |
| Merges extended past 3 calls | 16/30 | **30/30** (k = 5 ×24, 6 ×4, 7 ×2) |
| Unparseable event dates | — | 0/158 (the promoted date sentence holds) |
| `score_3m` ≠ `score_12m` | 8/30 | 10/30 |
| Questions whose median level differs from the reference merge | — | 25 of 96 (US 11, PT 2, KW 2, HK 2, TW 4, RU 4), so 71 agree (74%) |
| `score_12m` median − reference | — | US −2, PT −1, KW 0, HK 0, TW −2, RU +1 |
| Ledgers − reference | — | US fri −3, ord −5; PT edge +14; KW edge +12; HK edge +12; TW fri −2, ord −3; RU ord +6 |
| Cost, latency per call | ~$0.029 ($0.60 for 5 merges at 4.1 calls), — | $0.00088 metered (cache hits at $0.01/1M), 10.1 s median, 491 reasoning tokens |

**Reading:** Luna at `low` passes every pre-set line the step 5e scorer
passed, with a tighter spread than gpt-4o's. But every merge needs the
extension, which costs 5.3 calls per merge against 4.1. The vote splits most
on F1, E1, F3 and F4. The `edge` ledger rises by 12–14 points wherever E1
answers 1 instead of 0, as on 11-09. `edge` is not in the composite.

**The settings rule:** the worst SD is 0.548, not above 1.0, so no `none` arm
was run. The scorer stays at `low`. (The 2026-11-09 `none` arm, on the old
prompt, had worst SD 1.095.)

**Noise floor:** gpt-6-luna's repeat rows are stored beside gpt-4o's as
`snapshot_diagnostic` kind `repeat`, model `gpt-6-luna`, variant
`step6-luna-low`. Its floor is a median spread of **0 points**, worst 1
(gpt-4o: 0.5, worst 2). `noise_floor()` now reads the repeat rows of the
scorer in force. A zero floor makes every move a direction call, so this goes
to `deferred.md` §26.

The canary's `gpt-6-luna@low` reference was re-frozen under the promoted
prompt from these merges (KW 40 in all five). On 11-29 it read 40 against 40.

### 2b. The relevance gate on Eli's 60 labels

Production gate prompt, `gpt-6-luna`, `none`, body mode, three passes
(`measurements/step6/gate.json`). The first pass partly read the 2026-11-09
Luna `none` verdicts from the cache (same version), so 120 calls were made, not
180.

| | gpt-4o-mini (adopted) | gpt-6-luna @ none |
|---|---|---|
| Agreement on the 46 non-examples | 40/46 (87%) | 38/46 (83%) |
| Recall on relevant | 33/34 (97%) | 31/34 (91%) |
| Flips across 3 passes | 0 | 1 (b12) |
| Cost of the run | $0.11 | $0.031 |

Disagreements with Eli (`measurements/step6/gate_disagreements.md`, ids only):

| id | country | example | Eli | gpt-6-luna | gpt-4o-mini | Luna's test |
|---|---|---|---|---|---|---|
| b07 | IN | | irrelevant | relevant | relevant | T4 |
| b08 | ES | | irrelevant | relevant | relevant | T1 |
| b12 | AU | | relevant | irrelevant | relevant | none |
| b17 | GR | | relevant | irrelevant | irrelevant | none |
| b18 | TR | yes | irrelevant | relevant | relevant | T1 |
| b19 | TR | | irrelevant | relevant | irrelevant | T1 |
| b25 | BE | | irrelevant | relevant | relevant | T1 |
| h13 | HK | | irrelevant | relevant | relevant | T1 |
| h20 | TW | | relevant | irrelevant | relevant | none |

**Reading:** six of the nine misses are gpt-4o-mini's too. Luna adds two
missed relevant articles (b12, h20) and one false admit (b19). Both lines that
were measured still pass: agreement ≥ 80%, recall ≥ 90%.

### 2c. Digests and masking on the reference articles

104 articles with bodies behind the six payloads (the brief said ~120)
(`measurements/step6/digest_none/digest_check.json`).

| | gpt-4o-mini | gpt-6-luna @ none |
|---|---|---|
| `body_quality` agreement | — | 86/104 (83%); the disagreements are mostly full → partial |
| Masked digests: gazetteer hits / regenerated / replaced by code | 187 / 70 / 118 | 181 / 67 / 94 |
| Rewrites: hits / replaced by code | not counted apart | 10 / 10 |
| Leaks after regenerate-then-replace | 0 | **0** (no hard stop) |
| Fallbacks | 0 | 0 |
| Digest length (mean characters) | 615 | 861 (+40%) |
| Cost | — | $0.083 |

Only the mean digest length is recorded, not the median the brief asked for.

### 2d. The outlook on the 15 stored payloads (nothing written)

The stored payload, exactly as sent, re-asked of Luna at `low` and validated by
the current validator (`backend/llm/step6.py outlook`,
`measurements/step6/outlook.json`). gpt-4o's 53 calendar-speech violations
(US 11-09, the class fixed on 11-09) are excluded.

| | gpt-4o | gpt-6-luna @ low |
|---|---|---|
| Violations over 15 | 11: modal band 9, unaddressed open item 1, unknown article id 1 | 6: modal band 6 |
| Median range width 4w / 12w | 2 / 4 points | 4 / 8 points |
| Direction 4w | up 9, flat 6 | flat 11, up 4 (same as gpt-4o on 10/15) |
| Direction 12w | up 11, flat 4 | flat 10, up 5 (same on 9/15) |
| Cost | — | $0.020; 93 reasoning tokens per call |

**Reading:** Luna writes twice-as-wide ranges and calls "flat" where gpt-4o
called "up". Both choices make range hits easier and direction hits less
informative. The first matured grades will show which reading holds.

### 2e. Identifiability (the probe now runs on Luna)

Probe on the six frozen masked payloads (`measurements/step6/probe/probe.json`).

| Country | gpt-4o-mini (step 5e) | Luna, publishers in | Luna, publishers removed |
|---|---|---|---|
| US | identified | identified 0.99 (midterms, the National Guard) | identified 0.99 |
| PT | not identified | identified 0.99 | identified 0.99 |
| KW | identified | identified 0.99 (Kuwait Times; the investment authority) | identified 0.99 (named institutions, Equate) |
| HK | not identified | identified 0.99 | identified 0.99 |
| TW | identified | identified 0.99 | identified 0.99 |
| RU | not identified | identified 0.99 (strikes on Ukraine) | identified 0.99 |

**Reading:** removing publishers removes an explicit giveaway: "Kuwait"
appeared in the KW payload only as a publisher name, 12 times. It does not
change one verdict. Luna has a newer knowledge cutoff, and it names every
country from the content. Masking still keeps names out of what the scorer
reads, but it does not stop this model identifying the country. Changing that
would change masking's scope, so it goes to `deferred.md` §26.

### 2f. The stored weeks, re-scored on Luna

`replay --model gpt-6-luna --params low --kind rescore`, from the database alone.
Production mode, own carry-forward, the promoted prompt. Each result is written
to `snapshot_diagnostic` kind `rescore` with its model stamp. `risk_snapshot`
was not touched. Cost $0.07.

| Country | 11-07 | 11-09 | 11-10 | `edge` |
|---|---|---|---|---|
| US | 26 → 27 (+1) | 28 → 27 (−1) | 31 → 28 (−3) | +20 on 11-07 |
| PT | 17 → 18 (+1) | 21 → 18 (−3) | 19 → 18 (−1) | +12 on 11-09 |
| KW | 40 → 40 (0) | 40 → 40 (0) | 41 → 40 (−1) | +12 |
| HK | 24 → 26 (+2) | 25 → 25 (0) | 25 → 25 (0) | +12 |
| TW | 20 → 22 (+2) | 21 → 23 (+2)* | 24 → 23 (−1) | +13 to +25 |

**The step the series takes at the switch:** `score_12m` moves −3 to +2 per
country-week, median 0. `edge` rises 12–25 wherever E1 answers 1. The
replayed series is flatter than the stored one (US 26/27/28 against
26/28/31).

**Rebuildability:**

- **11-10:** the exact bytes sent were read back from `scorer_input` (5 of 5).
- **11-07 and 11-09:** rebuilt from their parts. Every check passes except
  **TW 11-09\***: one masked digest misses because `article.title` was rewritten
  by a later fetch of the same URL ("- Bloomberg" → "- Bloomberg.com"), and the
  masked cache key hashes the title. That week is replayed and marked
  unverified.
- **09-25:** cannot be rebuilt (an older instrument, no `manifest.scoring`).

Two things were missing for a byte-for-byte rebuild from parts, and both are
stored or fixed from now on:

1. **The title as read.** The manifest's `selected` entries now carry it.
2. **Key order.** `jsonb` reorders the coverage blocks, so a payload rebuilt
   from the manifest differed from the one sent in key order alone. The payload
   now writes those blocks in sorted order.

On the 11-29 rows, a rebuild from parts alone is byte-identical to what was
sent for all five countries (Part 6).

## Part 3: the small fixes

1. **Legal badge:** the fix was already in (96b08e1). RU has no badge on
   2022-06-05 and has one from 2022-06-06. §25 line closed.
2. **Calendar importance:** a calendar item is multiplied by the feed's impact
   (High 1.0, Medium 0.6, else 0.3) and, with no question code, capped at 0.5.
   The constants are in `OUTLOOK_SCORING`, so `OUTLOOK_PROMPT_VERSION` moved
   to cd2eab6c. **Pass:** the US top five holds no calendar items; before, it
   held five. Because no calendar row has a question code, the cap also keeps
   High-impact releases (CPI) below every 0.65 development (§26).
3. **Publishers** are removed from the masked scorer payload and the masked
   outlook payload. They stay in the database, the named twin and the
   frontend. The census stamps `masked_publishers: false`, so a rebuild of an
   older week puts them back. Effect on the probe: none (2e).
4. **The 500-character wall floor:** a cleaned body under 500 characters reads
   as title-only, so selection drops and refills it. It is counted as
   `selection.wall_override`, with the digest's own label beside each article.
   On 11-29 it fired on US 1, PT 1, HK 2, TW 1. §17 closed.
5. **`_rank_ids_by`:** already deleted. §5 closed and the stale docstring fixed.
6. **Calendar coverage:**
   - **Billing:** one FMP call returns every country (2,115 rows, 137 codes, 90
     days), and the allowlist only filters, so widening it costs no fetch.
   - **The allowlist now holds all 48 roster countries.**
   - **The UK was silently dropped.** FMP writes it as `UK`, the allowlist key
     was `GB`, so every UK event had been thrown away; now mapped.
   - **Coverage stays thin for the test set.** FMP covers every roster country,
     but PT, KW and HK have only Low/None-impact rows, which the impact filter
     drops. TW has one Medium. Eighteen roster countries are Low/None only
     (§26).
7. **RU interest payments:** World Bank WDI's latest RU value is 2020, and the
   WB and IMF paths have nothing fresher.
   - **The rule:** a new per-series `max_age_years` (5 for
     `GC.XPN.INTP.RV.ZS`) drops a too-old series by the missing-value route.
   - **Who it drops:** RU (2020), EG (2015) and ID (2009); CN and PE (2021) stay.
   - **RU friction data score:** 44.9 → **59.4** (4 → 3 series). The 2020
     reading of 2.4% of revenue had been scoring near zero risk.
   - **EG** 68.8 → 58.4, **ID** 35.6 → 36.7. None of the three is in the test set.

## Part 4: the forecast ledger across the switch

A grade whose forecast week and realization week were scored by different
scorers (the `scoring_params` tag) is written `h-instrument` (or
`h-late-instrument`). Every reader matches the bare horizon exactly, so these
rows are excluded from the memo, the API track record, the calibration memo and
the export, as `-late` rows are. Each one carries both stamps, both prompt
versions and the measured 2f offset for its week. The report lists them in a
plumbing block.

The coverage block states the switch, "scorer switch on 2026-11-29:
gpt-4o-2024-08-06 → gpt-6-luna@low", and **35 pending forecast horizons** made
on gpt-4o that will grade as `-instrument`: the 20 gpt-4o outlooks × 2
horizons, less the five 09-25 4w grades already written as `-late`. The first production-matured grades on
Luna: 4w on 2026-12-27, 12w on 2027-02-21.

The outlook's trend block names the switch in `scorer_changes`, and a change
that spans it says so. It also carries the 2f offset, so the model does not
read the step as a move. It is in the outlook's `inputs_fingerprint`. No
prompt sentence was added.

## Part 5: the first Luna week, 2026-11-29

`etl --test-set` at git SHA 0f22069, dev. 5 of 5 scored, $0.2285 in total,
24 minutes. Canary KW 40 against 40. Changes are against the last gpt-4o week,
2026-11-10.

| | US | PT | KW | HK | TW |
|---|---|---|---|---|---|
| `score_12m` (change) | 31 (0) | 19 (0) | 43 (+2) | 28 (+3) | 23 (−1) |
| friction (data/news) | 32 (29.6/34.1) | 19 (19.7/19.1) | 33 (28.0/37.5) | 10 (6.2/14.6) | 24 (20.3/28.4) |
| order | 35 (28.7/41.7) | 24 (23.9/24.5) | 42 (39.3/45.3) | 27 (20.1/33.3) | 25 (14.9/35.8) |
| information | 22 (20.6/23.5) | 7 (2.9/10.3) | 66 (65.6/65.6) | 65 (66.8/63.9) | 14 (14.4/14.4) |
| edge | 32 (+13) | 27 (+12) | 36 (+12) | 10 | 0 |
| answered / carried, of 16 | 7 / 7 | 7 / 2 | 8 / 0 | 8 / 5 | 2 / 9 |
| calls, extended | 5, yes | 5, yes | 5, yes | 6, yes | 5, yes |
| quote-null / title-only dropped / wall | 2 / 3 / 1 | 1 / 4 / 1 | 0 / 0 / 0 | 1 / 8 / 2 | 0 / 5 / 1 |
| T5 selected | 0 | 0 | 2 | 2 | 0 |
| mask hits / regenerated / by code | 46 / 19 / 29 | 18 / 8 / 13 | 23 / 12 / 15 | 13 / 7 / 11 | 11 / 6 / 6 |
| cost (reasoning tokens) | $0.056 (1425) | $0.041 (1206) | $0.045 (3577) | $0.039 (3631) | $0.038 (1153) |

Headed text:

- **US:** 4 weeks, 32-36, up, with persistent order-related pressure from
  reported unrest, a government crisis and military threats.
- **PT:** 4 weeks, 18-22, flat. Housing protests and public-broadcasting
  concerns are balanced by modest inflation and supportive fiscal conditions.
- **KW:** 4 weeks, 44-49, up. Drone attacks at sites inside the country and a
  sanctions-linked currency fall are the clearest near-term pressures.
- **HK:** 4 weeks, 28-33, up. Sustained pressure against fire-related criticism
  and media, constrained by low friction and stable indicators.
- **TW:** 4 weeks, 24-28, up. Military activity around the country sustains
  external-threat pressure.

Top five watch items: all developments at importance 0.65 for US, PT, HK and
TW. KW has three open items (`measurements/step6/week_2026-11-29.json`).

**TW selected only 10 of 20 articles.** Luna's story check merged 37 relevant
articles into 21 stories. After 5 title-only drops and a wall, the
post-selection check set aside 6 more second tellings, and the pool was spent.
With 2 answered questions and 9 carried, the TW score rests mostly on
carry-forward this week (§26).

**48-country weekly cost on Luna:** $0.044 per country plus ~$0.01 of fixed
calls (canary, alerts, calendar) ≈ **$2.1 a week**. The last gpt-4o week cost
$0.28 per country, ≈ $13.5 a week at 48.

## Part 6: the dev database after the run

`backend/llm/db_audit.py` reads all twelve tables and writes
`measurements/step6/audit_<label>.json`: `pre` (before the run), `after`, and
`after_stamps` (re-run after the audit script's own fix).

**Clean:**
- **Schema:** `bootstrap.verify` all true, no drift, no column the code never
  writes.
- **Stamps:** every row since 11-09 carries git SHA, prompt and questions
  versions, model, params and cost. Each agrees with the code at its SHA.
- **Carry-forward:** 23 levels carried on 11-29, all from gpt-4o weeks 11-07 to
  11-10, each naming its model. None is past 70 days.
- **Rebuild:** this week's payload rebuilds from stored bytes and from parts
  alone, byte-identically, for all five countries.
- **Integrity:** no diagnostics or outlooks without a snapshot, no null or
  negative cost, no failed `run_ledger` rows since 09-25.

**Always null, by design:**
- `risk_snapshot.restricted_badge` (no test-set country is restricted).
- `run_ledger.error` (nothing failed).
- `country_outlook.lessons_version` (no memo until a production grade exists).
- `economic_calendar_event.actual` (§25: rows are pruned before the actual
  lands).

**Fixed this session (before → after):**

| Finding | Before | After |
|---|---|---|
| Rebuild from parts, byte-identical (latest week) | 0/5 (11-10: key order) | 5/5 (11-29) |
| Masked digest found on rebuild after a title rewrite | TW 11-09 misses | the title is kept in the manifest from 11-29 |
| `reconstruct` reads digests at the cache version | prompt version | `*_cache_version` |
| Same-day re-run | pays the scorer, then refuses | skipped before any spend |
| Outlook params and API model stamped | no | yes (from 11-29) |
| Calendar watch items open past expiry | US 28 | 0 (aged by the run) |
| Audit stamps check on the new SHA | unreadable | agrees (audit fix) |

**Reported, not fixed:** `deferred.md` §26.

## Raw outputs

All under `backend/measurements/step6/`:

- `smoke.json`
- `scorer_low/` (calls, merges, compare, references)
- `gate.json`, `gate.log`, `gate_disagreements.md`
- `digest_none/`
- `outlook.json`
- `probe/probe.json`
- `rescore.log`
- `calendar_coverage.json`
- `ru_interest.json`
- `etl_2026-11-29.log`, `week_2026-11-29.json`
- `audit_*.json`
- `spend.json`

# Step 7a: the switch's follow-ups

Written 2026-11-29, on branch `backend-update`, dev database only. Eli made the
calls on `deferred.md` §26, and this session carried them out: 8 changes, 5
items left alone, and two measurements. No production ETL ran. Models are
unchanged (`constants.MODELS`). `QUESTIONS_VERSION` and `PROMPT_VERSION` did
not move. Spend **$0.19 of the $5 cap** (`backend/measurements/step7a/spend.json`).
All raw outputs are under `backend/measurements/step7a/`.

## Where the brief and the repo disagreed

| Brief says | The repo, 2026-11-29 |
|---|---|
| The mapping goes in `constants` beside `FMP_CALENDAR_COUNTRIES` | That dict is in `backend/util/constants.py`; the map is there, and `OUTLOOK_SCORING` carries a copy so the version moves. |
| Compare against gpt-4o-mini's *stored* story clusters | The story check is never cached and had no version stamp. `manifest.same_story` keeps Luna's links only. One gpt-4o-mini call per country was made. |
| Report the outlook block for PT and KW on the 11-29 data | The fetch dropped Low rows, so none were stored. Today's FMP fetch (2026-11-29), held in memory, stands in. The fetch window is 14 days, so the block holds about two weeks of Low rows, not 90 days. |
| Add `started_at` to `run_ledger` | The column existed, nullable; 44 of 75 rows were NULL and were backfilled from `created_at`. |
| Readers of `run_ledger`: the supervisor, the quality report, the same-day guard, the forecast report | None of these reads it: the supervisor and the guard read `risk_snapshot`, the two reports only write. The readers are `db_audit` (stamps, run_ledger), `step6_week._cost` and the frontend's `fetchForecastReport`. All now take the latest `started_at`. |
| Thin pool: a second page of each theme query | Google News RSS has no paging. Results 11–20 means walking the same feed past the first 10 kept entries (`fetch_links.gnews_rss(skip=)`). |
| Thin pool fires on the eligible pool after the story check | TW 11-29 had 21 stories at that point, so the rule as written would not have fired. **Eli chose:** fire on fewer than 15 selected after settling. |
| 1,026 orphan articles | The audit treated the empty hash of a body-less article as a reference, so 727 body-less articles could never be orphans. Under the brief's criteria, 1,511 rows qualified. |
| Scheduled-event title = the cited article's real title | On the one open item it changed, the headline was not the event (see 3b). **Eli chose** the event text with placeholders filled. |

## Part 2a: Luna scores named and masked twins

The six step 5e twins, three production-mode merges each, on the production
scorer (gpt-6-luna at `low`, the production reasoning budget). The masked arm is
sent as production sends it (no publisher); the named twin keeps its publishers
(`twins/`, `twins_compare.json`).

| | masked − named `score_12m` (medians) | friction | order | information | edge |
|---|---|---|---|---|---|
| US | +1 (28 vs 26) | −3 | **+6** | 0 | **+13** |
| PT | 0 (19 vs 19) | 0 | 0 | 0 | **+14** |
| KW | 0 (40 vs 40) | −1 | 0 | 0 | **+12** |
| HK | +1 (26 vs 25) | +1 | +3 | 0 | −2 |
| TW | +1 (21 vs 20) | +2 | 0 | 0 | 0 |
| RU | +1 (56 vs 55) | 0 | +4 | 0 | 0 |

**The mechanism: E1 is a masking effect inside Luna.** Every `edge` gap is E1:
masked answers 1 and named answers 0 on US, PT and KW, citing the same
investment-inflow sentence. Step 6 read the E1 lift as Luna against gpt-4o;
on Luna's own twins, naming the country takes it away.

**Order on the US** is the other gap. Masked answers O1 1, O3 1 and O5 2 where
named answers null, 0 and null:
- **O1:** masked cites "The opposition, which won solid majorities of both chambers of Congress"; named gives no answer.
- **O3:** both cite the same sentence, "A federal judge on Wednesday granted a request by prosecutors to dismiss those charges", and level it 1 masked, 0 named.
- **O5:** masked cites "temporary airspace restrictions from November 7 to 11 due to military..."; named gives no answer.

Named, the evidence reads as less risky for the US. That is reputation read
into the evidence, in the direction of a reputable country. RU goes the other
way: O5 is 3 masked, 2 named, on the Kyiv assault.

**Decision:** every country is within 3 points on `score_12m` (worst +1), but
four ledgers are more than 5 apart (US order, and `edge` on US, PT and KW). By
the rule this goes to Eli as `deferred.md` §27. Masking stays.

## Part 2b: the story check

**Luna-only pairs.** Luna's clusters were rebuilt from each 11-29 manifest's
`same_story` links, pre- and post-selection. gpt-4o-mini's clusters come from
one call per country on the same relevant list and the same gate sentences
(`story_pairs.json`, `story_pairs_classified.json`). I classified each pair
from its titles and `what_happened`; this was not a blind check.

| | relevant | Luna stories | gpt-4o-mini stories | Luna-only pairs | different events |
|---|---|---|---|---|---|
| US | 37 | 32 | 32 | 1 | 0 |
| PT | 27 | 20 | 20 | 5 | **3** |
| KW | 38 | 20 | 21 | 1 | 0 |
| HK | 31 | 24 | 23 | 1 | 0 |
| TW | 37 | 21 (15 with post-selection) | 25 | 90 | 0 |
| **all** | | | | **98** | **3 (3.1%)** |

- **Different events (3, all PT):** the 2026-11-18 student march joined to three other occurrences in the housing-protest wave: the 11-02 US travel alert, the 11-22 cross-Europe protest day, and a later Lisbon march reported 11-25.
- **Same event:**
  - US: one USTR tariff decision and the reactions to it.
  - KW: one joint-commission meeting.
  - HK: one fire anniversary.
  - PT: the 11-01 rental-bill protest and its clashes, and the clearing of its camp.
  - TW: 83 pairs inside the 2026-11-28 local elections, 6 that tie the Section 301 list to the TSMC slide, and 1 drill reported twice.

**Decision: the story check stays as is** (3.1% ≤ 10%). TW's thin week was its
news: one election day filled 14 of its relevant articles. Two caveats for Eli:
- **The pair count is dominated by TW's single cluster.** Outside TW, 3 of 8 Luna-only pairs are wrong merges.
- **One judgment call decides the share.** The Changhua county race was counted as the same vote as the Taipei race. Counted as its own occurrence, 13 pairs flip and the share is 16%.

**Selection on 11-29, as stored:**

| | relevant | stories | set aside after selection | title-only / wall | selected | shortfall | full texts sent |
|---|---|---|---|---|---|---|---|
| US | 37 | 32 | 0 | 3 / 1 | 20 | 0 | 3 |
| PT | 27 | 20 | 0 | 4 / 1 | 16 | 4 | 3 |
| KW | 38 | 20 | 0 | 0 / 0 | 19 | 1 | 3 |
| HK | 31 | 24 | 0 | 8 / 2 | 16 | 4 | 3 |
| TW | 37 | 21 | 6 | 5 / 1 | **10** | 10 | 3 |

Full texts are three per country, the `FULL_TEXT_K` cap. That is the count the
§26 digest item asked for. Every country had at least three `full` bodies, so
the longer Luna digests did not cost any country a full text.

**Thin-pool rule (TW under 15, so added).** When the settled selection is under
`THIN_POOL_MIN = 15`, the rule:
1. fetches results 11–20 of each theme query, for that country only;
2. gates only the candidates page one did not hold;
3. re-runs the story check, selection and settling;
4. records `census.articles.selection.thin_pool`.

On TW's 11-29 candidates (`thin_pool_TW.json`), the replay reproduced the
stored 10. Then:
- **Extra fetches:** 6 theme queries, 50 items (information returned none), 40 of them new.
- **Extra gate calls:** 40. 14 were made in the completed run and 26 were cached by an earlier attempt that crashed after gating. 36 of the 40 were relevant.
- **Stories:** 21 → 43.
- **Final:** **20 selected**, shortfall 0, 2 second tellings set aside after selection.

## Part 3: the fixes

- **3a. Calendar items take a question code:**
  - **The map:** `util.constants.FMP_CALENDAR_QUESTION_MAP`, matched on whole words or phrases: CPI/inflation/PCE → F2, rate decision/central bank/monetary policy → F3, budget/fiscal/auctions/rating → F6, election/referendum → O2.
  - **The cap:** a coded item is not capped, and a High item is never capped. Coded calendar rows already open take their code on the next sighting.
  - **Pass**, on today's fetch: US CPI (Nov) is in the US top five at 0.73, and no Fed speech is.
  - **The cost:** the US five are now the Fed rate decision and four versions of one CPI release (CPI, CPI s.a., core MoM, MoM). Every 0.65 development is off the screen. A past-due High item with no code (Empire State, due 11-16) now reads 0.70 until it expires. Eli: report only, see §27.
- **3b. Published titles:**
  - **Schema:** `watch_item.title_masked` holds the model's text, which the outlook's history block reads back and the item id hashes.
  - **Published `title`:** the masked text with `[the country]` named and other placeholders dropped; a scheduled event adds its date. The cited article's real title is kept in `source.article_title`.
  - **Backfill:** 183 rows got `title_masked`; two open US titles gained their dates.
  - **Pass:** 0 `[` placeholders in `/api/outlook` for all five countries, and 0 in open `watch_item` titles. Plain phrases the model writes itself, such as "around the country", remain.
- **3c. Noise floor:**
  - **In use:** `noise_floor()` keeps `floor_12m` as measured (0) and adds `floor_in_use = max(measured, 1)`, per ledger too.
  - **Readers:** the ledger, the base-rate block and the outlook's phrase read the floor in use. The report's coverage block states measured 0, in use 1, and why.
  - **Re-grade:** none of the 10 stored grades (all 09-25 `-late`) changes under it.
- **3d. `run_ledger` keeps every attempt:**
  - **The key:** `(job_type, country_iso2, run_date, started_at)`, migrated in place after a CSV backup.
  - **Writers:** `write_ledger` defaults `started_at` to now and returns it; the run's open and close rows share it.
  - **Schema checks:** `drift()` and `bootstrap` now check primary keys (`verify_keys`).
  - **Pass:** a failed attempt then a retry on job `step7a-throwaway` left two rows, every reader picked the retry, and the rows were deleted (`ledger_retry.json`).
- **3e. Low rows, outlook only:**
  - **The rule:** a country with no High or Medium row in the window gets its Low rows in the outlook's block, each labelled "Low impact", with `calendar_status` saying so.
  - **Kept out:** the watch list skips Low; the ranker skips Low; the frontend pane reads High and Medium.
  - **PT block:** inflation YoY and MoM (11-30), unemployment (11-30), budget balance and industrial production (12-02), balance of trade (12-10).
  - **KW block:** M2 money supply and bank lending (11-30).
  - **Also:** HK and TW are Low-only in today's window too. No watch rows were created from them (`calendar_check.json`).
- **3f. Orphan articles:**
  - **Before:** 3,550 articles, 2,774 first seen before 2026-10-01.
  - **Kept:** 917 referenced by `llm_artifact`, 299 by a snapshot manifest, 47 named in a measurement file or doc.
  - **Deleted:** **1,511**, after a CSV backup. **After:** 2,039.
  - **Audit:** `db_audit` now ignores empty hashes. Its orphan count is 80: the 47 September rows named in files, and 33 from November.

## Part 4: the audit (`audit_pre7a.json` → `audit_after7a.json`)

| Check | Before | After |
|---|---|---|
| Schema verify, drift | ok, none | ok, none; **primary keys** now checked, all 12 match |
| `run_ledger` key | (job, country, date) | (job, country, date, started_at); 75 rows, none failed, no multi-attempt rows |
| Stamps | 0 disagree; 10 outlooks without params (pre-switch, left) | unchanged |
| Rebuild 11-29 from parts | 5/5 byte-identical | 5/5 |
| Watch titles with placeholders | TW 1 (a closed row) | TW 1 (closed); open rows 0 |
| Forecast ledger | 45 pending horizons, 35 across the switch | unchanged |
| Integrity: articles, orphans | 3,550, 1,026 (empty-hash bug) | 2,039, 80 |
| Diagnostics or outlooks without a snapshot, bad costs | none | none |

## The instrument step for the 2026-12-06 week

| Stamp | From | To | Why |
|---|---|---|---|
| `OUTLOOK_PROMPT_VERSION` | cd2eab6c | **c2118e28** | `OUTLOOK_SCORING` gains `calendar_question_map`, `calendar_cap_exempt_impacts`, `calendar_low_fallback` and `noise_floor_min` |
| `story_prompt_version` (census, new) | — | cead6cd3 | first stamp; the text is unchanged |
| `thin_pool_min` (census, new) | — | 15 | the retrieval rule; a thin country's payload changes |
| `PROMPT_VERSION`, `QUESTIONS_VERSION` | f51cb7e7, e018391f | unchanged | |

What to expect on 12-06:
- **Watch list:** coded calendar releases on the US screen.
- **PT, KW and HK:** Low-impact rows in their outlook blocks.
- **Direction calls:** flat within 1 point.
- **TW:** if TW is thin again, about 6 extra fetches and up to 40 gate calls, which costs cents.

# gpt-6-luna as the replacement model: the evaluation

Written 2026-11-09, on branch `backend-update`. Measured, not adopted: the
production model is unchanged and Eli decides.

**Why.** OpenAI retires `gpt-4o-2024-08-06` and `gpt-4o-mini-2024-07-18` on
**2027-01-14** (deprecations page, read 2026-11-09). Every model call in the
backend uses one of the two. OpenAI's named replacement for both is
`gpt-6-luna`. This page runs it through the same pre-set lines the current
models passed, role by role, under the production code paths.

**The answer in one line.** At reasoning effort `none`, gpt-6-luna passes the
gate, the digests, the masking and the small roles, and the scorer passes every
line but one: the repeat spread on Hong Kong is 1.095 against the 1.0 line
(five merges split between 25 and 27). At effort `low` it fails the gate's
recall and flip lines, and the scorer's spread fails the same way on Russia
(1.095: 56, 57, 59) with more nulls and more split votes. Under the pre-set
rule (the lowest effort that passes every line wins; if none does, stop and do
not try higher efforts without asking), **no effort is adopted by this page**.
Three mechanisms behind the differences are named in section 4; two of them
are contract gaps a one-line change would close, and that decision is Eli's.

Session spend: see `backend/measurements/gpt6luna/spend.json` (the whole
session, Parts A and B, stayed under $1 of the $5 cap).

---

## 0. State and ground rules

- Branch `backend-update`, tree clean, HEAD `cafbd0a` at the start.
- **Every place a model id is set** (each stops working on 2027-01-14):
  `util/pipeline.py` `SCORING_SPEC`/`SCORING_MODEL`; `llm/digest_engine.py`
  `DEFAULT_MODEL` (the mask engine shares it); `llm/relevance.py`
  `DEFAULT_MODEL` and `STORY_MODEL`; `llm/langchain_llm.py` `score_country`'s
  default; `llm/alerts_ranker.py` and `llm/calendar_ranker.py` `DEFAULT_SPEC`;
  `llm/outlook.py` `OUTLOOK_SPEC`; `llm/constants.py` `PROBE_MODEL`;
  `llm/payload_dump.py` `SCORING_MODEL` and `llm/payload.py` `count_tokens`
  (tiktoken encodings, local, keep working); `util/usage.py` price table; the
  measurement scripts (`step5e.py`, `scorer_measure.py`, `gate_bakeoff.py`,
  `blind_sample.py`) and `forecast_eval.REPEAT_SOURCE_MODEL` (a label only).
  The invariant test `test_the_scoring_model_is_named_once_and_dated` guards
  the literal in `pipeline.py`. The two rankers were unmetered; they are now.
- **The decision lines reused, unchanged** (steps 5b–5e are written up in
  `docs/scorer-checklist.md`, not `scorer-measurement.md`, which is step 5):
  - M1 repeat spread: worst `score_12m` SD over five masked merges per country
    **≤ 1.0** (step 5e: gpt-4o 0.71, pass).
  - Face validity: **RU highest, PT lowest or second lowest** over the medians.
  - Quote rule: **≤ 15%** of non-null levels nulled by the quote check (gpt-4o
    4.2% on the masked arm).
  - Leaks: **zero gazetteer terms in any payload sent** (`assert_clean` raises).
  - Gate, on the 46 not-example blind labels (`docs/deferred.md` §4): agreement
    **≥ 80%**, recall on relevant **≥ 90%**, **≤ 2 of 60 labels flip** across
    three passes (gpt-4o-mini: 40/46, 33/34, 0 flips in
    `measurements/step5/gate_recheck.json`).
  - M4: every 3-month gap traces to a dated event (report only here).
  - Digest and masking: **no numeric line was pre-set** in steps 5–5e. The
    census counters the pipeline keeps (failed, truncated retry, gazetteer hits,
    regenerated, replaced by code, fallbacks, payload leaks) are reported beside
    gpt-4o-mini's from the frozen payloads, and the step 5e probe is rerun.

## 1. What the API accepts (A1, `measurements/gpt6luna/a1_api.json`)

One real call per question, langchain-openai 1.2.2 on Chat Completions with the
production `build_checklist_schema`, strict.

| Question | Answer |
|---|---|
| `temperature=0` with effort `none` | Accepted. Also accepted at 0.7, so it is honoured, not ignored. |
| `temperature=0` with effort `low` | **Rejected**, HTTP 400 "only the default (1) value is supported". The spec drops `temperature` whenever an effort above `none` is sent. |
| `seed=42` | Accepted at every effort. A seeded repeat at `low` gave 16/16 identical levels; the repeat spread below is the real measure. |
| Reasoning effort | `reasoning_effort` on Chat Completions (`ChatOpenAI(reasoning_effort=...)`); `none`, `low`, `medium` (default), `high`, `xhigh`, `max`. No upgrade of langchain-openai was needed; its own temperature stripping only knows `gpt-5*`, so `ModelSpec` does it. The Responses API is not used. |
| Strict structured output | Works with the checklist, digest, masked-digest, rewrite, relevance, story, outlook and ranker schemas. |
| What the API reports back | `model` is `gpt-6-luna` on every call, no dated id. **`system_fingerprint` is null on every call.** There is nothing in the response that would show the model changing under its id; the canary (Part B) is the only guard. |
| Reasoning tokens | Billed as output and inside `output_tokens`; `output_token_details.reasoning` is now metered apart. At `none` they are zero. |
| Output ceiling | `max_tokens` is sent as `max_completion_tokens` and reasoning tokens count against it. At `low` the digest's 800-token ceiling was hit 5 times across 104 articles (the retry on a shorter slice recovered them); at `none` never. `ModelSpec.reasoning_budget` adds headroom when an effort is set. |
| Price | $0.10 in / $0.50 out per 1M, verified on the pricing page; cached input $0.01. Added to `usage.PRICES_USD_PER_1M`. |

**Plumbing.** `langchain_llm.ModelSpec` holds one role's model and request
parameters (temperature, seed, effort, headroom, endpoint); `make_client` builds
the client from the spec's fields, never from the model's name. Each role has
one spec (`pipeline.SCORING_SPEC`, `relevance.DEFAULT_SPEC`,
`digest_engine.DEFAULT_SPEC`, ...), the old `model=` keywords still work, and
gpt-4o runs exactly as before: its spec sends temperature 0 and seed 42 and no
effort, and its cache version strings are unchanged.

## 2. The table

gpt-4o / gpt-4o-mini figures are the stored step 5e and step 5 results on the
same frozen inputs. luna arms: 5 merges per country on the six frozen masked
payloads (US PT KW HK TW RU), production vote rule; gate three passes on the 60
labels; digests on the 104 article bodies behind the payloads, every call fresh.

| Role | Line | gpt-4o / mini | luna `none` | luna `low` | Pass |
|---|---|---|---|---|---|
| Scorer M1 | worst 5-merge SD of `score_12m` ≤ 1.0 | 0.71 (US) | **1.095** (HK: 25/27; US 0.45, TW 0.55, PT KW RU 0) | **1.095** (RU: 56/57/59; US 0.89, HK 0.84, PT 0.55, KW TW 0) | **both fail**, each by one country a hair over the line |
| Scorer face validity | RU top, PT bottom or second | RU 56 > KW 40 > US 28 > HK 25 > TW 23 > PT 20 | RU 57 > KW 40 > HK 27 > US 26 > TW 21 > PT 19 | RU 57 > KW 40 > HK 26 > US 25 > TW 21 > PT 20 | both pass |
| Scorer quote rule | ≤ 15% nulled | 4.2% (34/806) | 7.5% (60/796) | 3.8% (27/716) | both pass |
| Scorer validation | schema failures, nulls | 0 failed calls; events dropped: 41 date-not-in-article, 6 past | 0 failed of 145; **92 "unparseable date"** (every event lost, see §4) | 0 failed of 155; 96 "unparseable date"; 716 non-null raw levels against 796 at `none` (more nulls) | — |
| Scorer vote | extended past 3 calls | 16/30 merges, one to 7 | 26/30, two past 5 | 29/30, five past 5 | report |
| Scorer vs reference | per-question, ledger, composite | — | 12m: US −2, PT −1, KW 0, HK +2, TW −2, RU +1; 24 of 96 question levels differ; edge +12/+13 for US PT HK | 12m: US −3, PT 0, KW 0, HK +1, TW −2, RU +1; 29 of 96 differ; edge +14/+23/+12 for PT KW HK (E1 null or 1) | report |
| Scorer cost, time | per country, 5 merges | $0.60, (not timed) | $0.034, 191 s (7.9 s/call, 4.8 calls/merge) | $0.041, 294 s (11.4 s/call, 5.2 calls/merge, 412 reasoning tokens/call) | — |
| Gate | ≥ 80% on 46, recall ≥ 90%, ≤ 2 flips | 40/46 (87%), 33/34 (97%), 0 flips, $0.11 | 38/46 (83%), 31/34 (91%), 2 flips, $0.077 | 38/46, 30/34 (88%), 6 flips, 1 failed call, $0.076 | none **pass**, low fail |
| Digest | failed, ceiling retries | 0 failed on these payloads | 0 failed, 0 retries | 0 failed, 0 retries (named); 5 retries on masked | pass (no line) |
| Masked digest + rewrite | fallbacks, leaks before/after | fallbacks 0; hits 187 → all redacted; leaks 0 | fallbacks 2 of 104; hits 158, 60 regenerated, 91 by code; **leaks 0** | fallbacks 4; hits 93, 39 regenerated, 34 by code; leaks 0 | pass (leak line) |
| Probe (gpt-4o-mini, same as 5e) | identified / not | US KW TW identified; PT HK RU not | **identical** to 5e | US not, RU identified (0.6), others as 5e | report |
| Story check | succeeds, validates | 7 second tellings (TW, 2026-11-09) | 6 second tellings, 2 in common with the stored run | — | pass |
| Alerts ranker | succeeds, validates | 15 of 15 ranked | 15 of 15, same URLs; topic agrees 10/15, severity 11/15 | — | pass |
| Calendar ranker | succeeds, validates | 80 events scored | 80 scored, all in range, no empty rationale; mean abs difference from the stored gpt-4o importance 0.205; FMP-high mean 0.67, FMP-low 0.00 | — | pass |

## 3. Costs and the series

**Projected weekly cost for 48 countries**, from this session's measured
tokens (scorer 8.4k in / 1.2k out per call at `none`, 4.8 calls per merge; gate
3.8k in / 95 out per candidate, ~50 candidates; digests, masked digests and
rewrites $0.013 per country):

| Role | today (gpt-4o / mini) | luna `none` |
|---|---|---|
| Scorer | ~$5.7 | ~$0.33 |
| Gate | ~$1.7 | ~$1.0 |
| Digests, masking, rewrites | ~$0.9 | ~$0.6 |
| Total of the three | ~$8.3 | ~$2.0 |

The outlook, the story check and the rankers are small either way and were
not projected. At `low`, reasoning adds roughly 500 tokens per scorer call and
40 per digest call: a few cents a week, but slower (11 s per scorer call).

**What would change in the series if adopted.** A switch is a step
(`scoring_model`, `gate_model`, `digest_model` all move at once), and the
stamps added in Part B (`scoring_params`, `scorer_input_sha256`) mark it. The
measured deltas on the same evidence: composites move by −2 to +2 points,
ledgers by up to ±6 except `edge`, which rises 12–13 points for three of six
countries on one question (E1). Twenty-four of ninety-six question levels
differ from the gpt-4o reference merge, in both directions. The gate admits
slightly fewer articles (31 of 34 relevant against 33). Digests are ~45% longer
(949 vs 618 characters), so payloads grow, and luna calls 16 of 104 bodies
`partial` where gpt-4o-mini called them `full`, which changes which articles
are read in full. Because no dated snapshot exists and the API reports no
fingerprint, the weekly canary is the only way to see the model change after a
switch.

## 4. What is behind the differences

1. **Event dates.** The prompt asks for "the date" and never names a format;
   gpt-4o wrote ISO by habit, luna writes "January 1, 2027", and the validator's
   parser accepts ISO only. So 92 of 145 calls lost every scheduled event, the
   3-month gap never appears (0 merges with a gap, against 8 for gpt-4o), and the
   watch list would receive no events. This is a contract gap, not a model
   fault: a date pattern in `SCHEDULED_EVENT_SCHEMA` or a wider parser closes
   it. Either is a scorer-rules change (new `prompt_version` or `validate`
   behaviour), so it was not made here.
2. **E1.** Luna answers E1 (the first edge question) 1 where gpt-4o answered 0
   for US, PT and HK, which alone lifts their `edge` ledger by 12–13 points. The
   edge ledger is never in the composite, so the composites moved far less.
3. **Split votes.** 26 of 30 merges needed more than three calls (gpt-4o: 16),
   so the instrument spends 4.8 calls per merge instead of 4.1 and the HK spread
   that failed M1 comes from two plurality outcomes a point apart. The vote rule
   was left as it is.
4. **Body quality.** Luna's digest judges a body `partial` more readily. The
   digest decides which bodies are read in full; this moved the full-text set
   for most countries in the rebuilt payloads and is a second-order change to
   the evidence.

## 5. Part B: can a stored week be replayed through another model?

The audit, against the code and the fifteen stored rows in dev (2026-09-25,
2026-11-07 and 2026-11-09, five countries each; the brief said two weeks and
ten tables, the database has three dates and twelve tables).

| # | Item | Finding | Fix (built this session) |
|---|---|---|---|
| 1 | The exact scorer input | **Not stored.** `payload_fingerprint` hashes indicator ids and article links, never the sent bytes; `reconstruct` checked that the parts exist. Test: `reconstruct.rebuild_payload` rebuilt all 10 November rows from the record alone; the recomputed fingerprint matched the stamp on every row, the ids matched, every digest was found at its stamped version, the token count was within 3% (KW: 5228 rebuilt vs 5228 stamped), the masked fallbacks equalled the run's and no leak survived. The five 2026-09-25 rows are an older instrument (no `manifest.scoring`) and cannot be rebuilt. | The run now stores the user turn as sent, content-addressed (`llm_artifact` kind `scorer_input`, ~27 KB per country-week) and stamps `scorer_input_sha256`; the scorer asserts it sent those bytes. Old rows: rebuilt on the fly and marked `rebuilt`, never stamped as if sent. |
| 2 | The prompt text | **Only the hash.** Recoverable through `git show <git_sha>:backend/llm/constants.py` without a checkout, and only if the hash reproduces. | Kind `prompt`, keyed by `prompt_version`, written once per run. Backfilled for the two November versions (hash reproduced from git); the 2026-09-25 version does not reproduce (the hash formula at that commit differs) and is listed as not backfillable. |
| 3 | Every raw scorer call | **Not stored**: `manifest.scoring.merge.votes` keeps the levels per call only. | `snapshot_diagnostic` kind `scorer-calls` per country-week: each call's answer, raw levels, violations, counts, tokens, the model the API answered as, its fingerprint, plus the merge record (~35 KB compressed). Old rows: not backfillable. |
| 4 | The full candidate pool | **Stored but not enough.** Every candidate is in `gate_labels` (label, reason, test, ledger, themes) and every URL has an `article` row, but non-selected candidates carried no body hash and up to 13 stored versions of one URL (TW) make the gated body ambiguous. | Every `gate_labels` entry now carries `content_sha256`. The gate replay on old rows reads the latest stored body and says it is approximate. |
| 5 | Artifact cache keys | **Confirmed gap.** Digest, masked-digest and rewrite versions excluded the model; with `ON CONFLICT DO NOTHING` a replay would be served the old model's digests and its own dropped. Relevance had the model, not the effort. | The three versions hash the spec tag (`model` or `model@effort`); the relevance version hashes the tag too. gpt-4o-mini's version strings are byte-identical, so nothing in production misses. Stamped as `*_cache_version` in `census.versions`. |
| 6 | Request parameters | Only `seed` was stamped; temperature, effort, endpoint and the API's reported model and fingerprint were not. | `scoring_params` stamp (immutable, in `STAMPED_FIELDS`), `scoring_params`/`gate_params`/`digest_params` and `libraries` in `census.versions`, the reported model and fingerprint per call in `scorer-calls`. Backfilled on all 15 rows from the code at their SHAs. |
| 7 | Carry-forward | A replay must run a country's weeks in date order and carry its own answers. | `replay` feeds `combine` its own earlier diagnostic rows, never the stored model's; the 2026-11-09 replays show levels carried from the 2026-11-07 replays. |
| 8 | Everything else | Exposure cards: hashed and in git at `git_sha`. Legal badge: stored per row; two bugs fixed in their own commit (0 of 15 rows differ). Structural facts: in the payload but not hashed. Data scores: in `manifest.scoring`. `country.query_name`: fetch-time only. | `structural_facts_version` stamped in `census.versions` and checked by the rebuild. |

**Storage added per country-week** (measured on the 2026-11-09 rows): scorer
input ~27 KB, raw calls ~35 KB compressed, pool hashes ~3 KB; the prompt is
~5 KB once per version. About 65 KB per country-week, **~165 MB a year for 48
countries**, against ~27 KB per manifest today.

**The replay, proven on the stored weeks.** `replay --model gpt-6-luna
--params none --countries US PT KW HK TW --from 2026-11-07 --to 2026-11-09`:
10 weeks, 48 calls, $0.07, every input rebuilt and checked, results in
`snapshot_diagnostic` kind `replay` variant `none`. Composite deltas against
the stored gpt-4o rows: US +1/−1, PT +1/−2, KW 0/−1, HK +2/0, TW +2/+2; the
`edge` ledger +12 to +25 on every 2026-11-09 row (E1 again); the 2026-11-07
rows are marked `PROMPT DIFFERS` because they ran under the previous prompt.
`--role gate` on US 2026-11-09: 47 candidates, label agreement 41/47, 34
relevant stored against 30 now, $0.02. The canary ran once with the production
gpt-4o spec: Kuwait 40 against reference 40, k=3, $0.075, one `canary` row and
one ledger row.

**Not done.** Raw calls and exact bytes for weeks before 2026-11-09 (not
recorded then); the prompt text for 2026-09-25; a digest replay role; the
2026-09-25 rows in any replay.

## 7. 2026-11-10: the event-date fix and the scorer re-measured once

**Conclusion, by the pre-set lines and nothing else: gpt-6-luna is not adopted
for the scorer.** The repeat-spread line fails: worst `score_12m` SD over five
merges is **1.304** against 1.0, on Hong Kong (merges at 25, 26, 27, 28). Face
validity and the quote rule pass. No other effort, wording or voting rule was
tried.

**The fix (commit `630353b`).** A candidate instrument beside production
(`constants.CANDIDATE`): the SCHEDULED EVENTS section gains one sentence,
"Write the date as YYYY-MM-DD.", and the event schema's `date` carries the
pattern `^\d{4}-\d{2}-\d{2}$`. Both `gpt-4o-2024-08-06` and `gpt-6-luna`
accept that pattern and `format: date` under strict structured output (one
real call each, `remeasure/date_constraint.json`); the pattern is used because
it says exactly what the validator reads. The validator stays ISO-only.
Production's `prompt_version` is unchanged (`PRODUCTION.prompt_version ==
PROMPT_VERSION` is asserted at import); the candidate's is `f51cb7e7fde6…` and
the harness selects it with `--instrument candidate`. The weekly run that
happened to execute during this session (2026-11-10, five test countries)
scored under the production prompt, as intended.

**It closed the gap.** Unparseable dates: **0 of 150** luna calls (was 71 of
145) and 0 of 74 gpt-4o calls. The events the validator still drops are the
standing evidence rule, not the format: "date not in article" (the cited
article does not write that date) and "past".

### The scorer re-measured: gpt-6-luna, effort `none`, candidate instrument, 5 merges × 6 countries

| Line | Limit | 2026-11-09 (production prompt) | 2026-11-10 (candidate) | Pass |
|---|---|---|---|---|
| Worst `score_12m` repeat SD | ≤ 1.0 | 1.095 (HK 25/27) | **1.304** (HK 25/26/27/28; TW 0.45, RU 0.45, US PT KW 0) | **fail** |
| Face validity | RU top, PT bottom | pass | RU 57 > KW 40 > HK 27 > US 26 > TW 20 > PT 19 | pass |
| Quote rule | ≤ 15% nulled | 7.5% (60/796) | 3.0% (26/881) | pass |

| Also reported | 2026-11-09 | 2026-11-10 |
|---|---|---|
| Calls with an event dropped, of total | 71/145 (unparseable 71; 116 of 191 events) | 25/150, all "date not in article" (25 of 153 events); unparseable **0/150** |
| Merges extended past three calls | 26/30 | 29/30 (k: 5 ×27, 6 ×2, 3 ×1) |
| `score_3m` ≠ `score_12m` | 0/30 merges | 5/30 merges, all US, difference −3 each (gpt-4o reference: 8/30 across countries) |
| Cost and seconds per country (5 merges) | $0.034, 191 s | $0.035, 185 s (7.4 s/call, 5.0 calls/merge, 8.5k in / 1.1k out) |
| Projected weekly scorer cost, 48 countries | ~$0.33 | ~$0.34 (gpt-4o: ~$5.7) |

Where the split votes live, counted over the 29 extended merges (the question's
calls disagreed): O3 12, F2 11, O5 11, E1 11, F1 10, F3 10, F6 10, O6 8, F5 7,
F4 6, O2 4, O4 3, O1 2, I1 1. Reported, not acted on.

Agreement with the frozen gpt-4o references is as before: composites US −2,
PT −1, KW 0, HK +2, TW −3, RU +1; `edge` +12/+13 for US, PT, KW and HK (E1);
26 of 96 question levels differ.

### Step 3: gpt-4o on the candidate instrument, 3 merges × 6 countries

Five merges projected $4.26 on its own, over the cap, so three were run
(projected $2.55, actual $2.14, 74 calls). Every line passes: worst SD 0.577
(US 29/30, TW 25/26), RU 57 > KW 40 > US 30 > HK 25 = TW 25 > PT 20, quote
nulls 1 of 485. Unparseable dates 0 of 74; 40 of 79 events dropped by the
evidence rule (26 not in article, 14 past), as the step 5e arm had. Composite
medians against the references: US +2, TW +2, RU +1, PT KW HK 0. Questions
whose level differs from the reference merge in more than one of the three
merges: US F6, O3, O6; TW O3, O5; RU F3; none for PT, KW, HK. These are the
questions the step 5e vote already split on, so the wording did not move
gpt-4o beyond its own vote noise. 9 of 18 merges extended (step 5e: 16 of 30).

### Spend and outputs

This session: $2.38 of the $4 cap (`remeasure/spend.json`): probes $0.03, luna
arm $0.21, gpt-4o arm $2.14. The 2026-11-10 weekly run that ran during the
session ($1.41) is production's own. Raw outputs under
`backend/measurements/gpt6luna/remeasure/`: `date_constraint.json`,
`luna_none/` and `gpt4o/` (`calls/`, `merges/`, `compare.json`), the score
logs and `spend.json`. The step 5e inputs and references are untouched.

## 6. Raw outputs

Under `backend/measurements/gpt6luna/`: `a1_api.json`; `none/` and `low/`
(`calls/`, `merges/`, `compare.json`, `digest_check.json`, `probe.json`, the
rebuilt `payload_<iso2>.json` with luna's masked text, `score_*.log`,
`digest_*.log`); `gate.json` and `gate.log`; `small_roles.json`;
`legal_badge_diff.json`; `audit_rebuild.json`/`.txt`; `spend.json`. The step
5e inputs and references in `backend/measurements/step5e/` were not touched.

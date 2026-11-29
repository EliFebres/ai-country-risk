# Series integrity

**For the reader in three years.** This document says what must not change
silently, how to tell whether two stored weeks are comparable, and what the
instrument's known limits are. If you are about to change something in the first
list, add a dated entry to *Steps in the series* at the bottom — that is the
whole point of the page.

Written 2026-09-23, at week one.

---

## 1. What must never change silently

Each of these is a **stamped field** on `risk_snapshot`. A change to any is a
*step in the series*: weeks either side of it are not directly comparable, and
the change gets a dated entry below.

The stamps are immutable by construction. `data_upsert/store.py` refuses an
upsert that would alter one on an existing row and logs both values. This is not
politeness — the previous incarnation of this project lost its ability to
identify affected rows because a later commit quietly restamped a `git_sha`, and
by the time anyone looked there was no way to tell which weeks were involved.

| What | Stamped as | What happens to the series |
|---|---|---|
| **Scoring model** | `scoring_model` | Step. Different models disagree by more than a typical week's move. |
| **Scoring prompt and output schema** | `prompt_version` (hash of the prompt text plus `SCHEMA_VERSION`, the hash of the schema's shape with article ids abstracted) | Step. Both the wording and the schema's shape moved scores on the old instrument. Each call's schema lists that call's article ids, so the schema text differs by article count while the stamp does not. |
| **Gate model** | `gate_model` | Step. The gate decides what the scorer reads; a different gate is different evidence. |
| **Digest model** | `digest_model` | Step, smaller. Digests are extractive, but the scorer reads them rather than the articles. |
| **Payload shape** | `payload_fingerprint`, `payload_tokens` | Step. Adding or removing a block changes what the model weighs. |
| **Selection rule** | `manifest.selected`, and the code at `git_sha` | Step. Which twenty articles are chosen is the evidence. |
| **Retrieval queries** | `git_sha`; `country.query_name` for the name | Step. The six theme queries and a country's query name both determine the pool. Hong Kong went from 1 article to 60 on a query-name change alone. |
| **Source mix** | `article.source_system` | Step if a new source is added; the pool's composition changes. |
| **`as_of` lags** | `indicator_series.as_of_scheme`, `util/vintage.py` at `git_sha` | Step. A changed lag moves every staleness figure and therefore the freshness weighting. |
| **Request parameters** (added 2026-11-09) | `scoring_params`: the model id, temperature, seed, reasoning effort and endpoint as one string, plus `manifest.census.versions.scoring_params` | Step. A reasoning model answers differently at each effort; the same id with a different effort is a different instrument. |
| **The exact scorer input** (added 2026-11-09) | `scorer_input_sha256`, the sha256 of the user turn as sent, kept whole in `llm_artifact` (kind `scorer_input`, version = `prompt_version`) | Not a step by itself; it is what makes a replay byte for byte. Rows before 2026-11-09 have no stamp and are rebuilt from the manifest instead (`reconstruct.rebuild_payload`), with the rebuild checked against the fingerprint, the token count and the gazetteer. |

**Not a step:** a country's underlying data being revised. `indicator_series`
keys on `as_of`, so a revision arrives as a new row and the old score remains
readable against the numbers as they stood.

### What else the record keeps, since 2026-11-09

The audit for the model replacement (`docs/gpt-6-luna-evaluation.md`) found
four things a replay would need that the record did not hold. Each is now
written by the weekly run; none changes a stamp that already exists.

- **The prompt text**, content-addressed: `llm_artifact` kind `prompt`,
  `content_sha256 = prompt_version`, payload = the checklist prompt, the schema
  template, the scoring constants and the questions version. Written once per
  version; before this the text lived only in git at `git_sha`.
- **Every raw scorer call**, not only the merged answer: `snapshot_diagnostic`
  kind `scorer-calls`, `model` = the scoring model, `variant` = its request
  tag, payload = each call's answer, violations, counts, token usage, the model
  id the API answered as and its system fingerprint, plus the merge record.
  `manifest.scoring.merge.votes` keeps only the levels per call.
- **The candidate pool with body hashes**: every entry of
  `manifest.census.articles.gate_labels` now carries `content_sha256`, so a
  gate replay reads the body the gate read even when the URL was stored again
  later with a different body.
- **The cache key carries the model**: the digest, masked-digest and rewrite
  caches hash the model tag (`model`, or `model@effort`) into `version`, as the
  relevance cache already did. A digest another model wrote is never served as
  this one's, and a replay never overwrites the production digests. The
  versions in use are stamped as `digest_cache_version`,
  `masked_digest_cache_version` and `rewrite_cache_version` in
  `census.versions`; rows written before carry the old versions and stay
  readable by them.

Also stamped in `census.versions`: `structural_facts_version` (the payload's
first block was not hashed before) and `libraries` (langchain-openai, openai).

### Replaying a stored week

    python -m backend.main replay --model gpt-6-luna --params none \
        --countries US PT --from 2026-11-07 --to 2026-11-09 --cap-usd 1

Reads the database only. Each country's weeks run in date order; the replay
carries its own answers forward, never the original model's. The input is the
stored `scorer_input` when the row stamps one, else the rebuild. Rows go to
`snapshot_diagnostic` kind `replay` under the model and the parameter variant;
`risk_snapshot` is never written. The command prints per-question level
differences, ledger and composite differences, and the two series side by
side. `--role gate` re-classifies the stored pool instead and reports label
agreement (kind `replay-gate`). A digest replay is not built: its inputs are
stored, but it only means something chained into a scorer replay.

### The canary

The production scorer has no dated snapshot (OpenAI publishes none for
`gpt-6-luna`, and its API reports no system fingerprint), so the same id can
change without any stamp moving. Every weekly run re-scores one frozen payload
(Kuwait, step 5e) with the production settings and compares the merged
`score_12m` with the reference merges (`backend/llm/canary.py`). A difference
beyond the instrument's measured repeat spread (one point: the worst five-merge
SD, rounded up) prints a WARN line in the run summary and is recorded in
`snapshot_diagnostic` kind `canary` and in `run_ledger` as job `canary`. It
never stops the run. After a model switch, re-freeze the reference under the
new model (`python -m backend.llm.step5e reference --model ... --out-dir ...`)
so the canary measures drift of the live model and not the migration delta.

### Retirement of gpt-4o

OpenAI retires `gpt-4o-2024-08-06` and `gpt-4o-mini-2024-07-18` on
**2027-01-14** (deprecations page, read 2026-11-09). After that date neither can
be asked again, so the stored answers, raw calls and inputs are the only
baseline those models will ever have. Anything wanted from them as a reference
for the replacement has to be in the database before then.

Production moved off both on **2026-11-29** (step 6, `docs/model-switch-luna.md`).
The gpt-4o-era cache rows are kept as that model's record.

## 2. Are two stored weeks comparable?

Compare these fields and **nothing else**. If they all match, the two weeks are
the same instrument and the difference between them is the country.

```sql
SELECT run_date, prompt_version, scoring_model, digest_model,
       gate_model, git_sha
  FROM risk_snapshot
 WHERE country_iso2 = 'PT'
 ORDER BY run_date DESC;
```

`payload_fingerprint` is a stricter test and answers a different question: two
rows with the same fingerprint read *the same evidence*, which is what a repeat
measurement needs. Across two different weeks it will always differ, and that is
correct.

Do not compare on `evidence_coverage`, on the scores themselves, or on row
counts. Coverage moving is a fact about the week, not about the instrument.

## 3. Known limits, as of today

**These are inherited claims, not measurements on this instrument.** They are
written down so nobody quotes the scores more precisely than they deserve, and
the measurement session replaces each with a number.

- **The grid is coarse.** Composite scores take roughly nine distinct values in
  practice, so a week-to-week move under about five points is grid noise rather
  than a change in the country.
- **Repeat spread was up to 17 points** on a single anchor at real payload size
  on the *old* instrument. It has **not been measured on this one**. Until it is,
  assume a re-run of the same week can move the composite by more than a typical
  weekly change.
- **The score falls with article count**, about 0.4 points per article removed.
  Measured once, never replicated. If it holds, a country with a thin week is
  scored slightly lower for being thin, which is a bias and not a finding.
- **The no-round-numbers rule holds for composites and not for ledgers.**
  Measured 2026-09-22 across 48 countries: `score_12m` 8% multiples of five,
  `score_3m` 6%, `friction` 27%, `order` 71%, `information` 71%, `edge` 88%,
  against a 20% chance baseline. Ledger scores are coarser than they look.
- **Two ledgers run thin.** `information` resolves 2 indicators and `edge` 3,
  against 4 each for `friction` and `order`. Taiwan resolves almost nothing from
  any panel source and scores on curated series alone.

## 4. Design intent, so nobody undoes it

- **Integers are stored, 0–100, as the model returned them.** No bands, no
  rescale to 0–1 at write. Bands are a display decision for the front end, and a
  float is a conversion the reader can do. The reverse is not true: a stored band
  cannot be turned back into a number.
- **A four-week average is the smoother series for analysis, derived at read
  time.** Given the grid coarseness above, the single-week integer is noisier
  than it looks. Average it when analysing; do not store the average.
- **Nothing is compressed at write.** The manifest keeps the whole evidence
  list, `indicator_series` keeps the full five-year history rather than the
  latest value, and rejected articles keep their labels and reasons. Storage is
  cheap; a question you cannot answer later because the row was trimmed is not.
- **Absence is absence.** An indicator with no observation is omitted and named
  in the census, never written as zero. A zero reads as reassurance.
- **The census travels with the score.** It is in `risk_snapshot.manifest`, not
  a separate table, because a table joined to the score by nobody is a table
  nobody reads.

## 5. Steps in the series

**None yet. This is week one.** This page was written on 2026-09-23, but
week one actually ran on **2026-09-25**, at git SHA **`37dd309`**, against the
dev database (`neondb` on `ep-round-brook-b5w0nzpy`). The 2026-09-23 attempt
wrote no snapshots: every country it reached failed on the write, and it was
interrupted after nine. Week one covers five countries (US, PT, KW, HK, TW),
not the full roster.

When a step happens, add a row: the date, what changed, which stamped field
records it, and whether weeks either side can be compared at all.

| Date | What changed | Stamped field | Comparable across? |
|---|---|---|---|
| 2026-11-29 | Every model call moved to `gpt-6-luna` (scorer and outlook at effort `low`, every other role `none`), and the scorer's prompt gained "Write the date as YYYY-MM-DD." with a date pattern in the event schema (the 2026-11-09 candidate, promoted). The questions did not change. Publishers left the masked payloads, a body under 500 characters reads as title-only, and RU's interest series drops out as too old. | `scoring_model`, `scoring_params` (`gpt-6-luna@low;...`), `prompt_version` 77c78687 → f51cb7e7, `gate_model`, `digest_model`, `outlook_model`; `questions_version` unchanged | Not directly. The step was measured by re-scoring every rebuildable stored week on the new scorer (`snapshot_diagnostic` kind `rescore`): `score_12m` moves by −3 to +2 per country-week; the `edge` ledger rises 12–25 where E1 answers 1. Carry-forward continues across the step (same questions), and each carried level names the model that produced it. Forecasts made before the step and realized after it are graded `-instrument` and excluded (docs/model-switch-luna.md). |

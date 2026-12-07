# The model benchmark

Run it before switching the scorer's or the gate's model (or effort). **It costs money**: about $0.34 at gpt-6-luna prices, printed before any call.

```
python -m backend.main benchmark --model <id> [--effort <level>] [--gate-effort <level>] [--cap-usd 1.0]
python -m backend.main benchmark --model <id> --effort low --project-only     # the projection, no call
```

`--effort` is the scorer's reasoning effort, and the gate's too unless `--gate-effort` says otherwise (production runs the scorer at `low` and the gate at `none`). Every other request parameter is production's (`models.MODELS`). The model must have a price in `util/usage.py`, or it is refused before anything else. Only `OPENAI_API_KEY` is needed: the benchmark never opens a database connection (it is refused, not just avoided) and never reads or writes a model-output cache.

## What it measures

Both halves are read against the production instrument's own numbers on the same inputs, `fixtures/baseline.json`.

**Scorer.** Five production-mode merges (the vote in `combine.run_scoring`: 3 calls, 5 if any question splits, up to 7 on a tie) on each of the six frozen masked payloads (US, PT, KW, HK, TW, RU), compared with the gpt-6-luna@low references:
- `worst_sd`: the largest standard deviation of `score_12m` over a country's five merges.
- `face_validity`: the countries ordered by median `score_12m`.
- `quote_rule`: the share of non-null levels the validator nulled because the quote was not in a cited article.
- `failed_calls`, `failed_merges`.
- Per country: `questions_agreeing` (of 16, the modal level equals the reference's), `delta_12m` (median minus the reference median), and the per-question levels.

**Gate.** `gate.classify` in the production input mode (`body`) on the 60 hand-labelled articles: agreement on all 60, and agreement and recall on `relevant` over the 46 that are not among the prompt's worked examples (`gate.EXAMPLE_IDS`).

## Reading the report

`reports/<model>_<effort>[_gate-<effort>]_<date>.json` holds everything, and the `.md` beside it holds the summary lines. Gate verdicts are stored as codes and labels by article id, never next to a title.

"Pass" meant this when production moved to gpt-6-luna (2026-11-28):
- worst SD ≤ 1.0 (baseline 0.548);
- face validity: RU highest, PT lowest or second lowest (baseline RU 57 … PT 19);
- quote rate ≤ 0.15 (baseline 0.073);
- no failed call or merge;
- gate no worse than baseline: at least 51/60, and at least 38/46 with recall at least 0.912 (31/34).

`pass` in the report is all of these. A difference from the reference is not by itself a failure: the references are another model's answers, and `delta_12m` and the per-question levels are what a switch is argued from.

## After a switch: the canary

The weekly canary (`llm/canary.py`) needs a reference for the new scorer's tag (`<model>@<effort>`). Each country's `scorer.per_country.<ISO2>.reference` in the report is already in the shape of a `reference_<iso2>.json`. Save Kuwait's as a new file under `fixtures/`, add an entry for the tag to `canary.REFERENCES` (payload `step5e/payload_KW.json`, the new reference file, a tolerance in points), and re-record the behaviour freeze's `version.canary.references` key with a reason. No command does this; [docs/operations.md](../../docs/operations.md#running-the-benchmark-when-a-model-changes) has the steps.

## Fixtures

The folders under `fixtures/` keep the layout of the measurement folders the files were copied from, which are kept at the git tag `v2-research-archive`:

| file | what it is | read by |
|---|---|---|
| `step5e/payload_{US,PT,KW,HK,TW,RU}.json` | the six frozen masked payloads (2026-11-08) | benchmark, canary (KW), noise-floor loader, freeze test |
| `step5e/reference_KW.json` | the gpt-4o reference | canary |
| `step5e/merges/new_masked_*.jsonl` | the gpt-4o merges | noise-floor loader (`forecast.noise.MERGES_DIR`) |
| `conflict/scorer_low/reference_*.json` | the gpt-6-luna@low references under the instrument with the conflict and investability readings (2026-12-07, from a benchmark report) | benchmark, canary (KW), freeze test |
| `step6/scorer_low/reference_*.json` | the gpt-6-luna@low references before those readings (2026-11-28) | noise-floor test |
| `step6/scorer_low/merges/new_masked_*.jsonl` | the gpt-6-luna@low merges | noise-floor loader (`forecast.noise.LUNA_MERGES_DIR`) |
| `gpt6luna/none/reference_KW.json` | the gpt-6-luna@none reference | canary |
| `labels/blind-labels*.csv`, `labels/blind-labels*-key.json` | the hand-labelled sheets and their keys | benchmark (the truth and the content hashes) |
| `gate_articles.json` | the 60 articles as the gate reads them, exported from the old development database on 2026-11-29 | benchmark |
| `baseline.json` | the gpt-6-luna@low scorer comparison, the gate run and their calls, as production passed them | benchmark |

In `gate_articles.json`, h04 and h17 are the versions that were labelled (their content hashes are the keys'); a later fetch of the same URL differs from them in its first 1,500 characters.

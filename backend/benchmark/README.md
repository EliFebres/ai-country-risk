# The model benchmark

Run it before switching the scorer's or the gate's model (or effort). **It costs money**: about $0.30 at gpt-6-luna prices, printed before any call.

```
python -m backend.main benchmark --model <id> [--effort <level>] [--gate-effort <level>] [--cap-usd 1.0]
python -m backend.main benchmark --model <id> --effort low --project-only     # the projection, no call
```

`--effort` is the scorer's reasoning effort, and the gate's too unless `--gate-effort` says otherwise (production runs the scorer at `low` and the gate at `none`). Every other request parameter is production's (`constants.MODELS`). Only `OPENAI_API_KEY` is needed: the benchmark never opens a database connection (it is refused, not just avoided) and never reads or writes a model-output cache.

## What it measures

Both halves are read against the production instrument's own numbers on the same inputs, `fixtures/baseline.json`.

**Scorer.** Five production-mode merges (the vote in `scoring.run_scoring`: 3 calls, 5 if any question splits, up to 7 on a tie) on each of the six frozen masked payloads (US, PT, KW, HK, TW, RU), compared with the gpt-6-luna@low references:
- `worst_sd`: the largest standard deviation of `score_12m` over a country's five merges.
- `face_validity`: the countries ordered by median `score_12m`.
- `quote_rule`: the share of non-null levels the validator nulled because the quote was not in a cited article.
- `failed_calls`, `failed_merges`.
- Per country: `questions_agreeing` (of 16, the modal level equals the reference's), `delta_12m` (median minus the reference median), and the per-question levels.

**Gate.** `relevance.classify` in the production input mode (`body`) on Eli's 60 labelled articles: agreement on all 60, and agreement and recall on `relevant` over the 46 that are not among the prompt's worked examples (`relevance.EXAMPLE_IDS`).

## Reading the report

`reports/<model>_<effort>_<date>.json` holds everything, and the `.md` beside it holds the summary lines. Gate verdicts are stored as codes and labels by article id, never next to a title.

"Pass" meant this at the gpt-6-luna switch (step 6, 2026-11-28):
- worst SD ≤ 1.0 (baseline 0.548);
- face validity: RU highest, PT lowest or second lowest (baseline RU 57 … PT 19);
- quote rate ≤ 0.15 (baseline 0.073);
- no failed call;
- gate no worse than baseline: at least 51/60, and at least 38/46 with recall at least 0.912 (31/34).

`pass` in the report is all of these. A difference from the reference is not by itself a failure: the references are another model's answers, and `delta_12m` and the per-question levels are what a switch is argued from.

## After a switch: the canary

The weekly canary (`llm/canary.py`) needs a reference for the new scorer's tag. Each country's `reference` in the report is in the shape of a `reference_<iso2>.json`: save Kuwait's as a new fixture file and add it to `canary.REFERENCES`.

## Fixtures

The folders under `fixtures/` mirror `backend/measurements/`, where the files came from (all of them are at git tag `v2-research-archive`):

| file | origin | read by |
|---|---|---|
| `step5e/payload_{US,PT,KW,HK,TW,RU}.json` | step 5e, frozen masked payloads | benchmark, canary (KW), noise-floor loader, freeze test |
| `step5e/reference_KW.json` | step 5e, gpt-4o reference | canary |
| `step5e/merges/new_masked_*.jsonl` | step 5e, gpt-4o merges | noise-floor loader (`forecast_eval.MERGES_DIR`) |
| `step6/scorer_low/reference_*.json` | step 6, gpt-6-luna@low references | benchmark, canary (KW), freeze test |
| `step6/scorer_low/merges/new_masked_*.jsonl` | step 6, gpt-6-luna@low merges | `forecast_eval.LUNA_MERGES_DIR` |
| `gpt6luna/none/reference_KW.json` | gpt-6-luna@none reference | canary |
| `labels/blind-labels*.csv`, `labels/blind-labels*-key.json` | `docs/` | benchmark (the truth and the content hashes) |
| `gate_articles.json` | exported from the dev database on 2026-11-29 | benchmark (what the gate reads) |
| `baseline.json` | step 6 `scorer_low/compare.json`, `gate.json`, `scorer_low/calls/` | benchmark |

In `gate_articles.json`, h04 and h17 are the versions Eli labelled (their content hashes are the keys'); a later fetch of the same URL is what `gate_eval` would have read, and their first 1,500 characters differ.

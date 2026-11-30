# Country Detail: build log

Branch `frontend-country-detail`, cut from `frontend-worldmap` at `3dd3156`. Never pushed.

## Decisions taken before and during the build

1. **Handoff location.** The folder arrived at `country-detail-handoff/country-detail-handoff/` in the repo root. It was
   moved to `frontend/handoff/country-detail/`, where every document says it is, and is committed with phase 0.
2. **Scaling.** The stage keeps the World Map's current rule, `clamp(0.85, 1.2, min(h / 810, w / 1200))`, with bigger
   screens getting more design pixels (World Map BUILD_LOG edits 6 and 25). DESIGN_SPEC and VERIFY section 3 assume the
   older "same picture, scaled" rule. 1440 x 810 is unaffected. At 1440 x 900 the stage is 1296 x 810 design px, at
   1920 x 1080 it is 1600 x 900 and at 2560 x 1440 it is 2133 x 1200, so those shots show the same layout with more or
   less room, not a scaled copy.
3. **Tempo.** The page uses the World Map's `TEMPO` (1.2): every load and update time of ANIMATION_SPEC is 20 % longer,
   so both pages move at one pace. Change `TEMPO` in `lib/worldmap/animation.ts` to change both.
4. **`?state=`** is one more URL flag in `lib/worldmap/flags.ts`. There is no separate "design mode" switch: the whole
   app is in design mode until wire-up.
5. **Header height.** DESIGN_SPEC section 1 says row 1 starts at y 71. The reference HTML's header is 58 px tall (the
   tabs are 45), so the grid starts at y 84, as on the World Map. The HTML wins.
6. **Shared components changed in place:** `Header` (optional `country` chip and `at` entry time), `StatusGroup` (`at`),
   `useLoadSequence` (optional landing time), `flags.ts` (`state`), `animation.ts` (`paced` and `kebab` exported).
7. **`Enter`** (`components/country/Enter.tsx`) was added to the planned tree: one element, one entrance, at a time
   from `lib/country/animation.ts`. It keys off `data-started` on the page root.
8. **`scripts/design/measure.mjs`** was added: it prints element boxes in design px, which is how the grid edges and
   chart positions are checked against the spec.

## Phase 0: page shell

- Design scripts replaced with the handoff's; reference PNG and crops copied to `design-check/`.
- `lib/country/{types,sample,data,animation}.ts`; `sample.ts` already extends Portugal's history to 52 weeks.
- `/country/[iso2]` renders the stage, background, shared header (chip `PORTUGAL PT`, COUNTRY DETAIL active) and the
  12-column grid with five empty cells. The stub is deleted.
- Verified: header crop against `reference-header.png` (only the section 8 differences: the chip text, `57 / 57`, the
  GitHub mark). Cell edges measured: brief x 18 to 358.5, chart and feed 372.5 to 1067.5, right cells 1081.5 to 1422.

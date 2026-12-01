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

## Phases 1 to 3: chart

- `chart/`: `useChartScale` (window, extremes, label cadence, and `useChartGeometry`, the morph between two windows),
  `ChartFrame` (grid SVG, brackets, ticks, diamonds, axes, x strip), `ChartLayers` (band, area, spines, crosshair, glow,
  line), `ChartOverlay` (caps, markers, dots, latest stack, MAX / MIN), `Readout`, `RangeToggles`, `ChartLegend`,
  `HoverCrosshair`, `RiskChart`.
- Verified by measuring both pages: the top row, plot block, plot region and legend of the build have the same boxes as
  the reference HTML to the hundredth of a pixel (plot region x 420.5 to 967.5, y 191.59 to 486).
- Shots looked at: the chart crop, `range-6M`, `range-ALL`, `hover-chart-week10`.

## Phases 4 to 7: brief, feed, Risk Pulse, key inputs

- `brief/`, `feed/`, `pulse/`, `inputs/` as planned, plus `lib/country/membrane.ts` and `lib/country/format.ts`.
- The Risk Pulse cell's head row, sphere box (205 px tall at 1440 x 810, half the free height, under the 56 % cap) and
  composition block measure the same as the reference. The sphere was compared by eye with the reference crop: same
  mesh (the generator is a line by line port and the mesh is not random), same halo, hubs and particle spread; the
  random draws (which edges flash, which nodes are hubs, where particles sit) differ, as expected.
- First full comparison: 2.1 %, then 1.83 % after the composition key fix.

## Phase 8: updates

- `lib/country/perturb.ts` and `sampleCountry(iso2, weekIndex)` in `sample.ts`. An earlier week is the country's history
  cut off at that week, so the chart window slides back and every "this week" number is recomputed from the series; the
  brief metas and numbers, the composition, the key inputs and the feed are nudged by seeded amounts.
- Any ISO2 in `COUNTRY_COORDS` gets a snapshot derived from its World Map score. Anything else renders the header and
  `NOT RATED // <iso2>`.
- Shots looked at: `week-sep-21`, `country-ES` (chaotic sphere, rank 2), `country-ZZ`, and the settled PT shot.

## Phase 9: finish

- **Final mismatch: 1.832 %** (`design-check/final/country/final-diff.png`, sphere masked). The red is:
  the header placeholders and coverage; `RANK` and `VS WORLD`; the category deltas; the chart points; the composition
  head row and rows; the feed's curves, chips and row text; the `PORTUGAL //` labels. All are section 8 differences or
  the data notes below. The brief, the key inputs, the chart frame and the legend have no red.
- **World Map regression**: the World Map was shot from the pre-session files and from this branch and compared:
  0.258 %, all of it inside the live video thumbnail (a live stream). No shared component changed its look. The
  committed `design-check/final/final-1440x810-t4500.png` is older than the World Map's last approved edits, so it was
  not usable as the baseline.
- **Performance** (headless Chromium, 1920 x 1080, dev server, 10 s idle): 115.6 fps, p99 frame 11.3 ms, no long tasks
  in the active state; 74.9 fps, p99 22.3 ms in the chaotic state (`?state=high`). Particle count stays at 110. The
  Performance panel was not used; measure again on a production build on real hardware before wire-up.
- **Build**: `next build` passes (run in a copy of the project so the running dev server's `.next` was not touched).
  `next lint` was not run: the repo has no ESLint config and the command only opens its setup prompt.
- Reduced motion (`reduced-motion-t900.png`): every entrance is a 150 ms change in the same order, nothing loops, the
  sphere is paused. `?nomotion=1` behaves the same. `?still=1` stops every idle loop and freezes the sphere at 4 s of
  its loops. A hidden tab pauses the loops and the sphere.
- The timed frames (`final-1440x810-t250`, `t900`, `t1800`) were taken on the dev server, where the sequence starts
  about a second after navigation, so they show earlier moments than their names say. The order is right; the tuning
  against exact times was not done and `lib/country/animation.ts` holds the spec's times unchanged.

## Known differences from the reference, as observed

Section 8 of DESIGN_SPEC, plus:

1. **Chart points and composition bars sit up to about 1.5 px from the reference.** The reference drew unrounded
   values (risk 0.499, 0.494; Friction 2.536); `country.json` has them at two and one decimals. The sample wins.
2. **Composition key is `DATA NEWS LVL Q` with single spaces** and 8 px gaps. The spec's double-spaced key is still
   16 px too wide for the cell at 1440; this is the widest key that leaves RULE A fully visible.
3. **The composition head row is one line** (15 px). In the reference the overflowing key made it 26 px, which is why
   the four rows sit 5 to 8 px higher here.
4. **`MAX` / `MIN` are computed for the visible window** by the chart, because they change with the range. The
   snapshot's `max_index` / `min_index` describe the default range only.

## Other decisions

- **Commits.** The chart (phases 1 to 3) is one commit and the four panels (4 to 7) another: each group was written and
  verified together because the row heights only match the reference once every cell has content. Five commits in all.
- **Week picker** offers the last 16 weeks, like the World Map; the history behind them is 52 weeks.
- **Drawing by clip, not by dash.** The risk line, the area and the feed curves are revealed by a clip that grows left
  to right, and the spark is a clip window that travels. Dash offsets are unreliable on non-scaling strokes in a
  stretched SVG. The look is the same.
- **Sphere assembly**: edges fade in back to front over 500 ms instead of drawing by dash, for the same reason.
- **Outgoing content does not animate out** on a week change: new brief text, feed rows and curves animate in over the
  old ones' place. The spec asks for a 200 ms fade out first.
- **Watch list rows** keep their dates when the week changes.
- **Composition explainer** is two lines; one line is wider than the cell.
- **Chart hover and articles**: weeks start on Monday, so the OCT 19 article belongs to the OCT 19 week and OCT 13 to 18
  to the OCT 12 week.
- **World Map sample disagreement**: `world.json` has Portugal at 0.61 the week before the latest, `country.json` at
  0.62 (section 8). The two pages show different values for that week until wire-up.
- The sphere's gradient ids are per instance (`useId`), so two spheres can be on screen during a state crossfade.
- Both page roots carry `suppressHydrationWarning`: under reduced motion the `data-reduced` attribute differs between
  server and client by design.

## URL flags

- `?still=1` plays the load sequence, then no idle loop runs and the sphere freezes.
- `?t=<ISO UTC>` fixes the clock (unused on this page, kept for the shared header and scripts).
- `?nomotion=1` behaves like prefers-reduced-motion.
- `?state=low|medium|high` forces the Risk Pulse state.

## How to see each animation

| What | How |
|---|---|
| Load sequence | Reload `/country/PT`. |
| Range change | Click 6M, 1Y, ALL, 3M above the chart. |
| Week change | Pick another week in the header. |
| Risk state crossfade | Compare `?state=low`, `?state=medium`, `?state=high`; or pick weeks on a country whose score crosses 0.40 or 0.70. |
| Chart hover | Move over the plot; Escape clears it. Articles of the hovered week get a blue left border (hover OCT 19 or OCT 12). |
| Article and chip links | Hover an article row or a category chip. |
| Key input pulse | Hover a key input row: its category's chip and composition marker pulse once. |
| Composition explainer | Hover a composition row. |
| Watch row | Hover a watch list row. |
| Idle loops | Wait about 4 s after load: hot glow, dashed ring, marching crosshair, scan line every 14 s, bracket dips, score glow, brief bracket and bar edges, watch squares, composition markers, feed spark every 4 to 7 s, trend triangles. |
| Another country | `/country/ES`, or the Detail button on the World Map. |
| Not rated | `/country/ZZ`. |
| Reduced motion | `?nomotion=1`. |

## Review pack

`frontend/design-check/final/country/` (32 files): the four timed frames, 1920 x 1080, 1440 x 900 and 2560 x 1440,
diff, side and blend, the six crops plus the Risk Pulse in low and high, the five hovers, `range-6M`, `range-ALL`,
`week-sep-21`, `state-low`, `state-high`, `country-ES`, `country-ZZ`, `reduced-motion-t900`, `gate-1000x800`.
Regenerate the states with `node scripts/design/states-country.mjs`.

## What I would change about the reference now that it is built (no fixes made)

- The latest week's F marker sits almost on the risk dot and under the rings, and its `F 2.5` label is half hidden by
  the ring. A larger label offset for the category nearest the score would help.
- With 52 weeks (1Y, ALL) the markers are 11 px on a 10 px pitch and merge into bands; smaller markers or hiding them
  above 28 weeks would read better.
- A `MAX` or `MIN` tag on the first week covers the risk axis labels.
- The brief's sections spread with `space-between`, so on tall screens (2560 x 1440) the title floats far from the
  first section.
- A country with levels near 4 (Spain) pushes markers, caps and the MAX tag over the top of the plot.
- The composition key cannot name its columns in full at this width; a second head line would.
- 3M is 16 weeks and 6M is 28, which are not three and six months.

## Open questions

1. Should outgoing brief text and feed rows fade out before the new ones come in (spec), or is the current swap enough?
2. Should the watch list change with the week in the sample?
3. Keep committing the review pack (42 MB)?
4. The repo has no ESLint config; add one at wire-up?
5. The load timeline was not tuned against exact frame times; tune it on a production build?

## After review: the page scales with the screen (2026-11-30)

Eli asked for this page to scale everything, text included, and to look right on any desktop. This replaces
decision 2 for this page only; the World Map keeps its rule.

- **Scale.** `/country/*` uses `fitScale` (`lib/worldmap/scale.ts`): the 1440 x 810 artboard fitted inside the
  screen, with no upper or lower clamp. A 16:9 screen of any size shows the same picture. Another shape gets extra
  design px on its longer side. The head script and `useStageScale` pick the rule from the path.
- **Rows.** The grid rows are 453fr and 243fr, the artboard's split, so a taller screen gives the chart, the sphere,
  the feed and the key inputs more height together. Before, row 2 kept its content height.
- **Brief.** The title and the head row stay at the top of the column. The three sections follow from the top. Their
  body text grows with the column's height (`useFitZoom`, a searched factor from 0.8 to 1.35, written to
  `--fit-zoom`), section headers keep their size, and height left after 1.35 stays empty at the bottom.
- **Watch list** items wrap to a second line and are no longer cut with an ellipsis.
- **Checked** with `scripts/design/sweep.mjs` at 1200 x 675, 1280 x 720, 1280 x 1024, 1440 x 810, 1440 x 900,
  1600 x 1200, 1920 x 1080, 1920 x 1200, 2560 x 1080, 3440 x 1440 and 3840 x 2160: no cell overflows; the shots at
  1280 x 720, 1280 x 1024, 1440 x 810, 1920 x 1200, 2560 x 1080 and 3440 x 1440 were looked at. The World Map's
  scale is unchanged (1.2 at 1920 x 1080, 1 at 1440 x 810).
- The review pack in `design-check/final/country/` predates this change and was not reshot. At 1440 x 810 the brief
  now differs from the reference: sections start under the head row and the last watch item is on two lines.

## After review: text in every cell grows with the screen's spare room (2026-11-30)

Eli asked for the text size of everything to follow the screen, except the major titles and the header.

- **Text scale.** `lib/country/scale.ts` turns the spare room of a screen that is not 16:9 into text size: all of a
  wider page's extra width, 35 % of a taller page's extra height, capped at 1.3. `CountryDetailPage` writes it on
  the grid as `--country-text`, which feeds the shared `--text-scale`. Every `Label`, `Code` and text rule in the
  cells follows it, with the text columns that hold them. A 16:9 screen has no spare room: there the whole page
  scale does the work and the factor is 1.
- **Unchanged on purpose:** the header, `COUNTRY INFORMATION`, the big score, and the two axis titles (fixed gutters).
- **Lines that are full at the artboard's width** only grow as the page gets wider (`--country-text-tight`): the
  brief's head row and section headers, the Risk Pulse head, the category chips. Composition rows may go 8 % past it.
- **Brief body** keeps its own fit to the column's height (`useFitZoom`).
- Key input rows give up padding to larger text. The composition head and footer wrap in a narrow cell. Row 2 of
  the grid never gets shorter than 243 px.
- **Checked** at twelve sizes from 1200 x 675 to 3840 x 2160, including browser-window shapes (1920 x 950,
  1536 x 730, 2560 x 1300): no cell overflows. Looked at 1920 x 950, 1280 x 1024 and 3440 x 1440.

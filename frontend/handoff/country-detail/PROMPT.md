# Claude Code brief: build the Country Detail page (design only)

Repo: `EliFebres/ai-country-risk`. Start from branch `frontend-worldmap` (the World Map design that Eli has reviewed) and
create the working branch `frontend-country-detail` from it (`git switch -c frontend-country-detail frontend-worldmap`).
Work only on that branch. Never push.

## What this session is

The second and last page of the rebuilt frontend: **Country Detail**, at `/country/[iso2]`. The World Map session left a
stub there; this session replaces it with the real page. Like the World Map session, this one builds the **design only**:
layout, every element, every animation, all on static sample data. No database, no API. When the design matches the
reference and the animations are in, you stop and Eli reviews it. Wiring both pages to the backend is the session after.

The page is the analyst's deep view of one country: the model's written brief (current state, where it is headed, a watch
list), the centerpiece time-series chart of the risk score with the four category levels hung on a vertical spine at every
week, the article feed mapped to the categories each article touched, the Risk Pulse (a wireframe sphere whose color and
motion follow the risk state) with the score composition under it, and the key data inputs. Eli composed it on the design
canvas and approved it. Reproduce the picture pixel for pixel, then make it move.

## The handoff folder

Eli has placed it at `frontend/handoff/country-detail/` (referred to below as `<handoff>`). The World Map handoff is still at
`frontend/handoff/worldmap/`; its `DESIGN_SPEC.md`, `ANIMATION_SPEC.md` and `VERIFY.md` are the base this page's documents
build on, so keep both open. Read, in this order, before writing code:

1. `<handoff>/reference/country-detail-1440x810@2x.png`: the picture. Study it first. `reference/crops/` has 3x close-ups of
   each region, and the Risk Pulse in all three states.
2. `<handoff>/DESIGN_SPEC.md`: every element with exact values, the chart geometry, the sphere generator, and the known
   differences between the PNG and what to build (section 8).
3. `<handoff>/reference/country-detail-reference.html` (and `-low.html`, `-high.html`): the artboard as standalone pages.
   Inline styles are the source of truth. `reference/membrane-{low,medium,high}.svg` are the three spheres as the artboard
   renders them, and `reference/membrane.py` is the generator you port.
4. `<handoff>/ANIMATION_SPEC.md`: load sequence, updates, idle loops, hovers.
5. `<handoff>/VERIFY.md`: what changes in the screenshot procedure for this page (the sphere mask, the region crops).
6. `<handoff>/sample-data/country.json`: the static data; its shape is the data contract for wire-up.

In the repo, re-read what the World Map session built: `frontend/app/components/worldmap/` (especially `Stage`, `Background`,
`header/`, `ui/`, `NarrowScreenGate`), `frontend/app/lib/worldmap/` (`types.ts`, `sample.ts`, `perturb.ts`, `flags.ts`,
`animation.ts`, `tokens.ts`), `frontend/handoff/worldmap/BUILD_LOG.md` (decisions already taken), and the stub at
`frontend/app/country/[iso2]/page.tsx`.

## Standing conventions (unchanged from the World Map brief)

Never push. One commit per phase, each revertable alone. No new tests; screenshots are the verification and they are
mandatory. Small components with one job, named constants, a JSDoc comment on every export. CSS Modules plus the tokens in
`globals.css`; no utility-class styling. No em dashes anywhere you write. 12-hour clock in UI copy. Do not touch `backend/`,
the database, `frontend/app/api/` or `frontend/app/lib/risk-server.ts`. Decide and log rather than ask, except for an
irreversible decision or a conflict the reference HTML cannot settle.

## Decisions already made (do not re-open)

1. **Build order**: the page shell (grid, cells, header with the country chip) first, then the chart (frame and axes, then
   the data layers, then its animations and interactions), then the brief, the feed and category map, the Risk Pulse, the
   key inputs, then the update behaviour, then choreography and cleanup. Each element is finished (static look verified,
   then animated and verified again) before the next one starts.
2. **Shared pieces are reused, not copied**: stage scaling, background, header, `Label`, `Code`, `CategoryMarker`, the state
   legend, `CountUp`, the gate, the URL flags, the design scripts. The header gets an optional `country` prop for the chip and
   an `active` prop for the tab. If a shared component needs a change, change it in place and re-screenshot the World Map
   once at the end to prove it still matches its reference.
3. **Layout**: a 12-column grid with transparent cells (DESIGN_SPEC section 1). Row 2 is content-sized; row 1 grows.
4. **Chart**: a stretchable SVG (`viewBox 0 0 100 100`, `preserveAspectRatio: none`, non-scaling strokes) for lines and
   fills, and an HTML overlay positioned in percentages for every marker, dot, tag and label (DESIGN_SPEC section 4). This is
   what makes the chart fill any cell size without letterboxing; do not replace it with a charting library.
5. **Ranges** are week counts: 3M = 16, 6M = 28, 1Y = 52, ALL = all. The sample has 16 real weeks; `lib/country/sample.ts`
   extends the history backwards to 52 weeks with a seeded walk (anchored so the 16 real weeks are untouched) so the other
   ranges show something and the range animation can be seen.
6. **Risk Pulse**: port `membrane.py` to `lib/country/membrane.ts` with a seeded PRNG and keep SMIL for its motion
   (DESIGN_SPEC section 6). State by score: calm `< 0.40`, active `0.40 to 0.70`, chaotic `> 0.70`.
7. **Sample data**: `country.json` for PT; any other ISO2 gets a derived snapshot (`sampleCountry(iso2, weekIndex)`:
   the World Map sample's score for that country, a seeded history, levels, composition and key inputs, the same brief
   text with the country's name and numbers substituted, the same seven articles). An ISO2 that is not in
   `COUNTRY_COORDS` renders the header plus one line `NOT RATED // <iso2>` in the chart cell; nothing else.
8. **Design-mode flags**: the World Map's `still`, `t`, `nomotion`, plus `state=low|medium|high` which forces the Risk
   Pulse state on this page (design mode only).
9. **Known flaws in the reference are fixed, not copied**: the truncated category chip, the overflowing composition key,
   the placeholders and the reconciled numbers (DESIGN_SPEC section 8).
10. **Review pack**: `frontend/design-check/final/country/` is committed.

## Architecture

```
frontend/app/
  country/[iso2]/page.tsx            builds the CountrySnapshot (sample) and renders <CountryDetailPage>
  components/country/
    CountryDetailPage.tsx            the stage, the grid, week and range state, hover state, the load timeline
    Cell.tsx                         the transparent grid cell
    brief/BriefPanel.tsx (+ BriefSection.tsx, WatchList.tsx)
    chart/RiskChart.tsx              composes the parts below
    chart/ChartFrame.tsx             brackets, gridlines, axes, ruler ticks, x strip
    chart/ChartLayers.tsx            the SVG layer: band, area, spines, crosshair, risk line
    chart/ChartOverlay.tsx           markers, dots, latest point, tags, MAX/MIN
    chart/Readout.tsx, chart/RangeToggles.tsx, chart/ChartLegend.tsx, chart/HoverCrosshair.tsx
    chart/useChartScale.ts           PX / PY, visible window for the range, label cadence
    feed/ArticleFeed.tsx (+ ArticleRow.tsx, CategoryChip.tsx, Connections.tsx)
    pulse/RiskPulse.tsx (+ Membrane.tsx, Composition.tsx, CompositionRow.tsx)
    inputs/KeyInputs.tsx (+ KeyInputRow.tsx, TrendGlyph.tsx)
  lib/country/
    types.ts                         CountrySnapshot and parts (mirrors country.json)
    sample.ts                        country.json for PT, sampleCountry(iso2, weekIndex), history extension
    perturb.ts                       seeded per-week perturbation of a CountrySnapshot
    data.ts                          getCountrySnapshot(iso2, weekIndex): sample today, API later
    membrane.ts                      the sphere generator (port of membrane.py), returns SVG markup or element props
    animation.ts                     this page's timeline constants
    sample/country.json              copied from <handoff>/sample-data/country.json
frontend/handoff/country-detail/BUILD_LOG.md   your running log (create in phase 0)
```

**The data contract.** `types.ts` mirrors `country.json` field by field:

```ts
/** One week of the Country Detail page for one country: everything the page shows, nothing it computes itself. */
export type CountrySnapshot = {
  run_date: string; weeks: string[];
  header: { title: string; country: { iso2: string; name: string }; coverage: { rated: number; total: number }; model: string; repo_url: string };
  series: { risk: number[]; categories: Record<Category, number[]>; world_mean: number[]; max_index: number; min_index: number };
  readout: { score: number; delta_wk: number; rank: number; rated: number; vs_world: number; repeat_spread: number;
             category_delta_wk: Record<Category, number>; category_level: Record<Category, number> };
  ranges: RangeKey[]; range_default: RangeKey;
  brief: { generated: string; current_state: BriefSection; headed: BriefSection & { horizon_low: number; horizon_high: number };
           watch_list: { meta: string; bar_pct: number; items: WatchItem[] } };
  articles: Article[];                         // date, source, title, impact, categories, url
  category_order: Category[];
  key_inputs: KeyInput[];                      // category, name, value, trend, vintage
  pulse: { state: 'low' | 'medium' | 'high'; state_bands: Record<string, string>;
           composition: Record<Category, Composition>; evidence: { passed: number; total: number }; vintages: string };
};
```
`series.risk` is on 0 to 1, `series.categories` on 0 to 4, `series.world_mean` on 0 to 1, all oldest first, one value per
entry of `weeks`. At wire-up `data.ts` swaps the sample for a fetch that returns this type; nothing above it changes.

## How you verify (every phase, no exceptions)

Follow `VERIFY.md` here and in the World Map handoff. After each phase (and after any addition big enough to want a look):
`shot.mjs`, `crops.mjs --page country`, and from the key-inputs phase on `compare.mjs` with the sphere mask, all against
`http://localhost:3000/country/PT?still=1&t=2026-10-19T18:00:00Z`. Open the PNGs with your image viewer. Compare with the
reference picture and crops. Adjust until identical except for DESIGN_SPEC section 8. Log in `BUILD_LOG.md`. A compiling
page that loads is not a verified page.

## Phases

Each phase ends with screenshots taken and looked at, `BUILD_LOG.md` updated, one commit.

### Phase 0: page shell

- Branch. Replace the installed design scripts with `<handoff>/verify/*.mjs`; copy the reference PNG and crops as `VERIFY.md` says. Create `BUILD_LOG.md`.
- `lib/country/types.ts`, `sample.ts` (PT only, 16 weeks for now), `data.ts`, `animation.ts` (constants from ANIMATION_SPEC section 1).
- `country/[iso2]/page.tsx` replaces the stub: `<CountryDetailPage>` renders the stage, the background, the shared header with the country chip and the COUNTRY DETAIL tab active, and the grid with five empty `Cell`s.
- Verify: the header crop against `reference/crops/reference-header.png` (the chip's spacing and the two tabs), and the grid's column edges by placing a temporary 1 px outline on the cells and measuring against DESIGN_SPEC section 1 (remove the outline before committing).

### Phase 1: chart frame and axes

- `ChartFrame.tsx` with the top row (labels, range toggles, the readout with the sample numbers), the plot region and its margins, the corner brackets, gridlines, ruler ticks, x-axis diamonds, both axes with their titles, the x strip, and the legend row (static values).
- `useChartScale.ts`: `PX`, `PY`, the visible window for the active range, the label cadence.
- Verify with the `chart` crop: margins, bracket positions, axis label positions, the x labels (`JUL 06 … SEP 28`, `OCT 19` tag).

### Phase 2: chart data layers

- `ChartLayers.tsx` (band, area, spines with their gradients, crosshair, glow pass, risk line) and `ChartOverlay.tsx` (spine caps, category markers with their nudges, risk dots, latest point stack, axis tag, spine labels, MAX / MIN tags).
- Verify with the `chart` crop and the blend: every one of the 16 x 5 points must sit on its reference position; the latest stack order must be right (DESIGN_SPEC section 4).

### Phase 3: chart animation and interaction

- The load sequence for the chart (ANIMATION_SPEC section 1: frame, line draw, dots, spines, markers, latest stack, readout count-ups, legend).
- Range toggles with the extended 52-week sample history and the range-change animation.
- `HoverCrosshair.tsx`: the week hover (snap, highlight, readout chip, x label) and the Escape key.
- Idle loops of the chart (hot glow, dashed ring, marching dashes, scan line, brackets).
- Verify: the four timed frames, `range-6M.png`, `range-ALL.png`, `hover-chart-week10.png`. Then a settled shot that still matches the reference exactly.

### Phase 4: brief

- `BriefPanel.tsx` with the hairline, the bracket, the title, the head row and the three sections; Portugal's texts from the sample.
- Load animation, idle loops, watch-row hover.
- Verify with the `brief` crop: section bar widths, paragraph line-height (13 px / 1.6), watch row rules.

### Phase 5: feed and category map

- `ArticleFeed.tsx`: seven article rows (links), the connection curves and end dots, the four chips with counts, with the slot rule so the curves land at any cell height. Fix the truncated chip (DESIGN_SPEC section 5).
- Load animation (rows, chips, curves drawing, counts), the link hover in both directions, the travelling spark idle loop.
- Verify with the `feed` crop, plus a 1440 x 900 shot to prove the curves still meet the rows; `hover-article-row1.png`, `hover-chip-order.png`.

### Phase 6: Risk Pulse

- `membrane.ts` (port of `membrane.py`, seeded) and `Membrane.tsx` rendering its SVG with SMIL; `RiskPulse.tsx` with the head row and state legend, the sphere box, and `Composition.tsx` with the four rows and the footer (fix the overflowing key, keep the RULE A chip).
- Open `reference/membrane-medium.svg` next to your output in the browser: node layout, edge density, hub count, particle spread and debris behaviour must read the same (the random draws differ, the character must not). Then the low and high states via `?state=`.
- Load animation (halo, sphere assembly, composition rows), the state crossfade (used by phase 8), composition row hover.
- `still=1` must freeze the sphere (`pauseAnimations()` on the SVG after the load sequence).
- Verify with the three `risk-pulse` crops; `state-low.png`, `state-high.png`.

### Phase 7: key inputs

- `KeyInputs.tsx` with the head row, nine rows, trend glyphs; load animation; row hover with the category pulse elsewhere.
- Verify with the `key-inputs` crop; from here `compare.mjs` with the sphere mask: record the mismatch number; red areas must be exactly the known differences.

### Phase 8: updates

- `perturb.ts` and the week-change flow: header sweep, then every element updates as ANIMATION_SPEC section 2 describes (line morph, spines and markers gliding, readout tweens, MAX / MIN relocation, brief crossfade, composition tweens, key input counts, feed swap). State crossfade when the perturbed score crosses a band.
- `sampleCountry(iso2)` for other countries and the `NOT RATED` case; confirm the World Map's markers and Detail button land here with the right country.
- Verify: `week-sep-21.png`, a shot of `/country/ES`, a shot of `/country/ZZ`, and a settled `/country/PT` shot that still matches the reference.

### Phase 9: choreography, reduced motion, performance, cleanup, review pack

- Tune the whole load sequence against ANIMATION_SPEC section 1 using the 250 / 900 / 1800 ms frames; adjust `lib/country/animation.ts` only.
- Reduced motion, `nomotion=1`, visibility pausing, `still=1` freezing everything including the sphere.
- Performance: 10 s of idle at 1920 x 1080 must hold 60 fps; the sphere's SMIL is the heaviest thing on the page, so check it in the Performance panel and, if it costs more than 3 ms per frame, reduce particle count (110 → 80) before anything else and log it.
- Re-screenshot the World Map once (`/?still=1&t=…`) and compare against its reference to prove the shared components still match.
- Cleanup: any leftover from the stub, unused imports, `npm run build` passes.
- Produce the review pack (`VERIFY.md` section 6) and finish `BUILD_LOG.md`: final mismatch number, known differences observed, every decision, the URL flags, the "how to see each animation" list, and one line each for anything you would change about the reference now that it is built (no fixes).
- Final commit. Then stop.

## When you are done

Do not start wiring data, do not revisit the World Map's design, do not add features past this brief. Report to Eli with:
the branch and HEAD, the path to `design-check/final/country/`, the mismatch number, the "how to see each animation" list,
and any open questions. Then wait for his review.

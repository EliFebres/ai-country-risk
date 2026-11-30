# Claude Code brief: build the World Map page (design only)

Repo: `EliFebres/ai-country-risk`. Start from branch `backend-update` and create the working branch
`frontend-worldmap` from it (`git switch -c frontend-worldmap backend-update`). Work only on that branch. Never push.

## What this session is

The dashboard frontend is being rebuilt from scratch in `frontend/` (Next.js 15, React 19, TypeScript, app router).
The app has exactly two pages: **World Map** (the landing page and the main page) and **Country Detail**. This session
builds the World Map page only, and builds only its **design**: the layout, every visual element, and every animation,
all running on static sample data. Nothing is wired to the database or the API in this session. When the design matches
the reference and the animations are in, you stop and Eli reviews it. Wiring the data, the news articles, the live
stream and the rest is a later session, after his sign-off.

The target is a dark sci-fi FUI (futuristic user interface) dashboard. Eli composed it on a design canvas and approved it.
Your job is to reproduce that picture in code, pixel for pixel, and then make it move.

## The handoff folder

Eli has placed the handoff folder at `frontend/handoff/worldmap/` (if it is somewhere else he will say so; everything below
refers to it as `<handoff>`). Read these, in this order, before writing any code:

1. `<handoff>/reference/world-map-1440x810@2x.png`: the picture. This is what the page must look like at 1440 x 810.
   Open it and study it before anything else. `reference/crops/` has 3x close-ups of each region.
2. `<handoff>/DESIGN_SPEC.md`: every element with its exact sizes, colors, fonts and spacing, the page structure, the
   scaling rule, the narrow-screen gate, and the list of known differences between the PNG and what to build.
3. `<handoff>/reference/world-map-reference.html`: the artboard as a standalone HTML page (open it in a browser next to your
   build; its inline styles are the source of truth when the spec is unclear). `reference/fonts/` lets it render offline.
4. `<handoff>/ANIMATION_SPEC.md`: how every element loads, updates, idles and reacts to hover.
5. `<handoff>/VERIFY.md`: the screenshot procedure, the three scripts in `<handoff>/verify/`, and the review pack you deliver.
6. `<handoff>/sample-data/world.json`: the static data the page shows. Its shape is the data contract for wire-up.
7. `<handoff>/reference/basemap.svg`, `markers.json`, `projection.json`: the map, the 57 marker positions, the projection numbers.

Also read, in the repo: `frontend/app/lib/risk.ts` (risk bands and colors, keep), `frontend/app/lib/country-coords.ts`
(the 57 countries and their coordinates, keep), `frontend/app/lib/format.ts`, `frontend/public/flags/` (57 flag SVGs, keep),
`frontend/app/globals.css` and `frontend/app/layout.tsx` (you will replace most of both), and skim `frontend/app/components/`
so you know what the old UI did (it is all being replaced; `Map.tsx` shows the pan-to-marker behaviour the old map had).

## Standing conventions (apply to every step)

- Never push. Fewer, larger commits: one commit per phase below, each describable in one sentence and revertable alone.
- No new tests in this session. Screenshots are the verification, and they are mandatory (see "How you verify").
- Code an intermediate TypeScript developer can follow: small components with one job, named constants instead of magic
  numbers, a JSDoc comment on every exported component, hook, function and type saying what it is for. YAGNI, DRY,
  orthogonality: a change inside one component must not require changes in another.
- Styling: CSS Modules (`Component.module.css`) plus the design tokens as CSS custom properties in `globals.css`. Do not
  build the design out of utility classes; do not put colors, sizes or shadows anywhere but the tokens and the modules.
  Tailwind stays installed until the cleanup phase; the new page does not use it.
- No em dashes in any text you write (comments, docs, UI copy, commit messages). Use commas, colons or two sentences.
  Times in UI copy use the 12-hour clock (`8:30 AM`).
- Do not touch `backend/`, the database, `frontend/app/api/` or `frontend/app/lib/risk-server.ts`. They are wired up in a
  later session. Do not delete anything in `frontend/app/lib/` except what the cleanup phase names.
- Solve each phase directly. If something turns into an exploration, stop, write what you found into `BUILD_LOG.md`, and
  pick the simplest option that keeps the picture identical.
- Ask Eli only when a decision is irreversible or the reference and the spec conflict in a way the reference HTML cannot
  settle. Visual questions are settled by the reference HTML. Everything else: decide, do it, log the decision.

## Decisions already made (do not re-open)

1. **Build order**: back to front, one layer at a time: background, basemap, terminator, markers, header, left sidebar,
   right sidebar, bottom bar, map interaction, gate, choreography. Each layer is finished (static look verified against the
   reference, then animated and verified again) before the next one starts.
2. **Scaling**: the page is composed at 1440 x 810 design pixels on a stage scaled by `innerWidth / 1440`
   (DESIGN_SPEC section 2). Only the bottom bar grows on taller aspect ratios.
3. **Map**: the basemap is the provided SVG, rendered inline from generated TypeScript data; the terminator is computed in
   the browser; markers are placed from `COUNTRY_COORDS` through the projection; the map pans and zooms (DESIGN_SPEC
   section 4). `maplibre-gl` goes away in the cleanup phase.
4. **Fonts**: Rajdhani 500 / 600 / 700 and Share Tech Mono 400 through `next/font/google`.
5. **Animation library**: `motion` (the Framer Motion package) for orchestration and number tweens, CSS keyframes for idle
   loops, SVG stroke drawing for lines.
6. **Sample data**: `world.json` is the only data source in this session; the selected country is Portugal; numbers in
   the JSON win over numbers in the PNG (DESIGN_SPEC section 9).
7. **Narrow screens**: a gate overlay below 1200 px width (DESIGN_SPEC section 8). No responsive layout.
8. **GitHub mark**: GitHub's official white mark from github.com/logos, saved to `public/brand/github-mark-white.svg`.
   Do not draw an approximation.
9. **Country Detail** is a stub route (`/country/[iso2]`) in this session: the shared header with that tab active and one
   glass panel reading `COUNTRY DETAIL // NEXT` with a link back. It exists so the tab, the Detail button and the markers go
   somewhere. It is not designed now.
10. **Review pack**: `frontend/design-check/final/` is committed; everything else under `design-check/` is ignored.

## Architecture

Keep this shape (or something equally obvious; if you move something, say why in `BUILD_LOG.md`):

```
frontend/app/
  layout.tsx                         fonts (next/font), globals, the <html> --s inline script
  globals.css                        design tokens, font variables, base reset, keyframes shared by several components
  page.tsx                           World Map: builds the WorldSnapshot (sample) and renders <WorldMapPage>
  country/[iso2]/page.tsx            the stub
  components/worldmap/
    WorldMapPage.tsx                 the stage, the layers, selection and week state, the load timeline
    Stage.tsx                        the 1440-wide stage and the --s scaler
    Background.tsx                   color, glows, grid
    map/MapLayer.tsx                 the map box, pan/zoom transform, hover state
    map/Basemap.tsx                  land paths and labels from lib/worldmap/land.ts and labels.ts
    map/Terminator.tsx               live or frozen terminator line
    map/Markers.tsx, map/Marker.tsx  the 57 rings, tooltip, selected rings
    map/useMapViewport.ts            pan, zoom, fit, panTo, pointer math (divides by --s)
    header/Header.tsx, header/WeekPicker.tsx, header/NavTabs.tsx, header/StatusGroup.tsx, header/FullscreenButton.tsx
    left/CountryPanel.tsx (+ RiskRating.tsx, EconomicGauges.tsx, AiSummary.tsx, NewsCards.tsx)
    right/WorldPanel.tsx (+ GlobalScore.tsx, Distribution.tsx, CategoryTrends.tsx, CountryLists.tsx)
    bottom/BottomBar.tsx (+ LiveNews.tsx, AiAlerts.tsx, UpcomingEvents.tsx, Markets.tsx)
    ui/GlassPanel.tsx, CornerBrackets.tsx, SectionLabel.tsx, Label.tsx, Code.tsx, Sparkline.tsx, RingGauge.tsx,
       CountUp.tsx, CategoryMarker.tsx, StateDot.tsx
    NarrowScreenGate.tsx
  lib/worldmap/
    types.ts                         WorldSnapshot and its parts (the data contract)
    sample.ts                        loads sample/world.json; sampleSnapshot(weekIndex), sampleDetail(iso2, weekIndex)
    perturb.ts                       deterministic per-week perturbation used by sample.ts
    data.ts                          getWorldSnapshot(weekIndex) and getCountryDetail(iso2, weekIndex): sample today, API later
    flags.ts                         reads ?still ?t ?nomotion from the URL
    projection.ts, terminator.ts     the math from projection.json
    land.ts, labels.ts               generated by scripts/design/import-basemap.mjs (do not hand-edit)
    tokens.ts                        the few colors SVG needs as literals (mirrors globals.css)
    animation.ts                     the load timeline constants, easings, stagger values
    sample/world.json                copied from <handoff>/sample-data/world.json
frontend/scripts/design/
    shot.mjs, compare.mjs, crops.mjs copied from <handoff>/verify/
    import-basemap.mjs               one-time SVG to TypeScript conversion
frontend/handoff/worldmap/BUILD_LOG.md   your running log (create it in phase 0)
```

**The data contract.** `types.ts` mirrors `world.json` exactly:

```ts
/** One week of the World Map page: everything the page shows, nothing it computes itself. */
export type WorldSnapshot = {
  run_date: string;                       // ISO date of the Monday
  weeks: string[];                        // every available week, oldest first (the week picker)
  header: { title: string; coverage: { rated: number; total: number }; model: string; repo_url: string };
  selected: string;                       // ISO2 of the selected country
  countries: Record<string, CountrySummary>;     // iso2 -> { name, score, prev_score, delta, rank, band }
  selected_detail: CountryDetail;         // the left sidebar
  world: WorldOverview;                   // the right sidebar
  bottom: BottomBarData;                  // live_news, alerts, events, markets
};
```
with `CountrySummary`, `CountryDetail` (`iso2, name, state, updated, score, delta, world_mean, history_16w, categories,
gauges, ai_summary, news`), `WorldOverview` (`mean, delta, delta_4w, series_16w, bands, category_trends, highest, lowest`)
and `BottomBarData` typed field by field from the JSON. At wire-up `data.ts` swaps the sample for fetches that return these
same types; nothing above `data.ts` changes.

**Sample behaviour.** `sampleSnapshot(weekIndex)` returns `world.json` for the latest week and a seeded perturbation for
earlier weeks (scores move by up to ±0.08, bands, ranks, deltas, highest/lowest, band counts and the sparklines follow).
`sampleDetail(iso2, weekIndex)` returns `selected_detail` for PT and, for any other country, a plausible detail derived from
that country's score (a seeded 16-week history ending at the score, seeded category levels and gauges, a templated AI summary
naming the country and its state, the same three news cards). This exists so the update animations have something to show.

**Stage scaling.** `Stage.tsx` renders the 1440 px wide stage and keeps `--s` on `<html>` in a resize effect; `layout.tsx`
adds a two-line inline script that sets `--s` before hydration. `useMapViewport` divides pointer deltas by `--s`.

**URL flags** (`flags.ts`): `still=1` pauses idle loops after the load sequence; `t=<ISO UTC>` fixes the clock (terminator,
"live" tickers); `nomotion=1` behaves like `prefers-reduced-motion`. When `t` is absent the clock is frozen at
`2026-10-19T18:00:00Z` for this whole session, so the terminator always matches the reference; the switch to the real clock
is a one-line change at wire-up, noted in `BUILD_LOG.md`.

## How you verify (every phase, no exceptions)

Follow `VERIFY.md`. The short version: after each phase, and after any addition large enough that you would want to see it,
run `shot.mjs` (and `crops.mjs`; from the bottom-bar phase on also `compare.mjs`) against
`http://localhost:3000/?still=1&t=2026-10-19T18:00:00Z`, then open the PNG files with your image viewer and look at them,
side by side with the reference picture and crops. Compare the build against the reference and adjust until the two are
identical except for the items in DESIGN_SPEC section 9. Checking that the build compiles and that the page loads without
errors is not verification; looking at the rendered pixels is. Write what you saw and what you changed in `BUILD_LOG.md`
after each phase. Do not start the next phase with a visible difference outstanding.

## Phases

Each phase ends with: screenshots taken and looked at, `BUILD_LOG.md` updated, one commit.

### Phase 0: setup

- Create the branch. `npm i motion`; `npm i -D playwright pixelmatch pngjs`; `npx playwright install chromium`.
- Copy the three verify scripts, the reference PNG and the reference crops as `VERIFY.md` section 1 says. Add the
  `.gitignore` rule. Create `BUILD_LOG.md` with a heading per phase.
- `layout.tsx`: load the two fonts with `next/font/google` as `--font-ui` and `--font-mono`; set the page `<title>` to
  "AI Country Risk"; add the `--s` inline script. Remove the Geist fonts.
- `globals.css`: replace the terminal tokens with the tokens in DESIGN_SPEC section 1 (keep the three `--risk-*` values
  as they are, since `lib/risk.ts` mirrors them); remove the `maplibre-gl` CSS import; keep the base reset (`html, body`
  full height, `overflow: hidden`, no margin).
- `lib/worldmap/types.ts`, `sample.ts` (latest week only for now), `data.ts`, `flags.ts`, `animation.ts` (constants from
  ANIMATION_SPEC section 2, nothing else yet), `tokens.ts`.
- `page.tsx` renders `<WorldMapPage>` which renders `<Stage>` with `<Background>` only.
- Verify: a 1440 x 810 shot shows the background color; a 1920 x 1080 shot shows the same at scale. Console clean.

### Phase 1: background

- `Background.tsx`: the page color, the two radial glows as their own absolutely positioned elements (so they can drift),
  the 48 px grid as the root's `background-image`. Match DESIGN_SPEC section 2 item 1.
- Animation: the load fade (ANIMATION_SPEC table row 0) and the glow drift idle loop.
- Verify against the reference: the empty ocean areas top-center and bottom-right of the reference show the glows; the grid
  pitch and alpha must match (count grid cells between two markers in the crop `map-center` if in doubt).

### Phase 2: basemap

- `scripts/design/import-basemap.mjs`: parse `<handoff>/reference/basemap.svg`, write `lib/worldmap/land.ts` (an array of
  `{ id, name, iso3, d }`) and `lib/worldmap/labels.ts` (`{ text, x, y, size }`), with a header comment saying they are
  generated and from what. Run it once and commit the output.
- `projection.ts` from `projection.json`. `MapLayer.tsx` with the map box (cover fitting) and `Basemap.tsx` rendering the
  inline SVG with the exact fills, strokes and label styles. Land paths get `data-name` and a hover highlight class.
- Animation: the load reveal (sweep, border draw, labels fading in by x). Land hover highlight.
- Verify: with the `map-center` crop next to the reference crop, coastlines, label positions and label sizes must coincide.
  Check that labels render in Rajdhani (the reference HTML does; the canvas PNG did not, see DESIGN_SPEC section 9).

### Phase 3: terminator

- `terminator.ts` (the math in DESIGN_SPEC section 4) and `Terminator.tsx`, drawn from the frozen clock. Confirm the
  computed subsolar point matches `projection.json` (lat -9.89, lon -93.82) and the line lands where the reference's does
  (it passes just west of Portugal and through the Gulf of Guinea).
- Animation: draw-in, opacity breath, the travelling dash every 12 s.

### Phase 4: risk markers

- `Markers.tsx` / `Marker.tsx`: 57 markers positioned from `COUNTRY_COORDS` through `projection.ts` (compare a few against
  `markers.json` to be sure the math agrees), drawn exactly as DESIGN_SPEC section 4 says, each a link to `/country/<iso2>`.
  Create the stub route now.
- Hover tooltip and land highlight; the selected rings on PT.
- Animation: the west-to-east pop, arc sweep, count-up and ripple; the high and elevated idle pulses; the selected marker's
  rotating dashed ring.
- Verify: every marker's position and color against the reference and the `map-center` crop; the arc starts at 12 o'clock.

### Phase 5: header

- All of DESIGN_SPEC section 3: globe, title, divider, week picker (a native `<select>` over `snapshot.weeks`, newest first,
  value held in `WorldMapPage` state), the two tabs, fullscreen button (working), coverage and model status items, dividers,
  GitHub button with the official mark. The header fade wrapper behind it.
- Animation: slide-in and child stagger, tab bar growth, coverage count-up, model type-in, rule draw; hover states; the
  globe's meridian breath and the tab glow breath.
- Verify with the `header` crop: letter-spacing and weights are the usual misses.

### Phase 6: left sidebar

- `ui/` primitives first (`GlassPanel`, `CornerBrackets`, `SectionLabel`, `Label`, `Code`, `Sparkline`, `RingGauge`,
  `CountUp`, `StateDot`), then `CountryPanel` with every block in DESIGN_SPEC section 5, showing Portugal with its flag.
- Animation: panel entrance, bracket draw, block stagger, count-ups, sparkline draw, section label wipe, gauge sweeps,
  card rise; hovers. Build the blocks so they can later swap content with `AnimatePresence` (phase 9 uses it).
- Verify with the `left-sidebar` crop. The sparkline's shape must match (same 16 points, same y mapping).

### Phase 7: right sidebar

- `WorldPanel` with every block in DESIGN_SPEC section 6; the country list rows are buttons that call `onSelect(iso2)`.
- Animation as specified; hovers.
- Verify with the `right-sidebar` crop. Tick positions in the distribution, the band bar proportions (23 / 17 / 17) and the
  world sparkline's 0.38 to 0.60 domain are the things to get exactly right.

### Phase 8: bottom bar

- `BottomBar` with the four columns in DESIGN_SPEC section 7, whole rows only.
- Animation as specified, including the alert list cycling and the market fake ticks (seeded, paused under `still=1`).
- Verify with the `bottom-bar` crop and, from here on, `compare.mjs` against the full reference. Record the mismatch number.
  Expect the red areas to be exactly the known differences.

### Phase 9: map interaction and updates

- `useMapViewport`: drag, wheel zoom about the cursor (1x to 4x, clamped), double-click and Escape to reset, `panTo(iso2)`.
  Markers keep their screen size under zoom (inverse scale); labels may grow.
- Selection: clicking a marker or a country-list row selects; the map pans and zooms to the free center region; the left
  sidebar swaps to `getCountryDetail(iso2, weekIndex)` with the block-by-block transition; the highest/lowest row highlights.
  Escape or an empty-map click deselects (back to the default framing and to the snapshot's selected country).
- Week change: the header sweep, then the perturbed snapshot flows through every component with the update animations
  (number tweens with direction flash, marker arc and color changes with ripples, bars from their previous widths, ticks
  gliding, lists re-ordering with layout animation).
- Keyboard: markers, rows, tabs and buttons are focusable with the `:focus-visible` outline; Enter selects.
- Verify: `selected-ES.png` and `week-sep-21.png` as listed in `VERIFY.md` section 6, plus the default framing still matching
  the reference after a select and a deselect (take a shot after pressing Escape).

### Phase 10: narrow-screen gate

- `NarrowScreenGate.tsx` exactly as DESIGN_SPEC section 8, one constant `MIN_DESKTOP_WIDTH = 1200`, live width readout.
- Verify: `gate-1000x800.png`, `gate-1199x800.png` (shown), `nogate-1200x800.png` (not shown).

### Phase 11: choreography, reduced motion, performance, cleanup, review pack

- Tune the whole load sequence against ANIMATION_SPEC section 2 so it reads as one choreography: watch the 250 / 900 / 1800 ms
  frames and the page itself; adjust the constants in `animation.ts` only.
- `prefers-reduced-motion` and `?nomotion=1` behaviour. `visibilitychange` pausing. `still=1` freezing everything.
- Performance: record 10 s of idle in the Performance panel (or Playwright's `page.evaluate` frame counter) at 1920 x 1080;
  the page must hold 60 fps with no long tasks. Simplify any loop that costs more than 2 ms per frame.
- Cleanup: delete the old components under `frontend/app/components/` that the new pages do not import (`Map.tsx`,
  `MapClient.tsx`, `MapFullscreenButton.tsx`, `Masthead.tsx`, `RiskSidebar*`, `RiskTrendChart.tsx`, `TerminalDashboard.tsx`,
  `WorldRiskIndexRail.tsx`, `bottombar/`) and the hooks and client helpers in `lib/` that only they used (`useIdleTour.ts`,
  `terminal-seed.ts`, `hooks.ts`, `dashboard-client.ts`, `prices-client.ts`, `risk-client.ts`, `cached-fetchers.ts`,
  `cache-ttl.ts`, `api.ts`: check each for other importers before deleting; `api/` routes and `risk-server.ts` stay).
  Remove `maplibre-gl` and `recharts` from `package.json` if nothing imports them. Remove Tailwind (`@tailwindcss/postcss`,
  `tailwindcss`, the `@import "tailwindcss"` and the `postcss.config.mjs`) if nothing left uses it. `npm run build` must pass.
- Produce the review pack (`VERIFY.md` section 6) and finish `BUILD_LOG.md` with: the final mismatch number, the list of
  known differences observed, every decision you made, the URL flags, a "how to see each animation" list, and anything you
  would change about the reference now that it is built (one line each, no fixes).
- Final commit. Then stop.

## When you are done

Do not start wiring data, do not touch the Country Detail design, do not add features past this brief. Report to Eli with:
the branch and HEAD, the path to `design-check/final/`, the mismatch number, the "how to see each animation" list, and any
open questions. Then wait for his review.

# World Map build log

Running log of the design build on branch `frontend-worldmap`. One section per phase: what was built, what the
screenshots showed, what was changed, and every decision made along the way.

## Phase 0: setup

Built: branch `frontend-worldmap` from `origin/backend-update` (`2ec9cc4`); `motion`, `playwright`, `pixelmatch`, `pngjs`;
verify scripts in `scripts/design/`; reference PNG and crops in `design-check/`; fonts and the `--s` script in `layout.tsx`;
tokens in `globals.css`; `lib/worldmap/{types,sample,perturb,data,flags,tokens,animation}.ts`; `Stage`, `Background`,
`WorldMapPage`, `LoadContext`, `useLoadSequence`.

Saw: `phase-0-1440x810-t4500.png` shows the page color, both glows and the 48 px grid; `phase-0-1920x1080-t4500.png` is
the same picture scaled by 1.333 (grid pitch 64 screen px). Console clean.

Decisions:

- The handoff folder was at `<repo>/worldmap-handoff/worldmap-handoff/`. Moved to `frontend/handoff/worldmap/` so every
  path in the brief holds, and committed it so the specs and this log are versioned.
- There was no local `backend-update`; branched from `origin/backend-update`, whose tree equals `frontend-redesign`.
- `frontend/node_modules` was missing; ran `npm install` first.
- The Tailwind `@import` was removed from `globals.css` now (the packages stay until phase 11). Reason: Tailwind's
  preflight sets `box-sizing: border-box` on everything, and the reference HTML relies on the default content box
  (for example the tabs are `min-height: 32px` plus `6px` padding, 44 px tall, which is what puts the header rule at
  y = 71). The new CSS keeps the content box and sets `border-box` only where the reference does.
- `next.config.ts` sets `devIndicators: false`: the dev badge sat over the bottom-left corner in every screenshot.
- Added two files the brief's tree does not list: `LoadContext.tsx` (the load state every component reads: started,
  idle, reduced) and `useLoadSequence.ts` (reads the flags, waits for fonts, starts the sequence, pauses on hidden tab).
  They keep `WorldMapPage` to composition only.
- `perturb.ts` was written in this phase instead of phase 9 because `sample.ts` imports it; it is pure data code.
- Idle loops run only under `[data-idle='run']` on the stage. With `?still=1` (and with reduced motion) that attribute
  is never set, so the settled frame is exactly the static design. This is how "still" freezes everything.
- `world.json` also has `category_colors` and `category_markers`; they live in `tokens.ts` and `CategoryMarker`, not in
  `WorldSnapshot`.
- Clock: frozen at `2026-10-19T18:00:00Z` when `?t=` is absent. WIRE-UP: in `lib/worldmap/flags.ts` `readFlags`, replace
  the `new Date(FROZEN_CLOCK_ISO)` fallback with `new Date()` (one line), and tick it if the terminator should move live.

## Phase 1: background

Built: the page color, the two glows as their own elements (so they drift), the 48 px grid; the load fade and the
20 s / 26 s drift loops. CSS reads its durations from `animation.ts` through custom properties that `timelineVars()`
puts on the page root (`--t-*`, `--d-*`, `--stagger-*`), so no CSS file hard-codes a delay.

Saw: glows top-left of center and bottom-right, grid pitch 48 px, same picture at 1920 x 1080.

## Phase 2: basemap

**Change of direction from Eli, mid-phase (overrides decision 3 of the brief):** the handoff's SVG basemap looked
hand-built. Keep the MapLibre map the old dashboard used (`components/Map.tsx`, OpenFreeMap vector tiles), change its
colors, and add the day/night line. So:

- `maplibre-gl` stays (it is no longer removed in phase 11). `lib/worldmap/map-style.ts` is a four-layer style on the
  same OpenFreeMap tiles: land (the background layer, `#151d31`), water (`#060b17`, its outline is the coastline),
  country borders (`rgba(159,196,255,.30)`, 1.1 px), country names (`#8ea4cc` at .85, uppercase). Same filters as the
  old map: country borders only, country labels only, English names.
- Deleted what the SVG route needed: `Basemap.tsx`, `land.ts`, `labels.ts`, `scripts/design/import-basemap.mjs`.
- The map sits outside the scaled stage and fills the viewport (a CSS-scaled WebGL canvas would blur and break
  MapLibre's pointer math). The page therefore has two stages: one under the map (page color) and one over it (glows,
  grid, UI). Things drawn over the map multiply their sizes by `--s`; the style takes the scale as an argument.
- Default framing is the design's cover fit turned into a camera: `coverFit()` in `projection.ts` (center lon 0, the
  latitude midway between -56 and 72 on screen, zoom from the map box width). Min zoom is that framing, max is 4x.
- Consequences, all accepted with the redirect: coastlines, borders and label positions follow the tiles, not the
  reference SVG; labels are Noto Sans Bold (MapLibre draws text from the tile server's glyphs, so Rajdhani is not
  available); the glows and the grid are drawn over the land too (the canvas is opaque), so land under a glow is a
  little bluer than in the reference; the load reveal is the west to east sweep only (no border tracing, no per-label
  fade); the land hover highlight is dropped (the tiles have no country polygons to restyle). The pixel diff in the
  map area will never be near zero; the UI panels are still pixel targets.
- The map needs the network (tiles and glyphs from tiles.openfreemap.org), as the old dashboard did. The reveal waits
  for the first painted frame (`ready`), with a 4 s fallback.
- MapLibre gotchas found: its stylesheet sets `position: relative` on the container (size it with width / height, not
  inset); `maxBounds` with longitude exactly 180 wraps to an empty range and crashes the constructor (use 179.99).
- OPEN: OpenFreeMap / OpenStreetMap attribution. The old map had MapLibre's compact control bottom-right, which the
  bottom bar now covers. Not placed yet; it needs a home in the design (see the open questions at the end).

Saw (`phase-2-1440x810-t4500.png`): real coastlines and borders in the new palette, Europe and Africa in the free
center as framed in the reference, names in the label color.

## Phase 3: terminator

Built: `terminator.ts` (subsolar point, terminator latitude, the line as lon / lat points) and `Terminator.tsx`, an SVG
overlay re-projected with `map.project` on every camera frame, so the draw-in, the breath and the travelling dash stay
CSS animations.

Checked: the subsolar point for the frozen clock computes to lat -9.892, lon -93.820, equal to `projection.json`. In
the screenshot the line passes just west of Portugal and through the Gulf of Guinea, as in the reference.

## Phase 4: risk markers

Built: `Markers.tsx` (one MapLibre marker element per country in `COUNTRY_COORDS` order, each filled by a React portal)
and `Marker.tsx` (track, arc from 12 o'clock, disc, score, tooltip, selected rings, load ripple, idle pulse). Also the
first `ui/` primitives the tooltip needs (`Label`, `Code`, `CountUp`) and `lib/worldmap/format.ts`.

Saw (`crops/phase-4-map-center.png` next to `reference-crops/reference-map-center.png`): all markers in the crop sit
on the reference's pixels (MapLibre's Mercator equals the handoff projection, so no `markers.json` math is needed),
colors and arc lengths match, arcs start at 12 o'clock.

Decisions:

- Markers keep their screen size under zoom because MapLibre positions them in screen space; their sizes multiply by
  `--s` like everything over the map.
- A plain click on a marker selects the country (phase 9 behaviour); the element is still a link to `/country/<iso2>`,
  so modified clicks and "open in new tab" go to the detail page.
- The selected marker is raised above its neighbours, so Portugal's rings are not hidden under Spain. In the reference
  Spain overlaps Portugal; this is the "selected rings" known difference.
- Marker digits are `system-ui` as specified, so they follow the machine's system font (Segoe UI here, San Francisco
  in the reference render).

## Phase 5: header

Built: `Header`, `WeekPicker` (native select, newest first, state in `WorldMapPage`), `NavTabs`, `StatusGroup`,
`FullscreenButton` (working), the GitHub button, `UiLayer` (the header fade and the overlay grid), and the
`/country/[iso2]` stub (`CountryDetailStub`: the shared header with the Country Detail tab active, one glass panel
reading `COUNTRY DETAIL // NEXT`, a link back). Also `GlassPanel`, `CornerBrackets`, `GlobeIcon`, `TypeIn`.

Saw (`crops/phase-5-header.png` next to `reference-crops/reference-header.png`): every element on the reference's
pixels, including letter-spacing and weights; the rule sits at y = 71. Differences are the known ones only: `57 / 57`
and the GitHub mark. `stub-1440x810-t4500.png`: the stub renders with the tab switched.

Decisions:

- The GitHub mark is `GitHub_Invertocat_White.svg` from GitHub's official pack (`brand.github.com/GitHub_Logos.zip`,
  where github.com/logos now points), unmodified, at `public/brand/github-mark-white.svg`.
- The header's bottom rule is a child element (so it can draw in and carry the week sweep); the header keeps a
  transparent 1 px border so its height is unchanged. `overflow: hidden` on the header was dropped for that reason.
- Corner brackets: in the reference HTML the two sidebars have `overflow: hidden`, which clips their brackets away
  (only the bottom bar's show). The spec, the animation spec and VERIFY all say every glass panel has brackets, so the
  build shows them on all panels (`overflow: clip` with a 1 px clip margin). This is a deliberate difference of eight
  10 px corner marks.
- `UiLayer.tsx` is new to the tree: the frame both pages share (header fade plus the overlay grid).

## Phase 6: left sidebar

Built: `ui/` primitives (`GlassPanel`, `CornerBrackets`, `SectionLabel`, `Label`, `Code`, `Sparkline`, `RingGauge`,
`CountUp`, `StateDot`, plus `Block`, `TypeIn`, `GlobeIcon`) and `CountryPanel` with `RiskRating`, `EconomicGauges`,
`AiSummary`, `NewsCards`, showing Portugal with its flag.

Saw (`crops/phase-6-left-sidebar.png` next to the reference crop): every row on the same pixel rows as the reference,
down to the panel's bottom edge; the sparkline has the same shape (16 points, y = 100 - score * 100); gauges, section
labels and cards coincide. Differences: `PORTUGAL PT` with the flag and `AVG OF 57 // 0.54` (known), the corner
brackets (see phase 5), and the `→` in the Detail button, which Rajdhani does not contain, so it comes from the
machine's fallback font and is a little heavier here than in the reference render.

Decisions:

- `Block.tsx` is new to the tree: one panel block that enters at its moment of the load sequence and, given a
  `swapKey`, swaps its content with the slide out / slide in of ANIMATION_SPEC section 3 (`AnimatePresence`,
  `mode="wait"`). Phase 9 only changes the key.
- `LoadContext` gained `landed` and `useLoadDelay(ms)`: timeline delays apply during the load sequence only, so content
  that mounts later (a swapped block) animates at once.
- Gauge values are preformatted strings in the contract (`7.8%`); `RingGauge` splits sign, number and suffix so the
  number can count up.
- The sparkline's draw-in is a clip that opens left to right. `pathLength` dashes do not combine reliably with
  `vector-effect: non-scaling-stroke`, which the line needs.

## Phase 7: right sidebar

Built: `WorldPanel` with `GlobalScore`, `Distribution`, `CategoryTrends`, `CountryLists` (rows are buttons calling
`onSelect`), and `ui/CategoryMarker`.

Saw (`crops/phase-7-right-sidebar.png` next to the reference crop): every row on the reference's pixel rows; the 57
ticks sit on the same x positions; the band bar splits 23 / 17 / 17 at the same pixels; category bars, values and
moves coincide; both lists match. Differences are the known ones: global score `0.54` with delta `0.00` (dim), the
MEAN marker at 0.54, the brackets.

Decisions and notes:

- World sparkline: built with the specified 0.38 to 0.60 domain and the JSON's series. The reconciled series starts at
  0.606, just above the domain, so the line starts at the very top of the chart and sits higher than in the PNG (whose
  series ran 0.47 to 0.40). The JSON wins, as decided; the domain is worth revisiting (see the end of this log).
- The score row styles moved to `ui/scoreRow.module.css`, shared by `RiskRating` and `GlobalScore`.
- Category bars are full-width fills scaled with `transform: scaleX(level / 4)`, so load and update are transforms.
  Band segments tween `flex-grow` on update (three tiny boxes; the spec asks for widths from the previous width).
- Country rows show a chevron on hover by sliding the score 10 px left; nothing shifts at rest.

## Phase 8: bottom bar

Built: `BottomBar` with `LiveNews`, `AiAlerts`, `UpcomingEvents`, `Markets`, and `useWholeRows` (measures the list and
its first row, renders only rows that fit whole, follows resizes).

Saw (`phase-8-1440x810-t4500.png`, `phase-8-diff.png`, `crops/phase-8-bottom-bar.png`): the bar's top edge, bottom edge
(16 px above the viewport bottom), columns, head rows and every row sit on the reference's pixels. Three alerts and
four events show; the reference's half-cut fourth alert and fifth event are not rendered (known difference).

Mismatch against the reference: **2.862 %** (`phase-8-diff.png`). Every red area is one of:

- the map itself: coastlines, borders and country names come from the MapLibre tiles (Eli's redirect in phase 2), and
  the reference's line along the bottom edge is its terminator clamped to the SVG's frame;
- marker digits (`system-ui` differs between machines) and the selected rings on Portugal;
- `PORTUGAL PT` with flag, `57 / 57`, the three `0.54` values, the world sparkline (JSON series), the GitHub mark;
- the dropped half rows in the alerts and events lists;
- the corner brackets on the two sidebars.

The glass panels, header, text and bars outside those areas are grey in the diff (identical).

Decisions:

- Alert cycling (one row every 6 s) and the market ticks run only while the page idles, so `?still=1` and a hidden tab
  stop them. Market ticks are seeded (`seededRandom('market-ticks')`); `useFakeTicks` in `Markets.tsx` is the single
  place wire-up replaces with real prices.
- An alert row's hover widens its severity border with an inset shadow, so the row's content does not shift.

## Phase 9: map interaction and updates

Built: camera moves in `useMapViewport` (`panTo`, `reset`; drag and wheel zoom are MapLibre's own, default to 4x,
bounded to the design's latitude range), selection and deselection in `WorldMapPage` and `MapLayer`, the week change
(`useWeek`: the picker changes at once, the header sweep runs, then the data follows), the fullscreen breath, and
`scripts/design/states.mjs`, which captures every interactive state for the review pack.

Saw:

- `states/selected-ES.png`: after clicking Spain the map is zoomed 2x with Spain's marker (with the selected rings) in
  the middle of the free region, the left sidebar reads SPAIN ES CHAOTIC 0.86 with its own flag, sparkline, gauges and
  summary, and nothing else moved.
- `states/week-sep-21.png`: after picking SEP 21, 2026 every number, marker arc and color, the distribution ticks, the
  band bar (26 / 16 / 15), the category bars, both lists, the alert order and the market changes show the perturbed
  week; captions read WK OF SEP 21 and the world sparkline's dates moved to JUN 08 and SEP 21.
- `states/after-escape.png` against the default frame: 0.151 % mismatch (antialiasing of map lines), so select then
  Escape returns to the reference framing.
- `states/hover-marker.png`: Spain's marker is enlarged and raised above Portugal's, with the chip `SPAIN 0.86 +0.01`.

Decisions:

- With MapLibre there is no pointer math to divide by `--s`: the map is unscaled, and `panTo` multiplies its focus
  offset by `--s`. `FOCUS_OFFSET` (10, -65 design px from the viewport center) is the middle of the free region.
- A click on the empty map deselects; it leaves the camera alone when nothing was picked, so exploring by hand is not
  undone by a stray click. Escape and double-click always return to the default framing.
- Selecting the snapshot's own country (Portugal) by clicking it pans to it like any other; Escape goes back.
- Week data is applied `D.weekSweep` (500 ms) after the picker changes, so the sweep reads as the cause of the update.
- The sample's AI summary for Portugal is one fixed text, so it still says 0.63 in other weeks. That is sample data,
  not a bug in the page.

## Phase 10: narrow-screen gate

Built: `NarrowScreenGate.tsx` with `MIN_DESKTOP_WIDTH = 1200` and a live width readout; it sits outside the stage, so
its sizes are real pixels.

Saw: `states/gate-1000x800.png` and `states/gate-1199x800.png` show the gate (readouts `VIEWPORT 1000 PX // NEEDS 1200`
and `VIEWPORT 1199 PX // NEEDS 1200`) over the blurred page; `states/nogate-1200x800.png` shows the page with no gate.

## Phase 11: choreography, reduced motion, performance, cleanup, review pack

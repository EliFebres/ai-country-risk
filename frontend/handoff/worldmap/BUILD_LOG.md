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

Choreography. Watched `final-1440x810-t250.png`, `-t900.png`, `-t1800.png` and the page itself: background up first,
header sliding in with the coverage counting and the model typing, the map sweeping in west to east with the terminator
and the markers popping behind it, the left then the right sidebar landing and filling top to bottom, the bottom bar
rising last. Nothing jumps or appears twice. The constants in `animation.ts` were left at the spec's values. One
dependency to know: the map's part of the sequence starts when MapLibre has painted its first frame (`ready`), so on a
slow connection the map and markers arrive later than the panels instead of before them.

Reduced motion. `prefers-reduced-motion` and `?nomotion=1` are one code path (`load.reduced`): the page root carries
`data-reduced`, one rule in `globals.css` turns every CSS transition and animation into a 150 ms change in the same
order, `MotionConfig` drops transforms, `useDuration` shortens the `motion` tweens, `CountUp` and `TypeIn` show their
final value, and idle loops never start. `reduced-motion-t900.png` shows the page already assembled at 900 ms.

`?still=1` and hidden tabs. Idle loops (CSS and JS: alert cycling, market ticks) exist only under `data-idle='run'` /
`load.idle`, which needs the sequence landed, the tab visible, no `still`, no reduced motion.

Performance (`scripts/design/perf.mjs`, production build, 1920 x 1080, 10 s of idle, headed Chromium on a 180 Hz
display): 180 fps, median frame 5.6 ms, 99th percentile 5.7 ms, 0 long tasks. No loop needed simplifying.

Cleanup. Deleted `components/Map.tsx`, `MapClient.tsx`, `MapFullscreenButton.tsx`, `Masthead.tsx`, `RiskSidebar.tsx`,
`RiskSidebar/`, `RiskTrendChart.tsx`, `TerminalDashboard.tsx`, `WorldRiskIndexRail.tsx`, `bottombar/`, and
`lib/useIdleTour.ts`, `lib/hooks.ts`, `lib/dashboard-client.ts`, `lib/prices-client.ts`. Kept, because the API routes
or `risk-server.ts` import them: `lib/api.ts`, `lib/cached-fetchers.ts`, `lib/cache-ttl.ts`, `lib/risk-client.ts`,
`lib/terminal-seed.ts`. Removed `recharts`, `tailwindcss`, `@tailwindcss/postcss` and `postcss.config.mjs`.
`maplibre-gl` stays (phase 2). `npm run build` passes.

Map credit. A small credit line (OpenFreeMap, OpenMapTiles, OpenStreetMap) was added above the bottom bar and then
removed at Eli's request, so the map currently shows no attribution. The tile providers' licenses ask for a visible
credit; where it should live is an open question below.

Review pack: `frontend/design-check/final/` (26 files, about 33 MB of PNG).

---

## Result

**Final mismatch against the reference: 2.881 %** (`final-diff.png`, `final-side.png`, `final-blend.png`).

Known differences observed (every red area in the diff is one of these):

1. The basemap: MapLibre tiles instead of the handoff SVG, at Eli's direction. Coastlines, borders, country names
   (Noto Sans Bold, different positions and set of names), glows and grid over land, the reference's terminator clamped
   along its SVG frame.
2. Marker digits (`system-ui` per machine) and the selected rings on Portugal, which is raised above Spain.
3. `PORTUGAL PT` with its flag in place of `[COUNTRY] XX`.
4. `COVERAGE 57 / 57`.
5. `0.54` in `AVG OF 57`, the global score (delta `0.00`, dim) and the MEAN marker; the world sparkline drawn from the
   JSON series.
6. Whole rows only: three alerts and four events, no half rows.
7. GitHub's official mark.
8. Corner brackets on the two sidebars (clipped away in the reference HTML, specified everywhere else).
9. The `→` of the Detail button (fallback font glyph).

## Decisions made (all phases)

See each phase above. In short: handoff moved to `frontend/handoff/worldmap/` and committed; branch from
`origin/backend-update`; Tailwind's import dropped in phase 0 (content-box sizing as in the reference); MapLibre kept
and restyled, the map outside the scaled stage, two stages; markers as MapLibre markers filled by React portals;
selected marker raised; brackets on every panel; `Block`, `UiLayer`, `LoadContext`, `useLoadSequence`, `map-style.ts`, `format.ts`, `states.mjs`, `perf.mjs`, `log-section.mjs` added to the tree; idle loops gated by one
attribute; reduced motion gated by one attribute; week data applied after the sweep; empty-map click deselects without
moving a camera nobody selected with; the frozen clock.

## URL flags

- `?still=1`: the load sequence plays, then nothing loops (screenshots).
- `?t=<ISO UTC>`: the clock for the terminator, for example `?t=2026-06-21T12:00:00Z`. Absent: `2026-10-19T18:00:00Z`.
- `?nomotion=1`: reduced motion without changing the OS setting.

## How to see each animation

Open `http://localhost:3000/` (no flags) at a desktop width.

- Load sequence: reload the page.
- Idle loops: wait about three seconds after load. Glows drift; the terminator breathes and a bright dash runs along
  it every 12 s; red and yellow markers pulse; Portugal's dashed ring turns and ripples; the globe's meridian narrows
  and widens; the active tab's glow breathes; a scan line crosses each panel (every 9, 11 and 13 s) and the corner
  brackets dim in turn; sparkline end dots and the MEAN marker glow; the LIVE dot pulses and the play triangle glows;
  the first event's dots pulse; the alerts advance one row every 6 s (the fourth alert cycles in); a market's change
  ticks every 5 to 9 s with a flash.
- Select a country: click a marker, or a row under HIGHEST RISK / LOWEST RISK (or Tab to it and press Enter). The map
  pans and zooms, the marker gains its rings, the left sidebar swaps block by block, the list row lights up.
- Deselect: press Escape, or click the empty map. Double-click the map (or Escape) to return to the default framing.
- Pan and zoom: drag the map; use the wheel over the map (up to 4x).
- Week change: pick another week in WK OF. A sweep runs along the header rule, the week code flashes, then numbers
  count with a direction flash, marker arcs and colors change (a ripple where the band changed), sparklines morph,
  ticks and the MEAN marker glide, bars move from their old widths, the lists and alerts re-order.
- Hovers: a marker (tooltip), the Country Detail tab, the week picker, fullscreen and GitHub buttons, the Detail
  button (arrow nudge), a gauge, a news card, a country row (chevron), an alert row, an event or market row.
- Keyboard focus: press Tab through the page.
- Fullscreen: the button left of COVERAGE; the UI breathes once on entering and leaving.
- Narrow-screen gate: narrow the window below 1200 px.
- Reduced motion: add `?nomotion=1`.
- Country Detail stub: the Country Detail tab, the Detail button, or Ctrl-click a marker.

## What I would change about the reference, now that it is built (no fixes made)

- The world sparkline's 0.38 to 0.60 domain does not contain the reconciled series (it starts at 0.606); derive the
  domain from the data or widen it.
- Map labels and markers fight in Europe; consider hiding country names under markers, or dropping names at the
  default zoom.
- The fourth alert only appears through the 6 s cycle at 1440 x 810; a taller bottom bar or a shorter row would show it.
- The events column leaves empty space under four rows where the fifth does not fit; a 4 px shorter row would fit five.
- `ACTIVE` in the left head row is mid-toned while the legend's lit item is bright; one of the two should win.
- The selected rings (34 and 46 px) cover close neighbours such as Spain next to Portugal.
- The AI summary's height drives the sidebars' height and so the bottom bar's top edge; a two or four line summary
  moves the whole lower third. A fixed three-line box would stop that.

## Open questions for Eli

1. Map attribution: the credit line was removed on request. OpenStreetMap and OpenMapTiles data require a visible
   credit somewhere (the old dashboard had MapLibre's control). Where should it go before this ships: an about or
   footer line, the Country Detail page, a corner of the bottom bar?
2. Country names on the map are Noto Sans (MapLibre's glyphs). Rajdhani would need self-hosted glyph files (PBF ranges
   built from the font). Worth doing at wire-up?
3. Land under the two glows is slightly bluer than in the reference because the glows now sit over the map. Fine, or
   should the glows be dropped to keep land flat `#151d31`?
4. The review pack is about 33 MB of PNG in git history. Keep committing it, or ignore it like the rest of
   `design-check/`?
5. `frontend/README.md` still describes the old terminal dashboard (Tailwind, Recharts, the old components). It was
   left for the wire-up session.

---

## Edits after review

1. **Animations 20 % slower** (Eli: "everything loads in a little too fast"). `TEMPO = 1.2` in `lib/worldmap/animation.ts`
   multiplies every load and update timing (`T`, `D`, `STAGGER`); the whole load sequence now lands at about 2.9 s
   instead of 2.4 s. The few timings that were hard-coded in components (block and column lead-ins, gauge stagger,
   row fades, the severity flash, color crossfades, the row highlight, the selected-ring landing, the sparkline dot,
   distribution ticks and mean) moved into the timeline so they scale too. Not scaled: hover feedback, idle loop
   periods, the reduced-motion fade. Settled frame against the review pack: 0.227 % (map antialiasing).
2. **Layers load in order** (Eli: "everything loads at the same time"). Cause: the UI's clock started when the fonts
   were ready, while the map waited for its tiles, so on a refresh they arrived together. Now the background is there
   from the first paint (no fade), and the load sequence starts when the map is ready (`useLoadSequence(gateOpen)`,
   fed by `MapLayer`'s `onReady`): map sweep at 0, terminator at 0.6 s, scores at 0.72 s behind the sweep, then
   header 1.56 s, left 1.74 s, right 1.92 s, bottom 2.22 s (times after `TEMPO`). Pages without a map (the Country
   Detail stub) start on the fonts as before.
3. **Map starts sooner** (Eli: the pause before the map is too long). The map was revealed on MapLibre's `idle` event,
   which also waits for label placement to settle and came about 0.6 s after the tiles were drawn. It now reveals on
   `load` (tiles downloaded and drawn, labels included). On the dev server the sweep now starts about 0.95 s after
   navigation instead of about 1.4 s; the rest is the page's own scripts and the tile downloads. A `preconnect` to
   the tile server was tried and removed: no measurable gain.
4. **Map sweeps in from the first paint** (Eli: the map should start animating instantly). The live map needs its
   script and tiles first (about 0.9 s on the dev server), so the sweep now runs on a picture of the same map:
   `public/map/placeholder.webp` (111 KB, the whole world in the page's style without country names, rendered by
   MapLibre itself with `scripts/design/make-map-placeholder.mjs`; rerun it whenever `map-style.ts` or the framing
   changes). `map/MapFrame.tsx` is server rendered and sweeps by a CSS animation, so it starts with the first paint
   (about 0.32 s here, the same moment as the background). When the live map has drawn, it takes over under the
   picture and the picture fades out over 360 ms, which reads as the country names fading in. The rest of the sequence
   is now measured from that moment: terminator 0, scores 0.12 s, header 0.96 s, left 1.14 s, right 1.32 s,
   bottom 1.62 s (`T` in `animation.ts`, after `TEMPO`).
5. **Header rule spans the full screen width** (Eli). The rule (and the week-change sweep on it) now runs from one
   screen edge to the other instead of stopping at the page's 18 px side margins: `left` / `right` are
   `calc(50% - var(--stage-width) / 2)`, with the new `--stage-width` token also used by `Stage.module.css`.
   Measured: 0 to 1440 px at 1440 x 810, 0 to 1920 px at 1920 x 1080.
6. **UI scale clamped** (Eli: everything growing and shrinking with the screen looked wrong). The stage was scaled by
   `width / 1440`; the UI scale is now `min(width / 1440, height / 810)` kept between 0.85 and 1.2
   (`lib/worldmap/scale.ts`, also the source of the `<head>` script). The stage is the viewport in design pixels, so a
   bigger screen gets more room, not bigger pixels. Taking the smaller ratio also fixed ultrawide screens, where the
   bottom bar used to collapse. Tried and reverted at Eli's request: the original dashboard's method (real pixels, the
   bottom bar fitted under the sidebars' content); the attempt is not in the history.
7. **The whole world is always in view** (Eli: on an ultrawide only half the world showed). The default view now fits
   the design's map box (every longitude, latitude -56..72) inside the screen instead of covering it
   (`defaultView` in `projection.ts`). MapLibre's own limits could not allow space beside the world: with world copies
   off it zooms until the world covers the screen width, and `maxBounds` past 180 degrees fails. So world copies are on,
   `map/WorldEdges.tsx` paints everything outside the world in the page color, and `constrainCenter` (applied through
   MapLibre's `transformCameraUpdate` hook) keeps the camera on the world. The first-paint picture is now the whole
   square Web Mercator world, placed with the same math.
8. **Map labels one size** (Eli): every country name is 8 px; they were 13.5 / 11.5 / 10 by country size.
9. **Sidebars and bottom bar meet** (Eli). Both sidebars stretch to the taller one's content, and the bottom bar takes
   all the height left (100 px at least): grid rows `auto minmax(var(--bottom-bar-min), 1fr)`. No gap on any screen.
10. **Video sized like the original dashboard** (Eli): the live news box is 16:9 and as tall as the bottom bar allows,
    its width following (`100cqh` of the bar, a size container), capped at 40 % of the bar.
11. **Sidebar polish** (Eli): news pictures 85 px and text 101 px (cards 186 px, from 148); 11 px more space above each
    section heading; all sidebar text 5 % bigger (`--sidebar-text-scale`, applied through `--text-scale` in every
    font size the sidebars use); article titles 11 px before that boost (from 12); the Countries lists show the top 7
    each (sample data extended by rank, `LIST_SIZE` in `perturb.ts`; the API will need to return 7).
12. **Selected country on the world panel** (Eli): a light blue line with the country's code at its score on the
    Distribution strip, a caret under the band bar at its place in the ranking, its band's count lit; and on Global
    Category Trends a mark on each bar at the country's own level. All glide on selection and week changes.
13. **Scores start later after the map** (Eli): `T.markers` 100 to 400 (0.12 s to 0.48 s after the live map has drawn);
    header, sidebars and bottom bar moved by the same 0.36 s so the order holds.

Trade-off to know: at 1440 x 810 the taller sidebars leave the bottom bar about 105 px (one alert, small video). From
1440 x 900 up everything fits.
14. **Bottom bar text 5 % bigger** (Eli): `--bottom-bar-text-scale: 1.05`, applied through `--text-scale` like the
    sidebars; the live box's head-row allowance grows with it so the video stays 16:9.
15. **AI summary capped at three lines** (Eli): the box is always exactly three lines tall (so the summary no longer
    moves the panels below it); longer text ends under a "Read more" button that opens the full summary in a modal
    (`ui/Modal.tsx`, drawn into `ui/ModalRoot.tsx` over the UI stage; Escape closes only the modal). Portugal's
    sample summary is long, to show it.
16. **Markets = the original Prices pane** (Eli): Asset, Last, 1D, 1Q, YTD for the backend's 19 assets
    (`PRICE_ASSETS` in `backend/data_fetching/market_config.py`), grouped by asset class, bonds as yields with point
    changes, "N/M UP" in the head. The data type is `MarketPrice`, as in `risk-server.ts`. The column head stays put and
    the body scrolls with soft edge fades (`bottom/useScrollEdges.ts`). Wire-up note: `fetchMarketPrices` selects
    every row of `market_price`, which is now an observation series; it needs `WHERE role = 'quote'` and the latest row
    per symbol (`DISTINCT ON (symbol) ... ORDER BY symbol, ts DESC`).
17. **AI alerts: only the most critical** (Eli): Critical and Caution alerts in rank order, at most 6 (`criticalAlerts`
    in `AiAlerts.tsx`). On a tall bar each row adds the ranker's rationale and a footer breaks the week's ranked alerts
    down by severity (container queries on the pane's height). Alerts gained `importance` and `rationale`, both in
    `news_alert` and the alerts API already.
18. **Upcoming events as a timeline** (Eli): events grouped by day in the visitor's time zone, one node per event on a
    rail (sized and colored by importance), a NOW line, past events dimmed, the next one highlighted, flags, opening
    scrolled to NOW. Events now carry the backend's UTC `event_time`; importance maps from FMP's h / m / l at wire-up.
19. **Live news plays Bloomberg** (Eli): the YouTube live embed of Bloomberg Originals (Bloomberg Television's free
    stream moved to paid Bloomberg TV+ in Oct 2025), muted for autoplay, with the referrer policy YouTube requires
    (without it: error 153). `live_news.channels` mirrors the `live_tv_channel` table; the player plays the first.
20. **Markets rows striped** (Eli): every second asset row in each group has a faint tint; group labels never do.
21. **Panel scan line removed** (Eli): the idle line that swept down each glass panel is gone, with its timing prop.
22. **Map-only button** (Eli): right of the fullscreen button, with the standard sidebar icons (Lucide's
    panel-left-close / panel-left-open, ISC). It slides the left sidebar off to the left, the right one to the right
    and the bottom bar down (the CSS `translate` property, so it never fights the entrance `transform`); tucked panels
    are inert. State lives in `MapOnlyContext`.
23. **Bottom bar tables drop as the window narrows** (Eli): `useFittingColumns` keeps Live news and AI alerts and drops
    tables from the right: Markets at a 1790 px window and under, Upcoming events at 1344 and under. A content check
    (measured minimum widths in design px) stays underneath, and the live box gives up width (down to 280 px) before
    any table is squeezed. Window widths, not layout widths, because the UI scale absorbs resizes.
24. **Upcoming events opens at TODAY** (Eli): the timeline's first view starts at today's header (NOW when today has
    no events).

25. **Scale follows height; narrow windows rearrange the bottom bar** (Eli: the bar "looks crazy" on skinnier
    screens). The UI scale is now min(height / 810, width / 1200), clamped 0.85 to 1.2 (`MIN_STAGE_WIDTH` in
    `scale.ts`): narrowing a tall window keeps the panels and the bar at their size down to 1440 px wide (at 1270 px
    tall). Below that the scale drops and the bar grows, so the bar adapts:
    - the video box is always 16:9 and shrinks in both directions (it used to keep the bar's height and turn almost
      square, letterboxed);
    - it may take half the bar (was 40 %);
    - when the video would leave 40 px or more empty under it, Upcoming events moves under the video (its own head row
      and timeline) and the video gives up height to 56 % of the column; it stays a column otherwise, and is dropped
      only when there is no room either way. Measured at 1270 px tall: 1440 and wider, columns as before; 1420, 20 px
      gap; 1345 to 1200, events under the video with 181 to 222 px of timeline.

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

## Phase 2: basemap

## Phase 3: terminator

## Phase 4: risk markers

## Phase 5: header

## Phase 6: left sidebar

## Phase 7: right sidebar

## Phase 8: bottom bar

## Phase 9: map interaction and updates

## Phase 10: narrow-screen gate

## Phase 11: choreography, reduced motion, performance, cleanup, review pack

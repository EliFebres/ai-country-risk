# World Map page: animation spec

Every element on the page animates in three situations: when it **loads**, when its data **updates**, and while it
**idles** (small continuous motion that makes the screen feel alive). Hover and focus states are listed too.
The settled frame (everything finished, idle loops frozen) must still match the reference pixel for pixel; animation
is how the page gets there, not a reason to move anything.

## 1. Rules

- Animate **transform, opacity, stroke-dashoffset, stroke-dasharray and SVG attributes** only. Never animate `width`/`height`
  of layout boxes, `backdrop-filter`, `filter: blur` or large `box-shadow`s continuously; do glows with a dedicated child
  element whose opacity changes.
- One timeline. Put every load delay and duration in `lib/worldmap/animation.ts` as named constants
  (`T.map`, `T.markers`, `T.header`, `T.left`, `T.right`, `T.bottom`, `STAGGER.row` and so on). Components read from it;
  nobody hard-codes `delay: 1.2`.
- Easing: UI entering uses `cubic-bezier(.2, .8, .2, 1)` (fast out, soft landing). Count-ups and bar growth use
  `cubic-bezier(.3, 0, .2, 1)`. Sweeps and travelling highlights are linear. Idle loops use `ease-in-out`.
- Durations: 200 to 900 ms per element; the whole load sequence lands at about 2.4 s. Staggers between rows are 40 to 70 ms.
  Nothing in an idle loop moves more than 2 px or swings opacity by more than .3; periods are 3 to 12 s and offset per
  element so loops never pulse in unison.
- Library: `motion` (the Framer Motion package) for mount/stagger orchestration, `animate()` number tweens, `layout`
  re-ordering and `AnimatePresence` swaps. CSS `@keyframes` for idle loops and hovers. SVG line drawing uses
  `pathLength="1"` with `stroke-dasharray: 1; stroke-dashoffset: 1 → 0`.
- `prefers-reduced-motion: reduce` (and the `?nomotion=1` flag): no idle loops, no travelling highlights, no count-ups;
  elements fade in over 150 ms in the same order; updates swap with a 150 ms crossfade.
- `?still=1`: the load sequence plays, then every idle loop pauses (`animation-play-state: paused` and JS loops stopped) so
  screenshots are deterministic. `?t=<ISO>` fixes the clock used by the terminator and the "live" tickers.
- Pause JS-driven loops when `document.visibilityState !== 'visible'`.
- Keep 60 fps: 57 markers, 176 land paths and ~40 list rows is light, but check the Performance panel once in the
  choreography phase; if a loop costs more than 2 ms per frame, simplify it.

## 2. Load sequence (times from first paint, after `document.fonts.ready`)

| t (ms) | Element | Motion |
|---|---|---|
| 0 | Background | Page color fades up from `#02050c` (400 ms). The 48 px grid fades in (600 ms). The two radial glows scale .9 → 1 and fade 0 → 1 (900 ms). |
| 150 | Basemap | Land fills fade in behind a left-to-right reveal (a `clip-path: inset(0 100% 0 0)` → `inset(0)` sweep over 900 ms, linear). Borders draw at the same time: `#land` paths use `pathLength="1"` and run dashoffset 1 → 0 over 1100 ms (all paths together, so the continents "trace" themselves). Labels fade in (300 ms each) as the sweep passes their x position (delay proportional to x). |
| 700 | Terminator | Draws west to east (dashoffset, 800 ms). |
| 900 | Markers | Stagger by longitude, west to east, 12 ms apart (about 700 ms spread). Each: scale 0 → 1.15 → 1 (280 ms); the score arc sweeps from 0 to its value (600 ms, count easing); the score text counts up from 0.00 (600 ms); one ripple ring (same color, 1 px) expands from 1x to 2.2x while fading .6 → 0 (700 ms). |
| 300 | Header | The row slides down 12 px into place and fades (450 ms); children stagger 40 ms left to right. The active tab's bar grows from width 0 to 100 % (350 ms) after its tab lands. COVERAGE counts 0 → 57 (600 ms); MODEL types in character by character (20 ms per character). The header's bottom rule draws left to right (scaleX 0 → 1, 600 ms). |
| 1000 | Left sidebar | Panel slides in from x -24 with opacity (500 ms); its corner brackets draw (each bracket's two arms scale from 0, 300 ms). Inner blocks then stagger 60 ms top to bottom: head row (flag crossfades in, name fades, state dot pops) → risk rating (score counts 0 → 0.63 over 700 ms, delta fades in after; sparkline line draws left to right 700 ms with the area fill fading behind it; the end dot pops with its glow) → each section label wipes in (its 58 % gradient grows from width 0, 350 ms) → gauges (arcs sweep 0 → progress 700 ms, values count, titles fade) → AI summary rises 6 px and fades (400 ms) → news cards rise 10 px and fade, 70 ms apart. |
| 1150 | Right sidebar | Mirror of the left: slides in from x +24. Global score counts; world sparkline draws; distribution ticks rise from the baseline (scaleY 0 → 1, 8 ms apart left to right) then the MEAN marker drops in; the band bar's three segments grow from the left in sequence; category rows: bars grow, values and moves count; the two country lists fade in row by row (50 ms). |
| 1400 | Bottom bar | Rises 20 px and fades (500 ms); corner brackets draw; columns stagger 80 ms left to right: live news box (play triangle scales in) → alert rows slide in from x -12 (70 ms apart) and each row's severity border flashes once at full brightness then settles → event rows fade in (importance dots light up one by one) → market rows fade in with the change values counting from 0. |
| ~2400 | Done | Idle loops start (section 4). |

## 3. Updates (data change while the page is open)

The sources of change in the design phase are the **week picker** and **selecting a country** (marker click, list row click, Escape to deselect).
At wire-up the same handlers run on a live refresh, so build them against the `WorldSnapshot` object, not against the sample file.

- **Numbers** (scores, deltas, means, counts, market changes): tween old → new over 600 ms with the count easing; the text flashes
  `var(--accent)` when it rose and `var(--teal)` when it fell, then settles to its normal color over 400 ms. Deltas re-sign and re-color.
- **Markers**: the arc tweens to the new value (600 ms); the stroke color crossfades (400 ms); any marker whose band changed fires one ripple;
  the score text counts. Positions never change.
- **Sparklines**: the line morphs (interpolate the point array over 600 ms, redraw each frame); the end dot slides to its new y with a brief glow.
- **Bars** (categories, band bar): widths tween (500 ms) from the previous width, never from zero.
- **Distribution ticks**: each tick glides to its new x (600 ms, CSS `left` transition is acceptable here because the ticks are 1 px and absolutely positioned);
  the MEAN marker glides too.
- **Lists** (highest / lowest, alerts, events, markets): rows re-order with `layout` animation (450 ms); rows that enter slide in from the right and fade,
  rows that leave fade out to the left (`AnimatePresence`, 250 ms).
- **Selecting a country**: the map pans and zooms (700 ms, ease-in-out) so the marker sits in the free center region; the marker gains the selected rings
  (white ring scales from 1.6x down to 1x, 350 ms; dashed ring fades in). The left sidebar swaps content block by block: outgoing blocks slide 10 px left and fade (200 ms),
  incoming blocks slide in from 10 px right (320 ms), staggered 50 ms top to bottom; the flag crossfades; the name types in; the sparkline redraws; the gauges retween.
  The row for that country in the right sidebar's lists highlights for 1.2 s.
- **Deselecting** (Escape, double-click, clicking empty map): the map returns to the default framing (700 ms); the sidebar swaps back the same way.
- **Week picker change**: a 1 px progress sweep runs along the header's bottom rule, left to right (500 ms, `var(--blue)`, glow), the week code flashes bright, then every
  element above updates. In the design phase a change of week applies a deterministic perturbation of the sample data seeded by the week index
  (`lib/worldmap/perturb.ts`: scores move by up to ±0.08, bands and rankings follow, deltas are recomputed, the sparklines shift) so every update animation can be seen by picking weeks.
- **Fullscreen toggle**: the stage breathes (scale .995 → 1, 300 ms) when fullscreen is entered or left.

## 4. Idle loops

| Element | Loop |
|---|---|
| Background glows | Each drifts ±2 % of its size on a 20 s / 26 s ease-in-out cycle (translate only). |
| Grid | Static. |
| Terminator | Opacity breathes .55 ↔ .70 over 4 s. Every 12 s a 40 px bright dash travels the full line (a second path with `stroke-dasharray: 40 1400`, dashoffset animated, 3 s, linear, `#e8efff` at .9). |
| Markers, high band | A soft outer ring (same color, 1.5 px) expands 1x → 1.6x while fading .35 → 0, 2.4 s loop, start offset per marker by index. |
| Markers, elevated band | Same ring at .18 → 0, 3.2 s. Low band: none. |
| Selected marker | The dashed ring rotates one turn every 20 s; one ripple every 3 s. |
| Header | The "LIVE"-style dots (coverage ok indicator if any, live news dot) pulse opacity .55 ↔ 1 over 1.4 s. The globe icon's meridian ellipse breathes `rx` 4.2 → 1 → 4.2 over 6 s (a turning-globe suggestion; the map itself never rotates). The active tab bar's glow breathes 8 px ↔ 12 px over 3 s. |
| Glass panels | A 1 px scan line (`linear-gradient(90deg, transparent, rgba(159,196,255,.14), transparent)`, full panel width) sweeps top to bottom every 9 s (left panel), 11 s (right), 13 s (bottom), 1.2 s travel, linear. Corner brackets dip to opacity .5 and back on an 8 s cycle, offset per corner by 2 s. |
| Sparkline end dots | Glow breathes 6 px ↔ 10 px over 2 s. |
| Gauges | Static while idle (they react on hover and on update). |
| Distribution | The MEAN marker's glow breathes with the sparkline dots. |
| AI alerts | If more rows exist than fit, the list advances one row every 6 s (rows slide up 1 row height, the top one fades, the next one enters below) and loops. With the sample data at 1440 x 810 three rows fit and the fourth cycles in. |
| Upcoming events | The next event's lit importance dots pulse together (opacity .6 ↔ 1, 1.6 s). |
| Markets | In design mode a seeded fake tick hits a random row every 5 to 9 s: the change value counts by ±0.1 %, its cell background flashes the direction color at 20 % and fades over 600 ms. (At wire-up the same effect runs on real price updates.) |
| Live news | The LIVE dot pulses; the play triangle has a slow glow breath (2.6 s). |
| News cards | Static while idle. |

## 5. Hover and focus

| Element | Hover | Notes |
|---|---|---|
| Marker | scale 1.25 (150 ms), ring glow (`drop-shadow` on the small SVG is fine), tooltip chip rises 6 px and fades in (160 ms); the country land path under it highlights (`fill: #1b2744; stroke-opacity: .6`, 150 ms) | tooltip: name, score, weekly delta |
| Land path (no marker) | highlight as above, cursor default | shows which country the cursor is over |
| Buttons, select, chips, GitHub, fullscreen, Detail | border → `rgba(159,196,255,.8)`, background → `rgba(159,196,255,.12)`, text → bright (150 ms); the Detail arrow nudges x +3 px | `:active` scales .98 |
| Nav tabs | the inactive tab's text brightens and a 50 %-opacity bar slides in from the left (200 ms) | |
| News cards | rises 2 px, thumbnail brightens 15 %, title → `#fff` (200 ms) | |
| List rows (alerts, events, markets, countries) | background `rgba(159,196,255,.06)`; alert rows widen the severity border 2 → 3 px; country rows show a right-pointing chevron | country rows are selectable |
| Gauges | arc stroke 5 → 6, title → bright | |
| Sparklines | a vertical cursor line and a value chip follow the pointer (optional, cheap, do it if the phase is on time) | |
| Keyboard focus | `outline: 1px solid var(--blue); outline-offset: 2px` via `:focus-visible` | every link, button, marker and list row is focusable |

## 6. Deliverable for review

When the choreography phase is done, capture the sequence as described in `VERIFY.md` (frames at 250 / 900 / 1800 / 4500 ms,
plus the update shots). Eli reviews the animations live in the browser, so also write a short "how to see each animation" list in
`BUILD_LOG.md`: which click or key triggers which update animation, and which URL flags exist.

# Country Detail page: animation spec

Same rules as the World Map's `ANIMATION_SPEC.md` section 1 (transform and opacity only, one timeline in
`lib/country/animation.ts`, the same easings and library, `prefers-reduced-motion`, the `still`, `t` and `nomotion` flags,
pause when the tab is hidden, 60 fps). The settled frame must match the reference; animation is how it gets there.

Two things are specific to this page. The **chart** is the centerpiece, so its load-in is the longest single sequence and
every other element waits for the risk line to finish drawing before it lands. The **Risk Pulse** sphere never settles: it
runs its SMIL loops forever (that is the design), so `still=1` pauses it with `document.getAnimations()` / `pauseAnimations()`
on the SVG rather than hiding it.

## 1. Load sequence (times from first paint, after fonts are ready)

| t (ms) | Element | Motion |
|---|---|---|
| 0 | Background | As on the World Map (color fade, grid, glows). |
| 300 | Header | As on the World Map; the country chip types its name in (20 ms per character) after the chip's box fades in. |
| 500 | Chart frame | The four corner brackets draw (each arm scales from 0, 250 ms). The risk axis labels and the category axis fade in bottom to top (40 ms apart) with the axis line drawing upward. Major gridlines fade in (300 ms), then minor ones (200 ms). The top ruler ticks and the x-axis diamonds pop left to right (12 ms apart). X labels fade up 4 px, staggered left to right. |
| 800 | Risk line | The line draws left to right over 1100 ms (`pathLength="1"`, dashoffset 1 → 0, linear) with the glow pass drawing 80 ms behind it. The area fill is revealed by a `clip-path: inset(0 100% 0 0)` → `inset(0)` sweep locked to the same 1100 ms so it never leads the line. Each risk dot pops (scale 0 → 1.3 → 1, 220 ms) when the line reaches its x (delay `800 + 1100 * i / (N - 1)`). |
| per week | Spines and markers | 120 ms after its dot pops, a week's spine grows from the risk point outward in both directions (scaleY from the point, 350 ms); its spine caps fade in at the ends; then its four category markers pop at their levels (scale 0 → 1, 200 ms, 30 ms apart in category order). |
| 1900 | Latest point | After the last dot: the hot glow fades in (400 ms); the 16 px ring scales from 1.8x to 1x (350 ms); the dashed 28 px ring fades in and starts rotating; the axis tag slides in from the left (12 px, 300 ms); the four spine labels slide in from the right (12 px, 60 ms apart); the crosshair dashes draw from the point outward (left and down, 400 ms); the MAX and MIN tags drop in last (stem grows, tag fades, 300 ms). |
| 700 | Readout | In parallel with the line: the score counts 0.00 → 0.63 over the line's 1100 ms (so it lands when the line does); the delta triangle pops and the delta counts; `RANK`, `VS WORLD`, `REPEAT SPREAD` type in; the four category deltas count up 60 ms apart; the range buttons fade in with the active one's border brightening. |
| 2100 | Legend | Items fade up 6 px, 50 ms apart; their values count from 0. |
| 900 | Brief | The top hairline draws left to right (400 ms) and its end ticks pop; the right-edge bracket draws top to bottom (500 ms); the title fades (300 ms); the head row's rule draws; the three sections stagger 90 ms: section bar wipes from width 0 to its percentage (350 ms), the paragraph fades up 6 px (400 ms), watch rows slide in from the left 8 px (60 ms apart) with their square popping. |
| 1300 | Risk Pulse | The halo breathes in (scale .8 → 1, opacity 0 → 1, 600 ms). The sphere assembles: nodes appear back to front (sorted by z, 4 ms apart, scale 0 → 1), edges draw with dashoffset in the same back-to-front order (500 ms total), hubs flare (opacity 0 → 1 with a scale 1.6 → 1 pop), particles fade in last (300 ms). The SMIL loops are running underneath from the start, so the sphere is already breathing when it becomes visible. Then the composition rows stagger 70 ms: the data segment grows from 0, the news segment grows from the data end, the final marker slides in from the left edge, ticks fade, the three numbers count; the footer rule draws. |
| 1500 | Feed | Head row fades. Article rows slide in from the left 12 px with opacity, 60 ms apart; the category chips slide in from the right 12 px, 80 ms apart; once both ends of a link exist, its curve draws left to right (dashoffset, 450 ms, 30 ms apart in article order) and the end dots pop as the curve reaches them; each chip's `N ART` counts up as its curves arrive. |
| 1700 | Key inputs | The head rule draws; rows fade up 4 px, 50 ms apart; values count from 0 (keeping their format: `7.8%`, `-0.4`, `61`); trend triangles pop; vintages type in. |
| ~2900 | Done | Idle loops start. |

## 2. Updates

Sources of change in the design phase: the **week picker** (header), the **range toggles** (3M / 6M / 1Y / ALL), navigating to
another country (`/country/ES` from the World Map; the page mounts fresh, so that is a load, not an update), and the Escape key
clearing a chart hover. At wire-up the same handlers run on a live refresh.

- **Range change**: the x domain changes, nothing else. Points that stay slide to their new `PX(i)` (600 ms, count easing) while the risk line morphs (interpolate the point array per frame), spines and markers glide with their week, x labels re-flow (leaving ones fade, new ones fade in), the latest point stays pinned at the right edge and its glow holds; new weeks entering from the left fade in as they slide; the active button's text brightens and its border flashes once. MAX / MIN tags relocate with a fade out, move, fade in (250 / 0 / 250 ms).
- **Week change**: the header sweep (as on the World Map), then: the risk line morphs to the new series (600 ms), dots, spines and markers glide to their new y (600 ms); the readout numbers tween with the direction flash; the latest axis tag and spine labels count; MAX / MIN tags relocate; the legend values count; the brief sections crossfade their text (outgoing fades 200 ms, incoming fades up 300 ms, section by section 90 ms apart) and the section bars re-wipe; the composition bars tween from their previous widths and the final markers glide; key input values count and trend glyphs crossfade; the feed rows swap with the slide-out-left / slide-in-right pattern and the curves redraw. In design mode, picking an earlier week applies the seeded perturbation (`lib/country/perturb.ts`) to every series and text meta so the whole page visibly updates.
- **Risk state change** (when the perturbed score crosses 0.40 or 0.70): the state legend's lit dot moves (old dims over 300 ms, new lights with a glow pop); the sphere crossfades to the newly generated sphere of the other state over 700 ms (two SVGs stacked, opacity crossfade; the halo color transitions with it); debris appears or disappears with the crossfade.
- **Hover on the chart** (pointer over the plot region): a hover crosshair snaps to the nearest week: a 1 px vertical line in `rgba(232,239,255,.5)` at that week, the week's spine brightens to white, its risk dot grows to 9 px, its four markers grow 1 size and fill with their color at .25; a **readout chip** appears 10 px right of the spine (or left, near the right edge): week date (Code 10 px bright), risk (Code 10 px bright) and the four levels (Code 9 px in their colors), on `rgba(8,16,34,.92)` with a 1 px `rgba(159,196,255,.6)` border; the x label of that week turns bright. Moving between weeks animates the crosshair's x (120 ms). Leaving the plot fades everything (200 ms). The article rows whose date falls in the hovered week get a left-border highlight (`var(--blue)`).
- **Hover on an article row**: its curves go to opacity 1 and width 1.8, all other curves dim to .2 (200 ms); the chips it links to brighten (border-left widens to 3 px, label bright) and their `N ART` flashes; the row's impact value glows (`text-shadow` in its color). Hover on a **chip**: the mirror (its curves and linked rows light, the rest dim).
- **Hover on a key input row**: background `rgba(159,196,255,.06)`; the row's category markers elsewhere (its chip in the feed and its composition row) pulse once (scale 1 → 1.3 → 1, 350 ms) so the analyst sees which category the input feeds.
- **Hover on a composition row**: the bar's segments brighten (data .5 → .7) and a chip explains the row (`DATA 2.3 + NEWS 0.2 = 2.5 // 8 OF 12 QUESTIONS ANSWERED`), fading in 6 px below the bar.
- **Hover on a watch row**: the blue square flashes and the date code brightens; the row background as above.
- **Buttons, tabs, links**: as on the World Map.
- **Fullscreen**: as on the World Map.

## 3. Idle loops

| Element | Loop |
|---|---|
| Background | As on the World Map. |
| Latest point | The hot glow breathes (opacity .75 ↔ 1, scale 1 ↔ 1.06, 2.4 s). The dashed 28 px ring rotates one turn every 18 s. |
| Latest spine | Opacity .85 ↔ 1 over 3 s; the spine labels' glow breathes with it. |
| Crosshair dashes | `stroke-dashoffset` runs continuously (7 units per 6 s, linear) so the dashes march toward the latest point. |
| Plot scan line | A 1 px vertical line (`linear-gradient(180deg, transparent, rgba(159,196,255,.18), transparent)`) sweeps the plot left to right every 14 s (2 s travel, linear). |
| Brackets and axes | The frame brackets dip to .6 and back on an 8 s cycle, offset per corner. Axes, gridlines and labels are static. |
| Readout | The score's text-shadow (`0 0 12px rgba(159,196,255,.35)`) breathes over 4 s. The delta triangle for a positive delta pulses opacity .7 ↔ 1 (1.6 s). |
| Brief | The right-edge bracket's gradient slides (background-position, 10 s loop) so the fade appears to travel; each section bar's gradient edge shimmers faintly (a 1 px brighter line at its end, opacity .3 ↔ .7, 3 s). The watch rows' squares blink in turn (one every 2 s, 150 ms flash). |
| Risk Pulse | The SMIL animation as generated (node jitter, edge follow, hub pulse, hot-edge flashes, particles, debris). Nothing added on top. |
| Composition | Final-level markers breathe (opacity .8 ↔ 1, 2 s, offset per row). Positive news segments' glow breathes with them. |
| Feed curves | A travelling spark: every 4 to 7 s a 6 % long bright dash (`#e8efff` at .9) runs along one random curve from the article to the chip (900 ms, linear); the chip's marker flashes when it arrives. In design mode the choice is seeded; paused under `still=1`. |
| Article rows | Static. |
| Key inputs | The `up` trend triangles pulse faintly (opacity .7 ↔ 1, 2.2 s, offset per row); `down` and `flat` are static. The `AS-OF` code is static. |
| Header | As on the World Map. |

## 4. Deliverable for review

The review pack in `VERIFY.md` section 6 plus a "how to see each animation" list in `BUILD_LOG.md`: which hover, click or key
shows which update, which URL flags exist, and the three state URLs (`?state=low`, `?state=medium`, `?state=high`, design
mode only) that force the Risk Pulse state so Eli can watch all three spheres.

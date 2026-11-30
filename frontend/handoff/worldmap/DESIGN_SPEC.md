# World Map page: design spec

Every value below was read out of `reference/world-map-reference.html`, the standalone copy of the approved
artboard. When this document and that file disagree, the file wins. The rendered target is
`reference/world-map-1440x810@2x.png`; the five close-ups in `reference/crops/` show the small text at 3x.

The page was composed on a 1440 x 810 artboard. All sizes here are in those design pixels. Section 2 says how
the page scales to other screens.

---

## 1. Tokens

Put these in `globals.css` as custom properties (and mirror the ones SVG needs in `lib/worldmap/tokens.ts`).
Replace the old amber terminal tokens; keep the `--risk-*` names because `lib/risk.ts` mirrors them.

### Colors

| Token | Value | Used for |
|---|---|---|
| `--bg` | `#060b17` | page background, marker shape fills |
| `--dim` | `#7390c0` | section labels, meta text, axis text, sparkline gridlines |
| `--mid` | `#a9bde2` | body text, values, inactive text |
| `--bright` | `#e8efff` | headings, big numbers, active text |
| `--blue` | `#9fc4ff` | accents: active tab bar, icons, source names, chevrons, borders at higher alpha |
| `--accent` | `#ff8a3d` | "up / worse" deltas, ISO code next to the country name, live dot, FRICTION |
| `--teal` | `#3ed3c6` | "down / better" deltas, market gains, ORDER |
| `--border` | `rgba(118,156,224,.16)` | header bottom rule |
| `--rule` | `rgba(118,156,224,.12)` | row separators in lists |
| `--rule-strong` | `rgba(118,156,224,.35)` | header dividers, distribution baseline |
| `--panel-border` | `rgba(159,196,255,.35)` | glass panel border |
| `--panel-rule` | `rgba(159,196,255,.3)` | rule under a panel's head row |
| `--control-border` | `rgba(159,196,255,.45)` | buttons, select, chips |
| `--control-bg` | `rgba(8,16,34,.7)` | buttons, select, chips |
| `--track` | `rgba(115,144,192,.18)` | bar tracks |
| `--corner` | `#9cc3ff` | corner brackets |
| `--risk-high` | `#ff2d55` | score > 0.70, critical alerts, market losses, high importance |
| `--risk-elev` | `#ffd60a` | 0.50 to 0.70, caution alerts, medium importance |
| `--risk-low` | `#39ff14` | score < 0.50 |
| `--state-calm` | `#4ade80` | risk state legend |
| `--state-active` | `#9fc4ff` | risk state legend (same as blue) |
| `--state-chaotic` | `#ff4d4d` | risk state legend |
| `--cat-friction` | `#ff8a3d` | category FRICTION (marker: circle) |
| `--cat-order` | `#3ed3c6` | category ORDER (marker: square) |
| `--cat-information` | `#b39dff` | category INFORMATION (marker: diamond) |
| `--cat-edge` | `#4f8fe6` | category EDGE (marker: triangle) |
| `--label-warm` | `#ffb982` | "LIVE" label, "HIGHEST RISK" label |
| `--label-cool` | `#7cf29a` | "LOWEST RISK" label |
| `--land` | `#151d31` | country fill |
| `--land-border` | `rgba(159,196,255,.30)` | country borders |
| `--map-label` | `#8ea4cc` at opacity .85 | country names on the map |
| `--terminator` | `#9fc4ff` at opacity .6 | day/night line |

Risk bands (shared with `lib/risk.ts`, do not change): high `> 0.70`, elevated `0.50 to 0.70`, low `< 0.50`.

### Glass panel (left sidebar, right sidebar, bottom bar)

```
background: linear-gradient(180deg, rgba(10,20,44,.66), rgba(6,12,28,.72));
border: 1px solid var(--panel-border);
backdrop-filter: blur(6px);
box-shadow: 0 24px 60px rgba(0,0,0,.65), 0 8px 20px rgba(0,0,0,.45),
            0 0 0 1px rgba(8,16,34,.6) inset, 0 0 36px rgba(63,134,255,.14);
```
The bottom bar's shadow is `0 -18px 50px rgba(0,0,0,.55), 0 0 0 1px rgba(8,16,34,.6) inset, 0 0 36px rgba(63,134,255,.12)`.

Corner brackets on every glass panel: four 9 x 9 px L shapes, 1px `var(--corner)`, placed at `-1px` outside each
corner (top-left has `border-top` + `border-left`, and so on).

### Typography

Two Google fonts, loaded with `next/font/google`:
`Rajdhani` weights 500, 600, 700 (`--font-ui`) and `Share Tech Mono` 400 (`--font-mono`).

Two text primitives cover almost every piece of text on the page. Build them as components (`<Label>` and `<Code>`):

| Primitive | Font | Defaults |
|---|---|---|
| **Label** | Rajdhani 600 | uppercase, `letter-spacing: .16em` (variants .14em, .12em, .1em, .08em, .06em), `white-space: nowrap` |
| **Code** | Share Tech Mono 400 | uppercase, `letter-spacing: .04em`, nowrap, `overflow: hidden; text-overflow: ellipsis; min-width: 0` |

Sizes used: 8, 9, 10, 11, 12, 13, 15 px and the display numbers at 40 px (Rajdhani 600, `line-height: .9`).
Body copy (AI summary) is Rajdhani 500 at 12 px, line-height 1.45. Headlines in cards are Rajdhani 600 at 12 px, line-height 1.25.

---

## 2. Page structure and scaling

### Layers (bottom to top)

1. **Root** `position: relative; width: 100%; height: 100vh; overflow: hidden; color: var(--mid); font: Rajdhani; background-color: var(--bg)` with the background image stack:
   ```
   radial-gradient(ellipse 60% 45% at 28% 22%, rgba(40,84,180,.26), transparent 70%),
   radial-gradient(ellipse 50% 40% at 78% 70%, rgba(30,60,140,.22), transparent 70%),
   linear-gradient(rgba(120,160,230,.055) 1px, transparent 1px),
   linear-gradient(90deg, rgba(120,160,230,.055) 1px, transparent 1px);
   background-size: 100% 100%, 100% 100%, 48px 48px, 48px 48px;
   ```
   (two soft blue glows and a 48 px grid; render the glows as their own elements so they can drift, see the animation spec).
2. **Map layer** `position: absolute; inset: 0; overflow: hidden`. Inside it the **map box**:
   `position: absolute; left: 50%; top: 50%; transform: translate(-50%, -50%); height: 100%; min-width: 100%; aspect-ratio: 2000 / 964`.
   This is "cover" fitting: the map always fills the height, and on 16:9 screens about 120 design px are cropped on each side.
   The basemap SVG fills the box (`width: 100%; height: 100%`) and the 57 markers are positioned in it by percentage.
3. **UI layer** `position: absolute; inset: 0; display: flex; flex-direction: column; padding: 14px 18px 16px; pointer-events: none`
   (children that take input set `pointer-events: auto`).
   - **Header wrapper**: `margin: -14px -18px 0; padding: 14px 18px 0; background: linear-gradient(180deg, rgba(6,11,23,.9) 0%, rgba(6,11,23,.6) 70%, rgba(6,11,23,0) 100%)`. This is the fade that lets the map run behind the header.
   - **Header** (inside the wrapper), see section 3.
   - **Body** `flex: 1; min-height: 0; position: relative`, holding the **overlay grid**:
     `position: absolute; inset: 0; display: grid; grid-template-columns: 420px minmax(0, 1fr) 400px; grid-template-rows: auto minmax(0, 1fr); pointer-events: none`.
     Left sidebar: column 1, row 1, `align-self: start`. Right sidebar: column 3, row 1, `align-self: stretch`. Bottom bar: column 1 / -1, row 2.
     Row 1 is therefore as tall as the left sidebar's content; the right sidebar stretches to match it; the bottom bar takes everything left.
     The sidebars' top edges sit exactly on the header's bottom rule. The bottom bar's bottom edge sits 16 px above the viewport bottom.
4. **Narrow screen gate** (section 8), above everything.

### Scaling to other screens (decision made, do not re-open)

The design only looks like the picture at the artboard's proportions, so the UI scales with the viewport width:

- A **stage** element wraps the whole page. It is laid out at `width: 1440px; height: calc(100vh / var(--s))` and drawn with
  `transform: scale(var(--s)); transform-origin: 0 0`, where `--s = window.innerWidth / 1440` (a unitless number set on
  `<html>` by a small resize effect, and also by an inline script in `<head>` before hydration so there is no flash).
- Result: on a 1920 x 1080 monitor `--s = 1.333` and the screen shows exactly the 1440 x 810 composition, scaled. On a
  16:10 laptop (1440 x 900) `--s = 1` and the extra 90 design px go to the bottom bar (row 2 of the grid), which is the
  only element that may grow. The map box still covers the full stage.
- `reference/world-map-1920x1080-unscaled@2x.png` shows what happens without the stage (the bottom bar swallows a third
  of the screen). That image is a warning, not a target.
- Screenshots in `VERIFY.md` are taken at 1440 x 810 (so `--s = 1`) and compared to the reference; the 1920 x 1080 and
  2560 x 1440 shots must look like the same picture, larger.

Hover, wheel and drag coordinates must be divided by `--s` when converting to stage pixels (one helper in `MapViewport`).

---

## 3. Header

One row, `display: flex; align-items: center; justify-content: space-between; gap: 24px; flex-wrap: nowrap; overflow: hidden; padding: 2px 4px 10px; border-bottom: 1px solid var(--border)`.

### Left group (`flex: 1 1 0; min-width: 0; gap: 12px`)

- **Globe icon**, 22 x 22, stroke `var(--blue)`:
  ```svg
  <svg viewBox="0 0 24 24" width="22" height="22">
    <circle cx="12" cy="12" r="10" fill="rgba(159,196,255,.08)" stroke="#9fc4ff" stroke-width="1.2"/>
    <ellipse cx="12" cy="12" rx="4.2" ry="10" fill="none" stroke="#9fc4ff" stroke-width="1" stroke-opacity=".85"/>
    <line x1="2" y1="12" x2="22" y2="12" stroke="#9fc4ff" stroke-width="1" stroke-opacity=".85"/>
    <path d="M3.6 7.2 Q12 9.6 20.4 7.2" fill="none" stroke="#9fc4ff" stroke-width="1" stroke-opacity=".7"/>
    <path d="M3.6 16.8 Q12 14.4 20.4 16.8" fill="none" stroke="#9fc4ff" stroke-width="1" stroke-opacity=".7"/>
    <line x1="12" y1="2" x2="12" y2="22" stroke="#9fc4ff" stroke-width=".8" stroke-opacity=".5"/>
    <circle cx="12" cy="12" r="1.4" fill="#ffffff"/>
  </svg>
  ```
- **Title** `<h1>`: "AI Country Risk", Rajdhani 600, 12 px, `letter-spacing: .2em`, uppercase, `var(--bright)`.
- **Divider**: `width: 1px; height: 16px; background: var(--rule-strong)`.
- **Week picker**: a `<label>` with a Label "WK OF" (9 px, dim) and a native `<select>` styled as a control:
  Share Tech Mono 10 px, `.04em`, uppercase, `var(--mid)`, `background: var(--control-bg)`, `border: 1px solid var(--control-border)`,
  `padding: 4px 24px 4px 8px; min-height: 28px; appearance: none`, with a chevron drawn as two 5 x 5 gradient triangles:
  `background-image: linear-gradient(45deg, transparent 50%, var(--blue) 50%), linear-gradient(135deg, var(--blue) 50%, transparent 50%); background-position: calc(100% - 13px) 55%, calc(100% - 8px) 55%; background-size: 5px 5px, 5px 5px; background-repeat: no-repeat`.
  Options are the 16 weeks in `sample-data/world.json` newest first, formatted `OCT 19, 2026`.

### Middle: page tabs (`<nav>`, `flex: none; display: flex; gap: 2px; border-bottom: 1px solid rgba(118,156,224,.25)`)

Two tabs only: **WORLD MAP** (active) and **COUNTRY DETAIL** (link to `/country/<selected iso2>`).
Tab: `position: relative; padding: 6px 12px; min-height: 32px`, Rajdhani 700, 10 px, `.18em`, uppercase.
Active: text `var(--bright)` plus a bar `position: absolute; left: 0; right: 0; bottom: -1px; height: 2px; background: var(--blue); box-shadow: 0 0 8px var(--blue)`.
Inactive: text `var(--dim)`, no bar.

### Right group (`flex: 1 1 0; justify-content: flex-end; gap: 14px`)

- **Fullscreen button**: 28 x 28, `background: var(--control-bg); border: 1px solid var(--control-border)`, icon 16 px:
  `<path d="M3 8V3h5M12 3h5v5M17 12v5h-5M8 17H3v-5" fill="none" stroke="#9fc4ff" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>` in a `0 0 20 20` box.
  Click toggles `document.documentElement.requestFullscreen()` / `exitFullscreen()`.
- **Status item** "COVERAGE" + `57 / 57`: Label 9 px dim, gap 7 px, Code 10 px mid. (The reference PNG says 48 / 48; use the sample data's 57 / 57.)
- Divider.
- **Status item** "MODEL" + `GPT-4O // V4`.
- Divider.
- **GitHub button**: `<a href="https://github.com/EliFebres/ai-country-risk" target="_blank" rel="noopener">`, `min-height: 28px; padding: 0 10px; gap: 8px`,
  `border: 1px solid var(--control-border); background: var(--control-bg)`, Rajdhani 700, 10 px, `.16em`, uppercase, `var(--bright)`, text "GitHub".
  The icon is GitHub's official mark (white), 16 px. Download it from GitHub's logo page (github.com/logos) and save it as
  `public/brand/github-mark-white.svg`. Do not draw or approximate the mark. (The reference shows a branch glyph there; that was a stand-in.)

---

## 4. Map layer

### Basemap

Source: `reference/basemap.svg` (2000 x 964 viewBox, Web Mercator, latitude clipped to -56 .. 72, Natural Earth 1:110m outlines).
Groups: `#land` (176 `<path>` elements, each with `id="c-<slug>"`, `data-name`, and `data-iso3` where Natural Earth has one),
`#terminator` (one path, frozen at Oct 19 2026 6:00 PM UTC), `#labels` (74 `<text>` elements).

Styles (already on the groups): land `fill: #151d31; stroke: rgba(159,196,255,.30); stroke-width: 1.1; stroke-linejoin: round`;
labels `font-family: Rajdhani; font-weight: 600; fill: #8ea4cc; fill-opacity: .85; text-anchor: middle; letter-spacing: 1`,
sizes 20 / 16 / 13 by country area; terminator `stroke: #9fc4ff; stroke-opacity: .6; stroke-width: 1.4; fill: none`.

Render it **inline** (not as an `<img>`) so countries can be hovered and the terminator can be replaced by the live one:
a one-time script (`scripts/design/import-basemap.mjs`) converts the SVG into `lib/worldmap/land.ts` (array of `{ id, name, iso3, d }`)
and `lib/worldmap/labels.ts` (`{ text, x, y, size }`), and `Basemap.tsx` renders them. Keep `projection.json`'s numbers in
`lib/worldmap/projection.ts`:

```
LAT_MIN = -56, LAT_MAX = 72, MAP_W = 2000, MAP_H = 964
merc(lat) = ln(tan(pi/4 + lat_rad/2))
x(lon) = (lon + 180) / 360 * MAP_W
y(lat) = (merc(LAT_MAX) - merc(clamp(lat, LAT_MIN, LAT_MAX))) / (merc(LAT_MAX) - merc(LAT_MIN)) * MAP_H
```

### Terminator (day/night line)

Computed in the browser from the current UTC time, as one polyline over longitude -180 .. 180 in 1 degree steps:

```
subsolar(dt):  g = 2*pi/365.25 * (dayOfYear - 1 + hoursUTC/24)
  decl = deg(0.006918 - 0.399912 cos g + 0.070257 sin g - 0.006758 cos 2g + 0.000907 sin 2g - 0.002697 cos 3g + 0.00148 sin 3g)
  eot  = 229.18 (0.000075 + 0.001868 cos g - 0.032077 sin g - 0.014615 cos 2g - 0.040849 sin 2g)      // minutes
  lon  = -15 ((hoursUTC + eot/60) - 12), wrapped to -180 .. 180
terminatorLat(lon) = deg(atan(-cos(rad(lon - subsolarLon)) / tan(rad(decl))))
```
Only the line is drawn (no night shading). In the design phase freeze the clock at `2026-10-19T18:00:00Z` whenever
`?t=` is absent, so screenshots match the reference (`projection.json` records the expected subsolar point: lat -9.89, lon -93.82).

### Risk markers

57 markers, positions in `reference/markers.json` (`x_pct`, `y_pct` of the map box; these come from the repo's
`lib/country-coords.ts` through the projection above, so compute them at runtime from `COUNTRY_COORDS` and the projection
rather than copying the JSON). Each marker:

- Anchor: `position: absolute; left: X%; top: Y%; transform: translate(-50%, -50%); width: 26px; height: 26px`, a link to `/country/<iso2>` with
  `aria-label="<Name>, risk 0.63"` (no native `title`; the hover tooltip below replaces it).
- SVG `viewBox 0 0 26 26`:
  - track ring: `circle r=11 stroke=rgba(255,255,255,.15) stroke-width=4 fill=none`
  - score ring: `circle r=11 stroke=<band color> stroke-width=4 stroke-linecap=round fill=none`, `stroke-dasharray = C C` with `C = 2*pi*11 = 69.12`,
    `stroke-dashoffset = C * (1 - score)`, `transform=rotate(-90 13 13)` (the arc starts at 12 o'clock and sweeps clockwise to the score)
  - disc: `circle r=9 fill=#4a4a4a stroke=rgba(255,255,255,.25) stroke-width=1`
  - text: the score with two decimals, `font: 700 9px system-ui, Arial`, `fill=#fff`, `stroke=rgba(0,0,0,.6) stroke-width=.75 paint-order="stroke fill"`, centered (`text-anchor=middle dominant-baseline=middle`)
- Band color: `colorForRisk(score)` from `lib/risk.ts`.
- Markers draw in the order of `COUNTRY_COORDS`; overlapping markers (Spain over Portugal, Belgium over the Netherlands) are expected at this zoom and are
  one reason the map pans and zooms (section 4, interaction).

Additions that are not in the reference (build them, they are part of the animation spec):

- **Hover**: scale 1.25, tooltip chip above the marker (`background: rgba(8,16,34,.9); border: 1px solid rgba(159,196,255,.6); padding: 2px 8px`,
  name as Label 10 px bright `.12em`, score and weekly delta as Code 10 px), and the country's land path highlights (`fill: #1b2744; stroke-opacity: .6`).
- **Selected**: a white 1.5 px ring at 34 px diameter and a dashed `rgba(255,255,255,.45)` ring at 46 px around the selected country's marker.

### Interaction (decision made)

At 1440 x 810 the two sidebars sit over the Americas and over Asia-Pacific, so markers there are only reachable if the map moves.
The map layer therefore supports: **drag** to pan, **wheel** to zoom about the cursor (1x to 4x, clamped so the map never shows
background inside the stage), **double-click** or the Escape key to return to the default framing, and **select** (click a marker, or
a row in the right sidebar's country lists) which pans and zooms so that marker sits in the free region between the sidebars and above the bottom bar.
The default framing is exactly the reference: scale 1, map box centered. Implement pan and zoom as one transform on a wrapper
inside the map box; markers and labels keep their screen size by inverse scaling (markers) or by staying at the basemap's scale (labels are fine growing).

---

## 5. Left sidebar: selected country

`width: 420px; padding: 12px 16px 12px 14px; display: flex; flex-direction: column; gap: 10px; overflow: hidden`, glass panel, corner brackets.
In the design phase the selected country is **Portugal (PT)**, score 0.63 (the reference shows the placeholders "[COUNTRY] XX"; use the real name, ISO code and flag).

### Head row (`padding-bottom: 10px; border-bottom: 1px solid var(--panel-rule)`)

Left column, gap 4 px:
- line 1 (gap 10 px): **flag** 28 x 20 from `public/flags/PT.svg` (object-fit cover, `border: 1px solid rgba(159,196,255,.4)`; the reference shows an empty box with `background: rgba(159,196,255,.12)`, which is the fallback when a flag is missing);
  **name** Rajdhani 700, 15 px, `.08em`, uppercase, bright; **ISO code** Code 10 px `var(--accent)`;
  **state**: dot 7 px, `border-radius: 50%`, `background: var(--state-active); box-shadow: 0 0 6px var(--state-active)` plus Label "ACTIVE" 9 px mid (gap 5 px).
  State by score: calm `< 0.40`, active `0.40 to 0.70`, chaotic `> 0.70` (these are the risk-state bands used on the Country Detail page; they differ from the marker bands on purpose for now).
- line 2: Code 9 px dim `UPDATED 2D AGO // WK OF OCT 19`.

Right: **Detail button** `<a href="/country/PT">`: `min-height: 28px; padding: 0 10px 0 12px; gap: 8px; border: 1px solid rgba(159,196,255,.5); border-left: 3px solid var(--blue); background: linear-gradient(90deg, rgba(159,196,255,.18), rgba(8,16,34,.7)); box-shadow: 0 0 12px rgba(63,134,255,.25)`,
text "DETAIL" Rajdhani 700, 9 px, `.16em`, bright, then an arrow `→` in `var(--blue)` 12 px with `text-shadow: 0 0 6px var(--blue)`.

### Risk rating row (`display: flex; align-items: center; gap: 16px`)

- Left block (gap 4 px): Label "RISK RATING" 9 px dim; a row with the **score** `0.63` (Rajdhani 600, 40 px, line-height .9, bright) and the **weekly delta** `+0.01` (Code 10 px, `var(--accent)` when up, `var(--teal)` when down, `padding-top: 2px`); Code 9 px dim `AVG OF 57 // 0.54` (the world mean from the sample data; the reference PNG says 0.47).
- **Sparkline** `flex: 1; height: 50px`, 16 weekly points, SVG `viewBox 0 0 100 100; preserveAspectRatio: none`, y = `100 - score*100`:
  three gridlines at y 25 / 50 / 75 (`stroke: #7390c0; stroke-opacity: .18; vector-effect: non-scaling-stroke`), area fill `linear-gradient #9fc4ff .35 → 0` (vertical),
  line `#ffffff` 1.8 px (non-scaling), and an HTML end dot 7 px white with `box-shadow: 0 0 6px #fff` at `left: 100%; top: <last y>%`.

### Section label (used three times here and three times in the right sidebar)

`display: flex; justify-content: space-between; padding: 3px 8px; background: linear-gradient(90deg, rgba(159,196,255,.2) 0 58%, transparent 58%)`.
Title: Label 9 px `.14em` bright. Meta (right): Code 9 px dim.

### Economic indicators (section label "ECONOMIC INDICATORS" / "DATA HALF")

Four **ring gauges** in a row (`gap: 6px`, each `flex: 1`, centered column, gap 4 px):
SVG 48 x 48, `r = 19`, center 24: track `stroke: rgba(159,196,255,.18); stroke-width: 5; fill: rgba(8,16,34,.7)`; progress arc `stroke-width: 5; stroke-linecap: round`,
`dasharray = C C` with `C = 2*pi*19 = 119.38`, `dashoffset = C * (1 - progress)`, rotated -90, colored by the risk bands on `progress`;
value text centered (`y = 27.5`), Share Tech Mono 10 px `#e8efff`. Below: Label 9 px mid `.06em` (title), Code 9 px dim (as-of).
Sample: Rule of law `+0.42` (0.42, WGI 2025), Inflation `7.8%` (0.39, SEP 2026), Interest burden `11.4%` (0.46, FY2025), GDP per capita `+1.9%` (0.46, Q2 2026).

### AI summary (section label "AI SUMMARY" / "WK OF OCT 19")

`<p>` Rajdhani 500, 12 px, line-height 1.45, mid, `padding: 0 2px`, text from the sample data.

### News (section label "NEWS" / "3 LATEST")

Three cards in a row (`gap: 8px`, each `flex: 1 1 0; height: 148px; position: relative; overflow: hidden`), each an `<a target="_blank">`:
`background: rgba(255,255,255,.02); box-shadow: inset 0 0 0 1px rgba(118,156,224,.25)`.
- Top half (absolute, `height: 50%`): the article image (`object-fit: cover`) or, when there is none, the placeholder:
  `background: radial-gradient(100% 100% at 50% 0%, rgba(159,196,255,.08), rgba(255,255,255,.02)); box-shadow: inset 0 0 0 1px rgba(118,156,224,.2)` with a 34 px "paper" icon in `#7390c0`:
  ```svg
  <svg viewBox="0 0 64 64" width="34" height="34" style="color:#7390c0">
    <rect x="6" y="10" width="52" height="44" rx="4" fill="rgba(159,196,255,.08)" stroke="currentColor" stroke-opacity=".5"/>
    <rect x="10" y="14" width="22" height="6" rx="1.5" fill="currentColor" opacity=".8"/>
    <rect x="10" y="24" width="44" height="6" rx="1" fill="currentColor" opacity=".55"/>
    <rect x="10" y="32" width="44" height="6" rx="1" fill="currentColor" opacity=".5"/>
    <rect x="10" y="40" width="28" height="6" rx="1" fill="currentColor" opacity=".45"/>
  </svg>
  ```
- Bottom half (absolute, `height: 50%; padding: 8px 9px; display: flex; flex-direction: column; gap: 4px; background: linear-gradient(180deg, rgba(5,8,16,0) 0%, rgba(5,8,16,.55) 35%, rgba(5,8,16,.85) 100%)`):
  source (Rajdhani 700, 9 px, `.14em`, uppercase, `var(--blue)`, ellipsis), title (Rajdhani 600, 12 px, line-height 1.25, bright, clamped to 3 lines), age (Code 9 px dim, `margin-top: auto`).

---

## 6. Right sidebar: the world

`width: 400px; padding: 12px 16px; gap: 10px; overflow: hidden`, glass panel, corner brackets, stretches to the left sidebar's height.

### Head row (same rule as the left panel)

Left: "WORLD" Rajdhani 700, 15 px, `.08em`, bright; under it Code 9 px dim `57 RATED // WK OF OCT 19`.
Right: **state legend**, three items (gap 12 px): dot 7 px + Label 9 px `.12em`. Items: CALM (`--state-calm`), ACTIVE (`--state-active`), CHAOTIC (`--state-chaotic`).
The item matching the **world mean's** state is lit (opacity 1, `box-shadow: 0 0 6px <color>`, label bright); the others are at opacity .4 with dim labels.

### Global risk score row (`gap: 16px`)

- Left block: Label "GLOBAL RISK SCORE" 9 px dim; `0.54` (40 px display) with the weekly delta beside it (Code 10 px, accent when up, teal when down, dim when zero, written `+0.01` / `-0.01` / `0.00`);
  a row (gap 10 px) with Code 9 px `4 WK -0.01` (colored the same way) and Code 9 px dim `MEAN OF RATED`.
- **World sparkline** `flex: 1; height: 64px; padding-bottom: 14px` for the two date codes under it (`JUL 06` at the left, `OCT 19` at the right, Code 9 px dim, `bottom: -14px`).
  Same construction as the country sparkline but the y domain is **0.38 to 0.60** (`y = 100 - (v - .38) / .22 * 100`), 16 points, white 1.8 px line, white end dot with glow.

### Distribution (section label "DISTRIBUTION" / "BY RISK BAND")

- Strip `height: 26px; border-bottom: 1px solid var(--rule-strong); position: relative`: one tick per rated country, `width: 1px; height: 12px; bottom: 0; left: <score*100>%`, colored by band at opacity .75;
  the **mean** marker `width: 2px; height: 26px; background: #fff; box-shadow: 0 0 6px #fff` with Code 8 px dim "MEAN" centered above it (`top: -2px; transform: translateX(-50%)`).
- Axis: Code 9 px dim `0  0.25  0.50  0.75  1.0`, `justify-content: space-between`.
- **Band bar** `height: 8px; gap: 2px`: three segments with `flex` equal to the counts (23 / 17 / 17), colors low / elev / high at opacity .8.
- Counts: Code 9 px mid `LOW 23`, `ELEVATED 17`, `HIGH 17`, space-between.

### Global category trends (section label "GLOBAL CATEGORY TRENDS" / "MEAN LEVEL // 4 WK")

Four rows (`gap: 5px; padding: 0 2px`), one per category in the order FRICTION, ORDER, INFORMATION, EDGE:
left group `width: 92px; gap: 6px`: the category **marker** (10 px SVG: circle / square / diamond / triangle, `fill: #060b17`, stroke in the category color, 1.3 px) and Label 9 px mid `.08em`;
bar `flex: 1; height: 6px; background: var(--track)` with the fill `width: level / 4 * 100%` in the category color at opacity .8;
value Code 10 px bright, `width: 22px; text-align: right` (`2.1`); 4-week move Code 9 px, `width: 34px; text-align: right`, accent when `> 0`, teal when `< 0`, dim `0.00` when zero.

Category marker shapes (size `s`, stroke `w`, `r = s/2 - w`, `c = s/2`): circle `r`; square from `c-r` with side `2r`; diamond `c,w  s-w,c  c,s-w  w,c`; triangle `c,w  s-w,s-w  w,s-w`.

### Countries (section label "COUNTRIES" / "TOP 5 EACH")

Two columns (`gap: 14px`, each `flex: 1; min-width: 0`): Label "HIGHEST RISK" 9 px `var(--label-warm)` and Label "LOWEST RISK" 9 px `var(--label-cool)`,
then five rows each: `padding: 3px 0; border-bottom: 1px solid var(--rule); gap: 8px`: dot 6 px in the band color, name Rajdhani 500, 11 px, mid, ellipsis, score Code 10 px bright.
Rows are buttons: clicking one selects that country (map pans to it, left sidebar swaps).

---

## 7. Bottom bar

Spans all three columns; `display: flex; gap: 16px; padding: 10px 14px`, glass panel (bottom-bar shadow), corner brackets.
Each column is `display: flex; flex-direction: column; gap: 6px; min-width: 0` with a head row (`justify-content: space-between`): Label 9 px dim on the left, Code 9 px dim on the right.
Lists inside the columns show **whole rows only**: a row that would be clipped is not rendered (measure the available height, or use `grid-auto-rows` with `overflow: hidden` on a wrapper whose height is a multiple of the row height).
The reference PNG shows the fourth alert row cut in half at 1440 x 810; that is a flaw in the reference, not a target.

### Live news (`flex: 0 0 320px`)

Head: "LIVE NEWS"; right side: dot 6 px `var(--accent)` with `box-shadow: 0 0 6px var(--accent)` and Label "LIVE" 9 px `var(--label-warm)`.
Body `flex: 1; background: rgba(4,10,22,.9); border: 1px solid rgba(118,156,224,.25)`, a centered play triangle (CSS border trick: `border-top/bottom: 11px solid transparent; border-left: 18px solid var(--blue); margin-left: 4px`)
and Code 9 px dim `STREAM // [SOURCE]` at `left: 8px; bottom: 6px`. The real stream embed comes at wire-up; keep this box.

### AI alerts (`flex: 3 1 0`)

Head: "AI ALERTS" / `RANKED BY GLOBAL IMPORTANCE`. Rows `gap: 4px`, each an `<a target="_blank">`:
`padding: 5px 8px; background: rgba(8,16,34,.5); border: 1px solid rgba(118,156,224,.14); border-left: 2px solid <severity color>`, two lines:
1. (gap 8 px) rank Code 9 px dim `#1`; severity Rajdhani 700, 9 px, `.12em`, uppercase, in its color (CRITICAL `--risk-high`, CAUTION `--risk-elev`, WATCH `--blue`); topic Code 9 px mid; ISO Code 9 px bright; `WIRE // 6H` Code 9 px dim pushed right (`margin-left: auto`).
2. title Rajdhani 500, 11 px, mid, ellipsis.

### Upcoming events (`flex: 2 1 0`)

Head: "UPCOMING EVENTS" / `LOCAL TIME`. Rows `padding: 4px 0; border-bottom: 1px solid var(--rule); gap: 8px`:
time column `width: 58px`: time Code 10 px bright (`8:30 AM`, 12-hour clock always) over day Code 8 px dim (`TODAY`, `TOMORROW`, `THU`);
event Rajdhani 600, 11 px, mid, ellipsis over country Code 8 px dim uppercase;
importance: three 5 px dots, gap 3 px; lit count 3 / 2 / 1 for high / medium / low in `--risk-high` / `--risk-elev` / `--blue`, unlit `rgba(115,144,192,.3)`.

### Markets (`flex: 2 1 0`)

Head: "MARKETS" / `ETF PROXIES // LABELS ONLY`. Rows `padding: 3px 0; border-bottom: 1px solid var(--rule); gap: 8px`:
ticker Code 10 px bright `width: 36px`; name Rajdhani 500, 11 px, mid, `flex: 1`, ellipsis; last Code 10 px mid; change Code 10 px `width: 46px; text-align: right`, `var(--teal)` when `>= 0` (written `+0.4%`), `var(--risk-high)` when negative.

---

## 8. Narrow screen gate

Shown when `window.innerWidth < 1200` (one constant, `MIN_DESKTOP_WIDTH`). Full-viewport overlay above the page
(`position: fixed; inset: 0; z-index: 100; background: rgba(6,11,23,.92); backdrop-filter: blur(8px); display: grid; place-items: center; padding: 24px`)
with one glass panel (max-width 420 px, corner brackets, padding 24 px) containing: the globe icon (22 px) beside "AI COUNTRY RISK" (the header's title style);
a Label "DESKTOP ONLY FOR NOW" 11 px `.16em` bright; a paragraph (Rajdhani 500, 13 px, line-height 1.5, mid):
"This dashboard has no layout for phones, tablets or narrow windows yet. Open it on a desktop or laptop, or widen the window to at least 1200 px.";
and a Code 10 px dim line with the live viewport width, for example `VIEWPORT 1024 PX // NEEDS 1200`. No dismiss button. The page behind keeps rendering (no crash, no layout work for it).
Below 1200 px the stage still scales, so nothing breaks; the gate just says it is not designed for that size.

---

## 9. Known differences between the reference PNG and what to build

| In the reference | Build this instead | Why |
|---|---|---|
| `[COUNTRY] XX`, empty flag box | `PORTUGAL PT` with `public/flags/PT.svg` | placeholders |
| header `COVERAGE 48 / 48` | `57 / 57` | the sample data has 57 rated countries |
| `AVG OF 57 // 0.47`, global score `0.40`, distribution mean near 0.53 | all three read `0.54` | three sample generators, reconciled in `sample-data/world.json` |
| fourth alert row cut in half | whole rows only | clipped rows look broken |
| branch glyph on the GitHub button | GitHub's official mark | the glyph was a stand-in |
| map labels in Arial (canvas screenshot only) | Rajdhani, as in `world-map-reference.html` | the canvas could not load web fonts inside an image |
| nothing marks the selected country on the map | the selected rings from section 4 | needed once selection exists |

Everything else is a pixel target.

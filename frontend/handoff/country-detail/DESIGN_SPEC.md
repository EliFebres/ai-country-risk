# Country Detail page: design spec

Every value below was read out of `reference/country-detail-reference.html`, the standalone copy of the approved
artboard. When this document and that file disagree, the file wins. The rendered target is
`reference/country-detail-1440x810@2x.png`; the six close-ups in `reference/crops/` show the small text at 3x, and the
Risk Pulse crop exists in all three states (`-low`, `-medium`, `-high`).

The page was composed on a 1440 x 810 artboard, like the World Map. Tokens, text primitives, the stage scaling rule, the
header and the narrow-screen gate are the ones the World Map session built; this document only repeats what this page
adds or changes. The World Map handoff's `DESIGN_SPEC.md` sections 1, 2 (scaling), 3 and 8 still apply.

---

## 1. Page structure

```
root (stage, 1440 x 810 design px)
  padding: 14px 18px 16px; display: flex; flex-direction: column; gap: 12px
  background: the World Map background (color, two glows, 48 px grid). No map layer on this page.
  header (shared component, with the country chip and the COUNTRY DETAIL tab active)
  grid: flex: 1; min-height: 0; display: grid; gap: 14px;
        grid-template-columns: repeat(12, minmax(0, 1fr)); grid-template-rows: minmax(0, 1fr) auto
    brief        column 1 / span 3,  row 1 / span 2
    chart        column 4 / span 6,  row 1
    feed         column 4 / span 6,  row 2
    risk pulse   column 10 / span 3, row 1
    key inputs   column 10 / span 3, row 2
```

Every cell is a **transparent panel**: `position: relative; padding: 6px 8px; min-width: 0; min-height: 0; overflow: hidden;
display: flex; flex-direction: column; gap: 10px` (the chart cell uses `gap: 6px`, the brief cell `gap: 20px`). No background,
no border, no corner brackets: the material floats on the page background. Row 2 is sized by its content (the seven article
rows), row 1 takes the rest, so on taller screens the chart, the brief and the Risk Pulse grow and the bottom row does not.

Column arithmetic at 1440 wide: content width 1404, twelve columns of 104.17 px with 14 px gaps; the brief spans x 18 to 358,
the chart and feed x 372 to 1068, the right cells x 1082 to 1422. Row 1 runs from y 71 (12 px under the header rule) to about
y 532; row 2 from about y 546 to 794.

---

## 2. Header additions

Same header as the World Map (globe, title, divider, week picker, tabs, fullscreen, coverage, model, GitHub) with one insert
between the divider and the week picker: the **country chip**, `display: flex; align-items: center; gap: 8px; padding: 3px 10px 3px 8px;
border: 1px solid var(--control-border); background: var(--control-bg)`: a 6 x 6 px square in `var(--blue)`, the country name
(Rajdhani 700, 12 px, `.1em`, uppercase, bright) and the ISO code (Code 10 px, `var(--accent)`). The reference shows `[COUNTRY] XX`;
build `PORTUGAL PT`. The chip is not a control; country changes come from the World Map or the URL.

The **COUNTRY DETAIL** tab is active here (bright text, blue bar); **WORLD MAP** links to `/`.

---

## 3. Brief (left column): Country Information

The cell holds one card that stretches the full height: `display: flex; flex-direction: column; gap: 10px; flex: 1;
justify-content: space-between; width: 100%; padding: 0 14px 4px 0; position: relative`.

- **Top hairline**: a 10 px tall box with a 1 px line at `top: 4px` (`var(--bright)` at opacity .85) and two 1 x 10 px end ticks in `var(--bright)` at its left and right edges.
- **Right-edge bracket**: `position: absolute; right: 0; top: 40px; bottom: 0; width: 1px; background: linear-gradient(180deg, var(--blue), transparent)` plus a 6 x 1 px tick in `var(--blue)` at `right: 0; top: 40px`.
- **Title** `<h2>` "Country Information": Rajdhani 700, 15 px, `.14em`, uppercase, bright.
- **Head row** (`padding-bottom: 6px; border-bottom: 1px solid rgba(118,156,224,.25)`, space-between): Label 10 px dim `PORTUGAL // MODEL BRIEF` (reference: `[COUNTRY] // MODEL BRIEF`), Code 9 px dim `GENERATED WEEKLY`.
- **Three sections**, each `display: flex; flex-direction: column; gap: 6px`:
  - section header: `padding: 4px 10px; background: linear-gradient(90deg, rgba(159,196,255,.22) 0 <bar>%, transparent <bar>%)`, space-between: Label 10 px `.14em` bright (title) and Code 9 px mid (meta). Bar widths: Current state 64 %, Where it is headed 52 %, Watch list 40 %.
  - body: `padding: 0 10px`.
  - **Current state** (meta `WK 16 // +0.01`): one `<p>` Rajdhani 500, 13 px, line-height 1.6, mid.
  - **Where it is headed** (meta `4 WK VIEW // 0.60 - 0.66`): one `<p>`, same style.
  - **Watch list** (meta `3 ITEMS`): rows `padding: 4px 0; border-bottom: 1px solid rgba(118,156,224,.14)`, space-between: a 4 x 4 px square in `var(--blue)`, text Rajdhani 500, 11 px, mid, ellipsis; right: Code 9 px dim (`THIS WK`, `OCT 24`, `OCT 28`).

Texts are in `sample-data/country.json` under `brief`. The three bodies are what the backend's `country_outlook` and
`watch_item` tables will feed at wire-up (`bullet_summary`, `headed_text`, open watch items).

---

## 4. Chart (center top): Risk score time series

The centerpiece. The cell is a column with `gap: 6px`: top row, plot block, legend row.

### Top row (`display: flex; align-items: flex-start; justify-content: space-between; gap: 12px`)

Left block (`gap: 6px; padding-top: 4px`):
- Label `RISK SCORE // TIME SERIES` 9 px dim.
- Code `RISK SCORE 0 - 1 // CATEGORY LEVELS 0 - 4` 9 px mid.
- **Range toggles**, four buttons in a row (`gap: 4px`): `3M`, `6M`, `1Y`, `ALL`; Rajdhani 700, 9 px, `.14em`, `min-height: 22px; padding: 0 8px; background: transparent; border: 1px solid rgba(159,196,255,.35)`;
  active text `var(--bright)`, inactive `var(--dim)`. Ranges are week counts: 3M = 16 weeks (the reference view), 6M = 28, 1Y = 52, ALL = every week available. Default 3M.

Right block, the **readout** (`align-items: flex-end; gap: 2px`):
- Label `CURRENT RISK SCORE` 9 px dim.
- A baseline row (`gap: 12px`): the weekly delta group (`gap: 6px`: a 10 x 9 px triangle pointing up in `var(--accent)` when the delta is `>= 0`, down in `var(--teal)` otherwise, then Code 11 px in the same color `+0.01 / WK`) and the **score** `0.63` (Rajdhani 600, 34 px, line-height .9, bright).
- A row (`gap: 10px`): Code 9 px mid `RANK 21 / 57` (reference: `RANK 31 / 48`), Code 9 px dim `+0.09 VS WORLD` (reference: `+0.23`), Code 9 px dim `REPEAT SPREAD ±0.04`.
- A row (`gap: 12px`): four groups (`gap: 5px`) of a 9 px category marker and a Code 9 px weekly level delta (`+0.1`, colored accent when `> 0`, teal when `< 0`, dim when `0.0`), then Code 9 px dim `WK Δ BY CATEGORY`.

### Plot block (`display: flex; flex-direction: column; flex: 1; min-height: 0; padding-top: 10px`)

Two parts: the **plot region** `position: relative; flex: 1; min-height: 0; margin: 18px 92px 0 40px` and the **x strip**
`position: relative; height: 24px; margin: 4px 92px 0 40px`. The 40 px left margin holds the risk axis, the 92 px right margin
holds the category axis.

Coordinates. With `N` weeks shown (16 in the reference), index `i` and a value `v` on the 0 to 100 axis
(`risk * 100` for the score, `level * 25` for a category level, so 0..1 and 0..4 share one scale):
`PX(i) = 100 * i / (N - 1)` percent of the plot width, `PY(v) = 100 - v` percent of the plot height. Everything in the
plot is positioned with these percentages, so the plot stretches with the cell and nothing letterboxes.

**SVG layer** (`viewBox="0 0 100 100" preserveAspectRatio="none"`, `position: absolute; inset: 0; width: 100%; height: 100%; overflow: visible`;
every stroke carries `vector-effect="non-scaling-stroke"` so widths are in screen pixels), drawn in this order:
1. Horizontal gridlines at `v = 0, 12.5, 25 .. 100` (nine lines): `stroke: #7390c0`, opacity `.22` for the major ones (multiples of 25), `.08` for the rest, width 1.
2. Vertical gridlines, one per week at `PX(i)`: `#7390c0`, opacity `.12`, width 1, `stroke-dasharray: 2 5`.
3. Latest-week band: a rect from `PX(N-1) - 2.4` to `+ 2.4` (4.8 wide), full height, vertical gradient `#9fc4ff` `.14 → 0`.
4. Area under the risk line: polygon `(0,100) … line points … (PX(N-1),100)`, vertical gradient `#9fc4ff .32` at 0, `#4f8fe6 .08` at 60 %, `#4f8fe6 0` at 100 %.
5. **Spines**, one per week: a vertical line at `PX(i)` from `PY(max) - 4` to `PY(min) + 4`, where max and min are taken over the five values of that week (risk and the four levels); gradient along its length `0 → .75 → .75 → 0` (stops at 0, .2, .8, 1) in `#9fc4ff`, width 1; the latest spine is `#ffffff`, `.95`, width 1.4.
6. Crosshair from the latest point: a horizontal dashed line from `x = 0` to `PX(N-1)` at `PY(risk)` and a vertical one from the point down to `y = 100`; `#ffffff`, opacity `.35`, width 1, `dasharray 3 4`.
7. The **risk line**: first a glow pass (`#9fc4ff`, width 7, opacity `.35`, `filter: blur(.7)` via an SVG filter), then the line (`#ffffff`, width 2.2, round joins and caps).

**HTML overlay** (absolutely positioned children of the plot region; `at(x%, y%)` means `left: x; top: y; transform: translate(-50%, -50%)`):
- Frame brackets: four 12 x 12 px corners, 1.5 px `#9fc4ff` (top-left: top and left borders, and so on), flush with the plot region.
- Top ruler ticks: a 1 x 5 px bar in `#9fc4ff` at opacity `.55` at each `PX(i)`, `top: 0`.
- X-axis diamonds: a 5 x 5 px square rotated 45°, `#9fc4ff` at `.75`, centered on `(PX(i), 100%)`.
- Spine caps: a 9 x 1 px bar at `PX(i)` at `PY(max) - 11px` and `PY(min) + 11px`, opacity `.55` (`.9` on the latest week).
- Risk axis (left gutter): Code 10 px dim labels `0.00 0.25 0.50 0.75 1.00` right-aligned at `left: -8px` (translate `-100%, -50%`) at `PY(0..100 step 25)`; the axis title Code 9 px dim `RISK 0-1` at `left: -8px; top: -14px`, right-aligned.
- Category axis (right gutter): a 1 px vertical line at `left: calc(100% + 62px)` full height (`#7390c0`, `.35`); 6 x 1 px ticks at `calc(100% + 58px)` for `0..4`; Code 10 px dim labels `0 1 2 3 4` at `calc(100% + 68px)`; the title Code 9 px dim `CAT 0-4` at `calc(100% + 58px); top: -14px`.
- Hot glow: a 96 px circle `radial-gradient(circle, rgba(159,196,255,.42), rgba(159,196,255,0) 70%)` centered on the latest point, behind the markers.
- **Category markers**: for each category and week, the category's marker shape (11 px, stroke 1.4; the latest week 13 px, stroke 1.6; fill `#060b17`) at `left: calc(PX(i)% + dx)`, `top: PY(level * 25)%`, with the horizontal nudge `dx`: FRICTION -4 px, ORDER -1.5 px, INFORMATION +1.5 px, EDGE +4 px, so equal levels stay visible side by side.
- **Risk dots**: 7 px white circles at every `(PX(i), PY(risk))`.
- **Latest point**: a 16 px ring (1.2 px `rgba(255,255,255,.9)`) and a 28 px dashed ring (1 px `rgba(255,255,255,.4)`) centered on it.
- **Latest axis tag**: `0.63` in Code 10 px bold, `color: #060b17; background: #e8efff; padding: 2px 6px`, right-aligned at `left: -6px` on the point's y.
- **Latest spine labels**: at `left: calc(PX(N-1)% + 12px)`, on each category's y: Code 10 px in the category color, first letter plus level (`F 2.5`, `O 1.5`, `I 3.6`, `E 2.3`).
- **MAX / MIN tags**: for the highest and lowest risk among the weeks before the latest: a 1 x 18 px stem (`#9fc4ff`, `.6`) above (MAX) or below (MIN) the point starting 8 px away, and a tag 34 px away: Code 9 px bright `MAX 0.62` / `MIN 0.48` on `rgba(8,16,34,.9)`, `border: 1px solid rgba(159,196,255,.5); padding: 1px 6px`.

**X strip**: Code 10 px dim week labels (`JUL 06`) centered on `PX(i)` at `top: 50%`, for every second week that is not one of the last two; the latest week gets the bright tag style (Code 10 px bold on `#e8efff`, `OCT 19`). When more than 16 weeks are shown, label every `ceil(N / 8)`-th week instead of every second.

### Legend row (`display: flex; justify-content: space-between; flex-wrap: wrap; gap: 12px`)

Five items (`gap: 8px`): RISK SCORE with an 18 x 3 px white swatch, Label 9 px `.12em` bright and Code 10 px bright `0.63`;
then FRICTION, ORDER, INFORMATION, EDGE with their 11 px marker, Label 9 px `.12em` mid and the level (Code 10 px bright).

---

## 5. Feed (center bottom): Article feed and category map

Head row (space-between): left (`gap: 12px`) Label 9 px dim `ARTICLE FEED // CATEGORY MAP` and Code 9 px mid `PORTUGAL // LAST 7 ARTICLES`
(reference: `[COUNTRY]`); right Code 9 px dim `IMPACT ON SCORE`.

Body: `display: flex; align-items: stretch; flex: 1; min-height: 0`, three parts:

- **Articles column** `flex: 5 1 0; min-width: 0; display: flex; flex-direction: column`: seven slots, each `flex: 1; min-height: 30px; display: flex; align-items: center` holding one **article row**
  `height: 26px; width: 100%; padding: 0 12px; gap: 12px; background: rgba(8,16,34,.78); border: 1px solid rgba(118,156,224,.14); border-left: 2px solid rgba(159,196,255,.35)`,
  an `<a target="_blank">`: date Code 9 px dim `width: 44px`; headline Rajdhani 500, 11 px, `.02em`, mid, `flex: 1`, ellipsis; source Code 9 px bright; impact Code 9 px `width: 36px; text-align: right`, `var(--accent)` when positive (`+0.02`), `var(--teal)` when negative.
- **Connections** `flex: 0 0 190px; min-width: 90px; position: relative; align-self: stretch`: an SVG (`viewBox 0 0 100 100`, `preserveAspectRatio: none`, `overflow: visible`) with one cubic curve per (article, category) link:
  `M 0 y1 C 52 y1, 48 y2, 100 y2`, where `y1 = (i + .5) / 7 * 100` is the article's slot center and `y2 = (k + .5) / 4 * 100` the category's; stroke in the category color, opacity `.75`, width 1.2 (non-scaling).
  HTML end dots: a 6 px white disc at `left: 0` on each `y1`; an 8 px disc (`#060b17` fill, 1.5 px border in the category color) at `right: 0` on each `y2`.
- **Category column** `flex: 2 1 0`: four slots (same slot rule) with a **chip** `height: 26px; padding: 0 10px 0 12px; gap: 10px; background: rgba(8,16,34,.78); border: 1px solid rgba(118,156,224,.2); border-left: 2px solid <category color>`:
  the 11 px marker, Label 9 px `.12em` bright (the category name, `flex: 1`), Code 9 px dim `3 ART` (the count of linked articles).
  The reference truncates `INFORMATI…` at this width; that is a flaw. Give the chip column `flex: 2.4 1 0` (and the connections `flex: 0 0 170px`) so all four names fit; never shrink the font.

The slot rule keeps the row centers at fixed fractions of the block height, which is what makes the curves land on the rows at any cell height.

---

## 6. Risk Pulse (right top)

Cell content `gap: 10px`:

- Head row (space-between): Label 9 px dim `RISK PULSE // LIVE STATE` and the **state legend** (same component as the World Map's: CALM / ACTIVE / CHAOTIC, lit item by the country's state).
  State by score: calm `< 0.40` (`#4ade80`), active `0.40 to 0.70` (`#9fc4ff`), chaotic `> 0.70` (`#ff4d4d`).
- **Sphere box** `flex: 1 1 0; min-height: 0; max-height: 56%; display: flex; align-items: center; justify-content: center` holding the membrane SVG (`viewBox 0 0 300 300`, `preserveAspectRatio: xMidYMid meet`, `width: 100%; height: 100%; overflow: visible`).
- **Score composition** `flex: 1 1 0; min-height: 0; display: flex; flex-direction: column; justify-content: space-between; gap: 8px`:
  - head row: Label 9 px dim `SCORE COMPOSITION // DATA + NEWS`; right (`gap: 10px`): Code 9 px dim column key and the **RULE A** chip (Rajdhani 600, 9 px, `.14em`, `var(--blue)`, `border: 1px solid rgba(159,196,255,.4); padding: 1px 6px`).
    The reference's key `DATA  NEWS  LEVEL  CHECKLIST` overflows and pushes the chip out of the cell (a flaw): use `DATA  NEWS  LVL  Q` so both fit.
  - four rows (`gap: 10px`): name group `width: 98px; gap: 7px` (11 px marker, Label 9 px `.1em` mid); **bar** `flex: 1; height: 10px; background: var(--track); position: relative` with:
    the data segment from 0 to `data / 4` in the category color at opacity .5; the news segment between `data / 4` and `level / 4`: solid in the category color with `box-shadow: 0 0 6px <color>` when the news delta is positive, hatched (`repeating-linear-gradient(135deg, <color> 0 2px, transparent 2px 5px)`, opacity .9) when negative, nothing when zero;
    the final-level marker `1.5 x 16 px` `#e8efff` at `level / 4` (`top: -3px`); three ticks `1 x 14 px` `rgba(115,144,192,.35)` at 25 / 50 / 75 % (`top: -2px`);
    then Code 9 px dim `width: 60px` right-aligned `2.3 +0.2` (data level and news delta), Code 10 px bright `width: 26px` `2.5` (final level), Code 9 px dim `width: 46px` `Q 8/12` (checklist questions answered / total).
  - footer (`padding-top: 6px; border-top: 1px solid rgba(118,156,224,.14)`, space-between): Code 9 px mid `EVIDENCE 14/20 ARTICLES PASS`, Code 9 px dim `CPI 12D // GDP 48D // WEO APR-26`.

### The membrane sphere

`reference/membrane.py` is the generator the artboard used and `reference/membrane-{low,medium,high}.svg` are its three outputs.
Port the generator to TypeScript (`lib/country/membrane.ts`) with a seeded PRNG (mulberry32 or similar; the Python used seed 5)
so the sphere is built at runtime from the state and is stable between renders. Keep the SMIL `<animate>` approach: it is
what the artboard runs, it is cheap, and it needs no JavaScript per frame. The shape:

| Part | Value |
|---|---|
| Canvas | 300 x 300 viewBox, center 150, radius `R = 108` |
| Nodes | 84 points on a Fibonacci sphere, rotated 22° about x then -16° about y, projected orthographically (`x = c + px * R`, `y = c + py * R`) |
| Edges | each node joined to its 4 nearest neighbors in 3D (deduplicated), drawn back to front; stroke `.7`, round caps, opacity `0.18 + 0.55 * (0.5 + 0.5 * z)` |
| Hot edges | 6 random edges (14 in the high state) in the bright color, width 1.1, flashing `0 → .9 → 0` over `pulse * 1.3` s, start offsets `k * 0.37 mod pulse` |
| Nodes | front (`z > 0`): r 2.4 at opacity .95; back: r 1.6 at .4 |
| Hubs | 9 random front-ish nodes (`z > -0.2`), r 4.2 in the bright color behind a 2.4 blur, opacity `.9 → .25 → .9` over `pulse` s |
| Halo | a circle r `1.32 R` with a radial gradient of the glow color (`.34` at center, `.08` at 70 %, `0` at the edge) |
| Surface particles | 110 dots, r .5 to 1.3, opacity .25 to .8, placed on the sphere at radius `1 .. 1 + spread`, each drifting on its own loop |
| Debris | 0 / 10 / 40 dots (low / medium / high), r 1.4 in the bright color, flung from `1.0..1.1 R` to `1.35 R` (medium) or `1.9 R` (high) while fading, 1.6 to 3.2 s (medium) or .9 to 1.7 s (high) |
| Motion | no whole-body motion: every node has its own closed track of four random offsets within `± amplitude`, its own duration in `[dmin, dmax]` and a random negative start, and every edge animates `x1 y1 x2 y2` to follow its two nodes |

State table (color, bright, glow, amplitude px, duration range s, pulse s, debris, spread):

| State | color | bright | glow | amp | dur | pulse | debris | spread |
|---|---|---|---|---|---|---|---|---|
| low (calm) | `#4ade80` | `#d9ffe6` | `#22c55e` | 0.9 | 4.5 to 7.5 | 5.0 | 0 | .05 |
| medium (active) | `#9fc4ff` | `#eef5ff` | `#5f9bff` | 2.6 | 1.4 to 2.6 | 2.2 | 10 | .10 |
| high (chaotic) | `#ff4d4d` | `#ffe3e3` | `#ff2a2a` | 7.5 | 0.5 to 1.0 | 0.7 | 40 | .38 |

The sphere animates continuously, so screenshots of it never match pixel for pixel; `VERIFY.md` masks it in the diff.

---

## 7. Key inputs (right bottom)

`display: flex; flex-direction: column; justify-content: space-between; flex: 1; min-height: 0`:

- Head row (`padding-bottom: 4px; border-bottom: 1px solid rgba(118,156,224,.25)`, space-between): Label 10 px dim `KEY INPUTS // DATA HALF`, Code 9 px dim `AS-OF OCT 19`.
- Nine rows (`padding: 4px 0; border-bottom: 1px solid rgba(118,156,224,.12); gap: 10px`): the category's 10 px marker; name Rajdhani 500, 11 px, mid, `flex: 1`, ellipsis; value Code 10 px bright `width: 38px; text-align: right`;
  trend glyph in a 10 px box: up = a 8 x 7 px triangle in `var(--accent)`, down = the same pointing down in `var(--teal)`, flat = an 8 x 2 px bar in `var(--dim)` at opacity .7; vintage Code 9 px dim `width: 68px; text-align: right`.

Rows in `sample-data/country.json` under `key_inputs` (three Friction, two Order, two Information, two Edge).

---

## 8. Known differences between the reference PNG and what to build

| In the reference | Build this instead | Why |
|---|---|---|
| `[COUNTRY] XX`, `[COUNTRY] // MODEL BRIEF`, `[COUNTRY] // LAST 7 ARTICLES` | `PORTUGAL PT`, `PORTUGAL // …` | placeholders |
| `RANK 31 / 48`, `+0.23 VS WORLD` | `RANK 21 / 57`, `+0.09 VS WORLD` | reconciled with the World Map sample (57 rated, world mean 0.54) |
| `COVERAGE 48 / 48` | `57 / 57` | same |
| week 15 of the risk line at 0.61 | 0.62 (so the weekly delta reads +0.01 at display precision) | sample precision |
| `INFORMATI…` truncated in the category map | all four names fit (wider chip column) | truncation is a flaw |
| composition key `DATA NEWS LEVEL CHECKL…`, RULE A chip pushed out of view | `DATA  NEWS  LVL  Q` and the chip visible | overflow is a flaw |
| `ORDER -0.0` in the per-category deltas | `0.0` in dim | signed zero |
| map labels, GitHub glyph | as in the World Map spec | same reasons |

Everything else is a pixel target, with the sphere compared by eye (it never stops moving).

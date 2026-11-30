# Verification: screenshots are the test

Same procedure as the World Map handoff's `VERIFY.md`: after every phase you render the page with Playwright, open the PNG
files and look at them, compare them with the reference, log what you saw in `BUILD_LOG.md`, and do not move on with a
visible difference outstanding. Loading without errors is not verification. This file lists only what is different for
this page.

## 1. Setup additions

The three scripts in `<handoff>/verify/` are newer than the copies the World Map session installed in `frontend/scripts/design/`:
`crops.mjs` now takes `--page worldmap|country` and `compare.mjs` takes `--ignore`. Replace the installed copies with these
(the World Map calls keep working: `--page worldmap` is the default).

```bash
cd frontend
cp <handoff>/verify/*.mjs scripts/design/
cp <handoff>/reference/country-detail-1440x810@2x.png design-check/reference-country.png
cp -r <handoff>/reference/crops design-check/reference-country-crops
```

The page URL for every capture: `http://localhost:3000/country/PT?still=1&t=2026-10-19T18:00:00Z`.

## 2. Calls

| Step | Call |
|---|---|
| Timed captures | `node scripts/design/shot.mjs --url "http://localhost:3000/country/PT?still=1&t=2026-10-19T18:00:00Z" --name cd-phase-3` |
| Close-ups | `node scripts/design/crops.mjs --page country --url "…same url…" --name cd-phase-3` |
| Diff (from the key-inputs phase on) | `node scripts/design/compare.mjs --ref design-check/reference-country.png --got design-check/cd-phase-3-1440x810-t4500.png --name cd-phase-3 --ignore "1082,104,340,228"` |

The `--ignore` rectangle (design pixels) is the Risk Pulse sphere box, which animates continuously and would otherwise
dominate the diff. It is drawn grey in the diff image. Judge the sphere by eye against `reference/crops/reference-risk-pulse-medium.png`
(and `-low`, `-high` for the other states, which you reach with `?state=low` / `?state=high` in design mode).

## 3. What to look for on this page

- **The chart's geometry**: the 16 x positions and every y must coincide with the reference crop `chart`. Overlay the blend image:
  a y-mapping error shows as every marker ghosted a few pixels off; an x error as doubled spines. The risk axis labels sit in the
  40 px left margin, the category axis in the 92 px right margin, and the plot's corner brackets touch the margins' inner edges.
- **Marker nudges**: at week 10 (SEP 14) two categories share a level; the reference shows them side by side, not stacked.
- **Latest point stack**: glow behind, dots and markers above the glow, rings above the dots, axis tag and spine labels above everything in the plot.
- **MAX / MIN tags**: MAX above week 15 (`MAX 0.62` in the build, `0.61` in the reference), MIN below week 4 (`MIN 0.48`).
- **Feed curves**: each curve starts exactly at a row's vertical center and ends at a chip's center at every cell height
  (take one capture at 1440 x 900 to check the slot rule holds when row 1 grows).
- **Brief**: the right-edge bracket runs from 40 px below the hairline to the cell bottom; three section bars at 64 / 52 / 40 % of the section width.
- **Risk Pulse**: the sphere box takes at most 56 % of the cell; the composition block below it never clips; the RULE A chip is visible.
- **Key inputs**: nine rows, the last row's rule at the cell bottom, the trend glyph column aligned.
- **Other viewports**: at 1920 x 1080 and 2560 x 1440 the same picture, scaled; at 1440 x 900 only row 1 (chart, brief, pulse) is taller.
- **Console**: zero errors, zero React warnings, and no SMIL warnings.

## 4. Mismatch numbers

With the sphere masked, expect the same bands as the World Map: under 1 % done (red areas all on the known-differences list),
1 to 3 % look at the diff, above 3 % something is misplaced.

## 5. Per-phase checklist

As in the World Map handoff, section 5: build, capture, look, log, fix, repeat, then commit. For this page also capture
**the hover states** of the phase (chart week hover, article row hover, chip hover, key input hover) as soon as they exist,
since the hover design is part of what Eli reviews.

## 6. The final review pack (`design-check/final/country/`, committed)

- `final-1440x810-t{250,900,1800,4500}.png`, `final-1920x1080-t4500.png`, `final-1440x900-t4500.png`, `final-2560x1440-t4500.png`
- `final-diff.png`, `final-side.png`, `final-blend.png` and the mismatch number in `BUILD_LOG.md`
- the six final crops, plus the Risk Pulse crop in the low and high states
- `hover-chart-week10.png` (pointer on week 10's spine, readout chip open), `hover-article-row1.png`, `hover-chip-order.png`,
  `hover-keyinput-row3.png`, `hover-composition-friction.png`
- `range-6M.png`, `range-ALL.png` (settled after clicking the buttons; the sample history extended as `PROMPT.md` says)
- `week-sep-21.png` (settled after picking SEP 21, 2026 in the week picker)
- `state-low.png`, `state-high.png` (`?state=` URLs)
- `reduced-motion-t900.png`
- `gate-1000x800.png` (the shared gate still covers this route)

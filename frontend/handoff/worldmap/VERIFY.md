# Verification: screenshots are the test

"It compiles and the page loads" proves nothing about a design. After every phase you render the page with Playwright,
open the PNG files and look at them, and compare them with the reference. A phase is done when you have looked, written
what you saw into `BUILD_LOG.md`, and the differences you see are all on the known-differences list in `DESIGN_SPEC.md` section 9.

## 1. One-time setup (phase 0)

```bash
cd frontend
npm i -D playwright pixelmatch pngjs
npx playwright install chromium
mkdir -p scripts/design design-check
cp <handoff>/verify/shot.mjs <handoff>/verify/compare.mjs <handoff>/verify/crops.mjs scripts/design/
cp <handoff>/reference/world-map-1440x810@2x.png design-check/reference.png
cp -r <handoff>/reference/crops design-check/reference-crops
```
Add `design-check/*` to `.gitignore` except `design-check/final/` (the review pack is committed).

The dev server must be running (`npm run dev`, port 3000) while the scripts run. Always screenshot with the flags that make the
page deterministic: `http://localhost:3000/?still=1&t=2026-10-19T18:00:00Z`.

## 2. The three scripts

| Script | What it does | Typical call |
|---|---|---|
| `shot.mjs` | Full-page captures at 1440 x 810 (deviceScaleFactor 2) at 250, 900, 1800 and 4500 ms after load, plus the settled frame at 1920 x 1080 and 1280 x 720. Prints console and page errors. | `node scripts/design/shot.mjs --url "http://localhost:3000/?still=1&t=2026-10-19T18:00:00Z" --name phase-5` |
| `compare.mjs` | Pixel-diff of a settled capture against the reference. Writes `-diff.png` (differences in red), `-side.png` (reference left, build right) and `-blend.png` (50 / 50 overlay; misalignment shows as ghosting). Prints the mismatch percentage. | `node scripts/design/compare.mjs --ref design-check/reference.png --got design-check/phase-5-1440x810-t4500.png --name phase-5` |
| `crops.mjs` | The five close-ups (header, left sidebar, right sidebar, bottom bar, map center) at 3x, same boxes as `design-check/reference-crops/`. | `node scripts/design/crops.mjs --url "http://localhost:3000/?still=1&t=2026-10-19T18:00:00Z" --name phase-5` |

Then **look at the files** with the image viewer (the Read tool opens PNGs). Look at the settled frame first, then the crops next to their
reference crops, then the diff, then the mid-load frames.

## 3. What to look for

- **Fonts loaded**: Rajdhani digits are narrow with flat tops; Share Tech Mono is clearly monospaced. If you see a generic sans-serif,
  the font did not load and every size is off. Fix before anything else.
- **Alignment**: sidebar tops on the header rule; bottom bar 16 px above the viewport bottom; the left sidebar 18 px from the left edge;
  corner brackets exactly on the panel corners; the active tab bar on the nav's bottom border.
- **Clipping and overflow**: no scrollbars anywhere; no half rows; text that should ellipsize does; nothing pokes out of a glass panel.
- **Layering**: map behind the header fade; panels above the map and markers; tooltip above everything; the gate above the tooltip.
- **Color and alpha**: compare the glass panels over land versus over ocean in the blend image; the glass tint must read the same.
- **Markers**: 57 rings, arcs starting at 12 o'clock and running clockwise, two-decimal scores readable, Spain overlapping Portugal just like the reference.
- **Mid-load frames**: at 250 ms the background and part of the map; at 900 ms the map fully drawn and markers popping west to east, header in;
  at 1800 ms both sidebars landed and the bottom bar rising; at 4500 ms settled. Nothing should jump, overshoot into a wrong position, or appear twice.
- **Other viewports**: 1920 x 1080 and 1280 x 720 must be the same picture scaled, with the bottom bar the only thing that grows on 16:10.
- **Console**: zero errors and zero React warnings in the script's output.

## 4. Mismatch numbers

`compare.mjs` reports the share of differing pixels. The number only means something once the whole page exists (from the bottom-bar phase onward):

- under 1 %: done, as long as every red area in the diff is on the known-differences list;
- 1 to 3 %: look at the diff; usually a font weight, a letter-spacing or a one-pixel offset repeated across many rows;
- above 3 %: something is misplaced or missing.

Before the page is complete, use the side-by-side and the crops; the percentage will be high because elements are missing.

## 5. Per-phase checklist

For each phase, in this order:

1. Build the phase.
2. Run `shot.mjs`, `crops.mjs` and (from the bottom-bar phase on) `compare.mjs`.
3. Look at every PNG. Write in `BUILD_LOG.md`: the phase, the files, the mismatch number, what differs and whether it is on the known list, what you changed to fix it.
4. Fix and repeat until the phase matches. Do not move on with a visible difference "to fix later".
5. Capture the animation frames (the 250 / 900 / 1800 ms files) and look at them too; the load sequence is part of the phase.
6. Commit the phase.

## 6. The final review pack (`design-check/final/`, committed)

- `final-1440x810-t{250,900,1800,4500}.png`, `final-1920x1080-t4500.png`, `final-1280x720-t4500.png`, `final-2560x1440-t4500.png`
- `final-diff.png`, `final-side.png`, `final-blend.png` and the mismatch number in `BUILD_LOG.md`
- the five final crops
- `hover-marker.png` (pointer on the Spain marker, tooltip open), `hover-tab.png`, `hover-news-card.png`, `hover-alert-row.png`
  (use `page.hover()` in a one-off script, or add a `--hover <selector>` option to `shot.mjs`)
- `selected-ES.png` (after clicking Spain: map panned and zoomed, sidebar swapped) and `week-sep-21.png` (after picking SEP 21, 2026 in the week picker, settled)
- `gate-1000x800.png` (the narrow-screen gate) and `gate-1199x800.png` (one pixel under the threshold, gate shown), `nogate-1200x800.png`
- `reduced-motion-t900.png` (context option `reducedMotion: 'reduce'`, or `?nomotion=1`)

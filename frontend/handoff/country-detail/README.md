# Country Detail handoff

Everything Claude Code needs to build the Country Detail page of the AI Country Risk frontend, design only, on static data.
It assumes the World Map session is done (branch `frontend-worldmap`) and reuses what that session built.

## How to use it

1. Copy this folder into the repo at `frontend/handoff/country-detail/` (the World Map handoff stays at `frontend/handoff/worldmap/`).
2. Open Claude Code in the repo on branch `frontend-worldmap` and paste the contents of `PROMPT.md` as the first message
   (or: "Read frontend/handoff/country-detail/PROMPT.md and follow it").
3. Claude Code works phase by phase, screenshots after each phase, logs to `BUILD_LOG.md` in this folder, commits per phase,
   never pushes, and stops when the design and animations are done. Review `frontend/design-check/final/country/` and the page
   itself at `/country/PT`, then start the wire-up session for both pages.

## What is in here

| Path | What it is |
|---|---|
| `PROMPT.md` | The brief: scope, conventions, decisions, architecture, the ten phases, the stop rule. |
| `DESIGN_SPEC.md` | Every element with exact values, the chart geometry, the sphere generator, the known differences to the PNG. Builds on the World Map spec. |
| `ANIMATION_SPEC.md` | Load sequence, updates, idle loops, hovers for this page. |
| `VERIFY.md` | What changes in the screenshot procedure: the sphere mask, the country crops, the review pack. |
| `reference/country-detail-1440x810@2x.png` | The approved artboard rendered at 1440 x 810. The target. |
| `reference/country-detail-1920x1080-unscaled@2x.png` | The same without stage scaling. Not a target. |
| `reference/crops/` | 3x close-ups: header, brief, chart, feed, key inputs, and the Risk Pulse in the low, medium and high states. |
| `reference/country-detail-reference.html` (+ `-low`, `-high`, `fonts/`) | The artboard as standalone pages, one per risk state. Inline styles are the source of truth. |
| `reference/membrane.py`, `reference/membrane-{low,medium,high}.svg` | The sphere generator the artboard used and its three outputs. |
| `sample-data/country.json` | The static data for Portugal; its shape is the data contract for wire-up. |
| `verify/shot.mjs`, `verify/compare.mjs`, `verify/crops.mjs` | The design scripts, updated: `crops.mjs --page country`, `compare.mjs --ignore` for the sphere. These replace the copies from the World Map handoff. |

## Calls made in the brief that you can veto before starting

- The chart stays a hand-built SVG plus HTML overlay (no charting library), so it fills any cell size exactly as the artboard does.
- Range buttons mean week counts: 3M = 16 weeks (the artboard view), 6M = 28, 1Y = 52, ALL = everything; the sample history is extended backwards to 52 weeks so the other ranges show something.
- The sphere is ported from `membrane.py` with the same SMIL animation approach, seeded so it is stable.
- Two flaws in the artboard are fixed rather than copied: the truncated `INFORMATI…` chip and the composition key that pushes the RULE A chip out of view.
- Rank reads `21 / 57` and `+0.09 VS WORLD` (reconciled with the World Map sample); the reference shows `31 / 48` and `+0.23`.
- A chart hover (crosshair snapping to the nearest week, with a readout chip) and article-to-category hover linking are added; neither is in the artboard.
- Any country not in the roster renders `NOT RATED`; other rated countries get a derived sample.

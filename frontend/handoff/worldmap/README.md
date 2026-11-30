# World Map handoff

Everything Claude Code needs to build the World Map page of the AI Country Risk frontend, design only, on static data.

## How to use it

1. Copy this folder into the repo at `frontend/handoff/worldmap/` (the prompt refers to that path; if you put it
   elsewhere, tell Claude Code where).
2. Open Claude Code in the repo on branch `backend-update` and paste the contents of `PROMPT.md` as the first message
   (or: "Read frontend/handoff/worldmap/PROMPT.md and follow it").
3. Claude Code works phase by phase, screenshots after each phase, logs to `BUILD_LOG.md` in this folder, commits per phase,
   never pushes, and stops when the design and animations are done. Review `frontend/design-check/final/` and the page itself
   in the browser, then start the wire-up session.

## What is in here

| Path | What it is |
|---|---|
| `PROMPT.md` | The brief for Claude Code: scope, conventions, decisions, architecture, the eleven phases, the stop rule. |
| `DESIGN_SPEC.md` | Every element with exact values, read out of the approved artboard. Section 9 lists the few places the build should differ from the PNG. |
| `ANIMATION_SPEC.md` | Load sequence, update animations, idle loops, hover and focus, reduced motion, the URL flags. |
| `VERIFY.md` | The screenshot procedure, how to read the diffs, the per-phase checklist, the final review pack. |
| `reference/world-map-1440x810@2x.png` | The approved artboard rendered at 1440 x 810 (2880 x 1620 pixels). The target. |
| `reference/world-map-1920x1080-unscaled@2x.png` | The same page at 1920 x 1080 without the stage scaling: shows why the scaling rule exists. Not a target. |
| `reference/crops/` | 3x close-ups of the header, both sidebars, the bottom bar and the map center. |
| `reference/world-map-reference.html` (+ `fonts/`) | The artboard as a standalone page. Opens offline. Its inline styles are the source of truth. |
| `reference/basemap.svg` | The Mercator basemap (land, borders, labels, the terminator frozen at Oct 19 2026 6:00 PM UTC), with ids on every country path. |
| `reference/markers.json` | The 57 marker positions (lon, lat and percent of the map box) and country names. |
| `reference/projection.json` | The projection and terminator math, and the map's style numbers. |
| `sample-data/world.json` | The static data the page shows; its shape is the data contract for the later wire-up. |
| `verify/shot.mjs`, `verify/compare.mjs`, `verify/crops.mjs` | Playwright scripts: timed captures, pixel diff against the reference, region close-ups. |

## Calls made in the brief that you can veto before starting

- The UI scales with the viewport width from a 1440 x 810 stage (so a 1920 x 1080 monitor shows the artboard, larger).
- The map pans and zooms; the sidebars cover the Americas and Asia-Pacific at the default framing, exactly as on the canvas.
- The narrow-screen gate appears under 1200 px width.
- Portugal is the sample selected country; the header reads `57 / 57`; the three "world mean" numbers on the canvas (0.47, 0.40, 0.53) become one (0.54).
- Only whole rows render in the bottom bar lists (the canvas clipped the fourth alert in half).
- `maplibre-gl`, `recharts` and Tailwind are removed in the last phase if nothing uses them.

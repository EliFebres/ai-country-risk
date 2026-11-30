// app/lib/worldmap/scale.ts
//
// How big the UI is drawn on a given screen. The page was composed on a 1440 x 810 artboard
// ("design pixels"). Instead of blowing the whole artboard up or down to the screen, the UI stays
// close to one real size: the scale follows the smaller of the two screen ratios but is clamped
// to a narrow band, and any extra screen goes to the map (which always shows the whole world).

/** The artboard the page was composed on, in design pixels. */
export const ARTBOARD = { width: 1440, height: 810 } as const;

/** The UI is never drawn smaller than this... */
export const SCALE_MIN = 0.85;
/** ...or larger than this, whatever the screen. */
export const SCALE_MAX = 1.2;

/**
 * The UI scale for a screen: how many CSS pixels one design pixel takes.
 *
 * @param width - Viewport width in CSS pixels.
 * @param height - Viewport height in CSS pixels.
 */
export function uiScale(width: number, height: number): number {
  const fit = Math.min(width / ARTBOARD.width, height / ARTBOARD.height);
  return Math.min(SCALE_MAX, Math.max(SCALE_MIN, fit));
}

/**
 * The same calculation as a one-line script for `<head>`, so `--s` is set before the first
 * paint and the page never flashes at the wrong size. Built from the constants above, so the two
 * can not drift apart.
 */
export const UI_SCALE_SCRIPT =
  `document.documentElement.style.setProperty('--s', String(Math.min(${SCALE_MAX}, Math.max(${SCALE_MIN}, ` +
  `Math.min(innerWidth / ${ARTBOARD.width}, innerHeight / ${ARTBOARD.height})))));`;

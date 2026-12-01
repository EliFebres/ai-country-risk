// app/lib/worldmap/scale.ts
//
// How big the UI is drawn on a given screen. The page was composed on a 1440 x 810 artboard
// ("design pixels"). Instead of blowing the whole artboard up or down to the screen, the UI stays
// close to one real size, clamped to a narrow band, and any extra screen goes to the map (which
// always shows the whole world).
//
// The scale follows the screen's height. Width only lowers it once the window is too narrow to
// hold the two sidebars with room for the map between them (MIN_STAGE_WIDTH). So narrowing a tall
// window keeps the panels at their size and the bottom bar at its height; the narrower window
// loses room for tables instead (the bottom bar drops them, see BottomBar.tsx).

/** The artboard the page was composed on, in design pixels. */
export const ARTBOARD = { width: 1440, height: 810 } as const;

/**
 * The narrowest the stage may be, in design pixels, before the scale starts shrinking with the
 * window's width: the two sidebars (420 + 400) and the page's side padding (36) leave 344 px of
 * map between them. At 1440 x 810 the scale is still exactly 1, as on the artboard.
 */
export const MIN_STAGE_WIDTH = 1200;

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
  const fit = Math.min(height / ARTBOARD.height, width / MIN_STAGE_WIDTH);
  return Math.min(SCALE_MAX, Math.max(SCALE_MIN, fit));
}

/** Routes whose page is drawn as the whole artboard fitted to the screen (see `fitScale`). */
export const FIT_ROUTE_PREFIX = '/country/';

/**
 * The scale of a page that is drawn as one picture: the whole 1440 x 810 artboard fitted inside
 * the screen, so text, panels and gaps all grow and shrink with the monitor. A screen with another
 * shape than 16:9 gets extra design pixels along its longer side, which the page's grid absorbs.
 * The Country Detail page uses it; the World Map keeps `uiScale`.
 *
 * @param width - Viewport width in CSS pixels.
 * @param height - Viewport height in CSS pixels.
 */
export function fitScale(width: number, height: number): number {
  return Math.min(width / ARTBOARD.width, height / ARTBOARD.height);
}

/**
 * The scale of the page at a path on a given screen.
 *
 * @param pathname - `location.pathname`.
 * @param width - Viewport width in CSS pixels.
 * @param height - Viewport height in CSS pixels.
 */
export function scaleForPath(pathname: string, width: number, height: number): number {
  return pathname.startsWith(FIT_ROUTE_PREFIX) ? fitScale(width, height) : uiScale(width, height);
}

/**
 * The same calculation as a one-line script for `<head>`, so `--s` is set before the first
 * paint and the page never flashes at the wrong size. Built from the constants above, so the two
 * can not drift apart.
 */
export const UI_SCALE_SCRIPT =
  `document.documentElement.style.setProperty('--s', String(location.pathname.startsWith('${FIT_ROUTE_PREFIX}') ` +
  `? Math.min(innerWidth / ${ARTBOARD.width}, innerHeight / ${ARTBOARD.height}) ` +
  `: Math.min(${SCALE_MAX}, Math.max(${SCALE_MIN}, ` +
  `Math.min(innerHeight / ${ARTBOARD.height}, innerWidth / ${MIN_STAGE_WIDTH})))));`;

// How many CSS pixels one design pixel (of the 1440 x 810 artboard) takes on a given screen, for both pages.
// The World Map's UI follows the screen's height within a narrow band, giving extra room to the map; the Country Detail page fits the artboard.

/** The artboard the page was composed on, in design pixels. */
export const ARTBOARD = { width: 1440, height: 810 } as const;

/**
 * The narrowest the World Map stage may be, in design pixels, before the scale shrinks with the window's width.
 * The two sidebars (420 + 400) and side padding (36) leave 344 px of map; at 1440 x 810 the scale is still exactly 1.
 */
const MIN_STAGE_WIDTH = 1200;

/** The World Map's UI is never drawn smaller than this... */
const SCALE_MIN = 0.85;
/** ...or larger than this, whatever the screen. */
const SCALE_MAX = 1.2;

/** The World Map's UI scale for a `width` x `height` CSS-pixel viewport: follows the height, and the width only once too narrow. */
export function uiScale(width: number, height: number): number {
  const fit = Math.min(height / ARTBOARD.height, width / MIN_STAGE_WIDTH);
  return Math.min(SCALE_MAX, Math.max(SCALE_MIN, fit));
}

/** Routes whose page is drawn as the whole artboard fitted to the screen (see `fitScale`). */
const FIT_ROUTE_PREFIX = '/country/';

/**
 * The Country Detail page's scale: the whole artboard fitted inside a `width` x `height` CSS-pixel viewport.
 * A screen that is not 16:9 gets extra design pixels along its longer side, which the page's grid absorbs.
 */
export function fitScale(width: number, height: number): number {
  return Math.min(width / ARTBOARD.width, height / ARTBOARD.height);
}

/** The scale of the page at `pathname` (`location.pathname`) on a `width` x `height` CSS-pixel viewport. */
export function scaleForPath(pathname: string, width: number, height: number): number {
  return pathname.startsWith(FIT_ROUTE_PREFIX) ? fitScale(width, height) : uiScale(width, height);
}

/**
 * `scaleForPath` as a one-line `<head>` script, so `--s` is set before the first paint and the page never flashes at the wrong size.
 * It is built from the same constants, so the two cannot drift apart.
 */
export const UI_SCALE_SCRIPT =
  `document.documentElement.style.setProperty('--s', String(location.pathname.startsWith('${FIT_ROUTE_PREFIX}') ` +
  `? Math.min(innerWidth / ${ARTBOARD.width}, innerHeight / ${ARTBOARD.height}) ` +
  `: Math.min(${SCALE_MAX}, Math.max(${SCALE_MIN}, ` +
  `Math.min(innerHeight / ${ARTBOARD.height}, innerWidth / ${MIN_STAGE_WIDTH})))));`;

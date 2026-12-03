// How many CSS pixels one design pixel (of the 1440 x 810 artboard) takes on a given screen, for both pages.
// The World Map's UI follows the screen's height, so its panels take the same share of the height on every screen; the Country Detail page fits the artboard.

/** The artboard the page was composed on, in design pixels. */
export const ARTBOARD = { width: 1440, height: 810 } as const;

/**
 * The narrowest the World Map stage may be, in design pixels, before the scale shrinks with the window's width.
 * The two sidebars (420 + 400) and side padding (36) leave 344 px of map.
 */
const MIN_STAGE_WIDTH = 1200;

/**
 * The height of the World Map stage on every screen, in design pixels: the scale is the viewport height over this,
 * so a panel of a given design height takes the same share of the screen's height everywhere.
 * It is the stage height of the reference viewport, 1270 CSS px tall drawn at scale 1.2.
 */
const STAGE_HEIGHT = 1270 / 1.2;

/** The World Map's UI scale for a `width` x `height` CSS-pixel viewport: follows the height, and the width only once too narrow. */
export function uiScale(width: number, height: number): number {
  return Math.min(height / STAGE_HEIGHT, width / MIN_STAGE_WIDTH);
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
  `: Math.min(innerHeight / ${STAGE_HEIGHT}, innerWidth / ${MIN_STAGE_WIDTH})));`;

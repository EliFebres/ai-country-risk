// app/lib/country/scale.ts
//
// How large the Country Detail page writes its text. The page is the 1440 x 810 artboard fitted to
// the screen (`fitScale`), so on a 16:9 screen the text already grows with the monitor. A screen
// of another shape has spare design pixels along one side; this turns that spare room into larger
// text inside the cells. The header and the major titles keep their size.

import { ARTBOARD, fitScale } from '../worldmap/scale';

/** The text is never written larger than this multiple of its designed size. */
export const TEXT_SCALE_MAX = 1.3;

/** How much of a wider page's extra width, as a fraction of the artboard, becomes text size. */
const WIDTH_GAIN = 1;
/**
 * The same for a taller page's extra height. Lower: most lines are limited by the width of
 * their column, which a taller page does not add to.
 */
const HEIGHT_GAIN = 0.35;

/** The two text scales of the page. */
export type TextScales = {
  /** For text in rows that can give up width to it (most of the page). */
  text: number;
  /**
   * For text on a line that is already full at the artboard's width (the brief's section
   * headers): it only grows as far as the page has grown wider.
   */
  tight: number;
};

/**
 * The text scales for a screen.
 *
 * @param width - Viewport width in CSS pixels.
 * @param height - Viewport height in CSS pixels.
 */
export function textScales(width: number, height: number): TextScales {
  const scale = fitScale(width, height);
  const wider = width / scale / ARTBOARD.width;
  const taller = height / scale / ARTBOARD.height;
  const text = Math.min(TEXT_SCALE_MAX, 1 + WIDTH_GAIN * (wider - 1) + HEIGHT_GAIN * (taller - 1));
  return { text, tight: Math.min(text, wider) };
}

// How large the Country Detail page writes its text: the spare design pixels of a screen that is not 16:9
// become larger text inside the cells (the header and major titles keep their size).

import { ARTBOARD, fitScale } from '../worldmap/scale';

/** The text is never written larger than this multiple of its designed size. */
const TEXT_SCALE_MAX = 1.3;

/** How much of a wider page's extra width, as a fraction of the artboard, becomes text size. */
const WIDTH_GAIN = 1;
/** The same for a taller page's extra height; lower, as most lines are limited by their column's width. */
const HEIGHT_GAIN = 0.35;

/** The two text scales of the page. */
type TextScales = {
  /** For text in rows that can give up width to it (most of the page). */
  text: number;
  /** For text on a line already full at the artboard's width (the brief's section headers): grows only with width. */
  tight: number;
};

/** The text scales for a viewport of `width` x `height` CSS pixels. */
export function textScales(width: number, height: number): TextScales {
  const scale = fitScale(width, height);
  const wider = width / scale / ARTBOARD.width;
  const taller = height / scale / ARTBOARD.height;
  const text = Math.min(TEXT_SCALE_MAX, 1 + WIDTH_GAIN * (wider - 1) + HEIGHT_GAIN * (taller - 1));
  return { text, tight: Math.min(text, wider) };
}

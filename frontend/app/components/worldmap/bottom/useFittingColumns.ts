'use client';

import { useLayoutEffect, useState, type RefObject } from 'react';

/** A bottom bar column that can be dropped when the bar is too narrow, with its layout share. */
export type FlexColumn = {
  key: string;
  /** Its flex-grow: its share of the room left after the live news box. */
  grow: number;
  /**
   * The narrowest it can be without cutting its content, in design pixels. Measured from the
   * content itself (see the values in BottomBar.tsx); below this the column is dropped.
   */
  minWidth: number;
  /**
   * Also dropped when the browser window is this wide or narrower (CSS pixels), so tables leave as
   * the window narrows instead of everything just shrinking with the UI scale. Omitted: never.
   */
  dropAtWindowWidth?: number;
};

/** Space between the bar's columns, in design pixels (matches .bar's gap in BottomBar.module.css). */
const COLUMN_GAP = 16;
/**
 * The live news box gives up width before any table is dropped, but never below this (design
 * pixels): narrower than this the video is too small to watch.
 */
const LIVE_MIN_WIDTH = 280;

/** How many columns fit, and how wide the live news box may then be. */
export type ColumnFit = {
  /** How many of the droppable columns to show, from the left. */
  count: number;
  /** The live news box's widest allowed width, in design pixels. */
  liveMax: number;
};

/**
 * The room a set of columns needs: enough that, sharing it by their flex-grow, every one gets at
 * least its minimum width (plus the gaps before them).
 */
function roomNeeded(columns: FlexColumn[]): number {
  const totalGrow = columns.reduce((sum, column) => sum + column.grow, 0);
  const perGrow = Math.max(...columns.map((column) => column.minWidth / column.grow));
  return perGrow * totalGrow + COLUMN_GAP * columns.length;
}

/**
 * Fits the bottom bar's columns to its width, dropping from the right (the end of the list); the
 * first column always stays. Two rules, and a column is dropped when either says so:
 *
 * - Window width: the window is at or under a column's `dropAtWindowWidth`. The UI scales with
 *   the window, so without this a narrower window only shrinks everything and never drops anything.
 * - Content: the columns would go below their measured `minWidth` (design pixels) even with the live
 *   news box shrunk to LIVE_MIN_WIDTH. The live box gives up width before any table is dropped.
 *
 * Re-measures whenever the bar or the window changes size.
 *
 * @param measure - An element covering the bar's content box (absolutely positioned inside it).
 * @param columns - The droppable columns, left to right.
 */
export function useFittingColumns(measure: RefObject<HTMLElement | null>, columns: FlexColumn[]): ColumnFit {
  const [fit, setFit] = useState<ColumnFit>({ count: columns.length, liveMax: Number.MAX_SAFE_INTEGER });

  useLayoutEffect(() => {
    const room = measure.current;
    if (!room) return;
    const update = () => {
      // offsetWidth is in layout (design) pixels, unaffected by the stage's scale transform.
      const width = room.offsetWidth;
      let count = columns.length;
      const tooNarrow = (column: FlexColumn) =>
        column.dropAtWindowWidth !== undefined && window.innerWidth <= column.dropAtWindowWidth;
      const fits = (shown: FlexColumn[]) => !shown.some(tooNarrow) && width - roomNeeded(shown) >= LIVE_MIN_WIDTH;
      while (count > 1 && !fits(columns.slice(0, count))) count -= 1;
      const liveMax = Math.max(LIVE_MIN_WIDTH, Math.floor(width - roomNeeded(columns.slice(0, count))));
      setFit((current) => (current.count === count && current.liveMax === liveMax ? current : { count, liveMax }));
    };
    update();
    // The bar's layout width does not change while the UI scale absorbs a resize, so the window's
    // own resizes are watched too.
    const observer = new ResizeObserver(update);
    observer.observe(room);
    window.addEventListener('resize', update);
    return () => {
      observer.disconnect();
      window.removeEventListener('resize', update);
    };
    // The column list is a module constant.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [measure]);

  return fit;
}

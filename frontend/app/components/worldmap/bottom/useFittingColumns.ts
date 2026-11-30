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
  /**
   * Instead of a column of its own, it may sit under the video in the live column: when the bar is
   * tall enough that the video would leave an empty gap under it, or when it no longer fits beside.
   */
  stackable?: boolean;
};

/** Space between the bar's columns, in design pixels (matches .bar's gap in BottomBar.module.css). */
const COLUMN_GAP = 16;
/**
 * The live news box gives up width before any table is dropped, but never below this (design
 * pixels): narrower than this the video is too small to watch.
 */
const LIVE_MIN_WIDTH = 280;
/** The live news box never takes more than this share of the bar's width. */
const LIVE_MAX_SHARE = 0.5;
/**
 * The live column's head row and the gap under it, in design pixels: the Label (9 px) at the
 * bottom bar's text scale (1.05) on Rajdhani's line height, plus the column's 6 px gap.
 */
const LIVE_HEAD = 23;
/**
 * A gap this tall (design px) under the video reads as empty space, so a stackable table moves
 * under the video to fill it.
 */
const STACK_WHEN_GAP = 40;
/** With a table under it, the video takes at most this share of the live column's height. */
const STACKED_VIDEO_SHARE = 0.56;
/** The least height (design px) a table under the video needs: its head, a day header, two events. */
const STACK_MIN_HEIGHT = 130;

/** How many columns fit, how wide the live news box may be, and what sits under the video. */
export type ColumnFit = {
  /** How many of the droppable columns to show as columns, from the left. */
  count: number;
  /** The live news box's widest allowed width, in design pixels. */
  liveMax: number;
  /** The key of the column shown under the video instead, if any. */
  stacked: string | null;
};

/**
 * The room a set of columns needs: enough that, sharing it by their flex-grow, every one gets at
 * least its minimum width (plus the gaps before them).
 */
function roomNeeded(columns: FlexColumn[]): number {
  if (columns.length === 0) return 0;
  const totalGrow = columns.reduce((sum, column) => sum + column.grow, 0);
  const perGrow = Math.max(...columns.map((column) => column.minWidth / column.grow));
  return perGrow * totalGrow + COLUMN_GAP * columns.length;
}

/**
 * Fits the bottom bar's columns to its size, dropping from the right (the end of the list); the
 * first column always stays. A column is dropped when either rule says so:
 *
 * - Window width: the window is at or under a column's `dropAtWindowWidth`.
 * - Content: the columns would go below their measured `minWidth` (design pixels) even with the live
 *   news box shrunk to LIVE_MIN_WIDTH. The live box gives up width before any table is dropped.
 *
 * The live box may take up to half the bar, but never more than the shown tables leave. Its video
 * is 16:9, so on a tall, narrow bar it leaves height empty under it; then the last shown (or the
 * first dropped) column, if `stackable`, moves under the video, and the video gives up some
 * height (to STACKED_VIDEO_SHARE) so that table gets a usable share.
 *
 * Re-measures whenever the bar or the window changes size.
 *
 * @param measure - An element covering the bar's content box (absolutely positioned inside it).
 * @param columns - The droppable columns, left to right.
 */
export function useFittingColumns(measure: RefObject<HTMLElement | null>, columns: FlexColumn[]): ColumnFit {
  const [fit, setFit] = useState<ColumnFit>({ count: columns.length, liveMax: Number.MAX_SAFE_INTEGER, stacked: null });

  useLayoutEffect(() => {
    const room = measure.current;
    if (!room) return;
    const update = () => {
      // offsetWidth/Height are in layout (design) pixels, unaffected by the stage's scale transform.
      const width = room.offsetWidth;
      const videoRoom = room.offsetHeight - LIVE_HEAD;
      const tooNarrow = (column: FlexColumn) =>
        column.dropAtWindowWidth !== undefined && window.innerWidth <= column.dropAtWindowWidth;
      const fits = (shown: FlexColumn[]) => !shown.some(tooNarrow) && width - roomNeeded(shown) >= LIVE_MIN_WIDTH;
      const liveMaxFor = (shown: FlexColumn[]) =>
        Math.min(Math.max(LIVE_MIN_WIDTH, Math.floor(width - roomNeeded(shown))), Math.floor(width * LIVE_MAX_SHARE));
      /** The empty height under a 16:9 video at most `liveMax` wide. */
      const gapUnder = (liveMax: number) => videoRoom - (Math.min((videoRoom * 16) / 9, liveMax) * 9) / 16;

      let count = columns.length;
      while (count > 1 && !fits(columns.slice(0, count))) count -= 1;
      let next: ColumnFit = { count, liveMax: liveMaxFor(columns.slice(0, count)), stacked: null };

      // Which column could go under the video: the last one shown when the video leaves a gap, or
      // else the first one dropped.
      const last = columns[count - 1];
      const candidate =
        count > 1 && last.stackable && gapUnder(next.liveMax) >= STACK_WHEN_GAP
          ? { column: last, count: count - 1 }
          : count < columns.length && columns[count].stackable
            ? { column: columns[count], count }
            : null;
      if (candidate) {
        const shown = columns.slice(0, candidate.count);
        const liveMax = Math.min(liveMaxFor(shown), Math.floor(((videoRoom * STACKED_VIDEO_SHARE) * 16) / 9));
        if (liveMax >= LIVE_MIN_WIDTH && gapUnder(liveMax) >= STACK_MIN_HEIGHT) {
          next = { count: candidate.count, liveMax, stacked: candidate.column.key };
        }
      }

      setFit((current) =>
        current.count === next.count && current.liveMax === next.liveMax && current.stacked === next.stacked
          ? current
          : next,
      );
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

'use client';

import { useLayoutEffect, useState, type RefObject } from 'react';

/** A bottom bar column that can be dropped when the bar is too narrow, with its layout share. */
export type FlexColumn = {
  key: string;
  /** Its flex-grow: its share of the room left after the live news box. */
  grow: number;
  /** The narrowest it can be without cutting its content, in design pixels; below this it is dropped. */
  minWidth: number;
  /** Also dropped when the bar's content box is at or under this width (design px), so tables leave before the video is squeezed to its minimum. */
  dropAtBarWidth?: number;
  /** May sit under the video instead: when the video leaves an empty gap, or when it no longer fits beside. */
  stackable?: boolean;
};

/** Space between the bar's columns, in design pixels (matches .bar's gap in BottomBar.module.css). */
const COLUMN_GAP = 16;
/** The live box shrinks before any table is dropped, but not below this (design px): smaller is unwatchable. */
const LIVE_MIN_WIDTH = 280;
/** The live news box never takes more than this share of the bar's width. */
const LIVE_MAX_SHARE = 0.5;
/** The live column's head row plus the gap under it, in design px (9 px label at 1.05 text scale and the 1.2 head scale, 6 px gap). */
const LIVE_HEAD = 26;
/** A gap this tall (design px) under the video reads as empty, so a stackable table moves in to fill it. */
const STACK_WHEN_GAP = 40;
/** With a table under it, the video takes at most this share of the live column's height. */
const STACKED_VIDEO_SHARE = 0.56;
/** The least height (design px) a table under the video needs: its head, a day header, two events. */
const STACK_MIN_HEIGHT = 130;

/** How many columns fit, how wide the live news box may be, and what sits under the video. */
type ColumnFit = {
  /** How many of the droppable columns to show as columns, from the left. */
  count: number;
  /** The live news box's widest allowed width, in design pixels. */
  liveMax: number;
  /** The key of the column shown under the video instead, if any. */
  stacked: string | null;
};

/** The room a set of columns needs so that, shared by flex-grow, each gets at least its minimum width. */
function roomNeeded(columns: FlexColumn[]): number {
  if (columns.length === 0) return 0;
  const totalGrow = columns.reduce((sum, column) => sum + column.grow, 0);
  const perGrow = Math.max(...columns.map((column) => column.minWidth / column.grow));
  return perGrow * totalGrow + COLUMN_GAP * columns.length;
}

/**
 * Fits the bottom bar's columns to the box `measure` covers, dropping from the right (the first always stays).
 * A column goes when the box is at or under its `dropAtBarWidth`, or when even a LIVE_MIN_WIDTH video
 * leaves it under its `minWidth`. If the 16:9 video would leave empty height, a `stackable` column moves under it.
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
      const tooNarrow = (column: FlexColumn) => column.dropAtBarWidth !== undefined && width <= column.dropAtBarWidth;
      const fits = (shown: FlexColumn[]) => !shown.some(tooNarrow) && width - roomNeeded(shown) >= LIVE_MIN_WIDTH;
      const liveMaxFor = (shown: FlexColumn[]) =>
        Math.min(Math.max(LIVE_MIN_WIDTH, Math.floor(width - roomNeeded(shown))), Math.floor(width * LIVE_MAX_SHARE));
      /** The empty height under a 16:9 video at most `liveMax` wide. */
      const gapUnder = (liveMax: number) => videoRoom - (Math.min((videoRoom * 16) / 9, liveMax) * 9) / 16;

      let count = columns.length;
      while (count > 1 && !fits(columns.slice(0, count))) count -= 1;
      let next: ColumnFit = { count, liveMax: liveMaxFor(columns.slice(0, count)), stacked: null };

      // Under the video: the last shown column if the video leaves a gap, else the first dropped one.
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
    // The UI scale can absorb a resize without changing the bar's layout width, so watch the window too.
    const observer = new ResizeObserver(update);
    observer.observe(room);
    window.addEventListener('resize', update);
    return () => {
      observer.disconnect();
      window.removeEventListener('resize', update);
    };
    // `columns` is left out of the deps: callers pass a module constant.
  }, [measure]);

  return fit;
}

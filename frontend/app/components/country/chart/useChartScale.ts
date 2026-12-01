'use client';

import { useEffect, useMemo, useRef, useState } from 'react';
import { animate } from 'motion/react';
import { EASE, sec } from '@/app/lib/worldmap/animation';
import { CATEGORIES } from '@/app/lib/worldmap/tokens';
import type { Category } from '@/app/lib/worldmap/types';
import { CD } from '@/app/lib/country/animation';
import type { CountrySnapshot, RangeKey } from '@/app/lib/country/types';
import { useLoad } from '../../worldmap/LoadContext';

/** Weeks each range shows; null is every week available (DESIGN_SPEC section 4). */
export const RANGE_WEEKS: Record<RangeKey, number | null> = { '3M': 16, '6M': 28, '1Y': 52, ALL: null };

/** Up to this many weeks, every second week is labelled; above it, about eight labels are spread. */
const DENSE_LABEL_WEEKS = 16;
/** Target number of x labels when more than `DENSE_LABEL_WEEKS` weeks are shown. */
const SPARSE_LABELS = 8;
/** How far a spine runs past its highest and lowest value, in plot percent. */
export const SPINE_OVERSHOOT = 4;

/** Horizontal position of week `i` of `n`, in percent of the plot width. */
export const PX = (i: number, n: number): number => (n > 1 ? (100 * i) / (n - 1) : 100);
/** Vertical position of a value on the shared 0 to 100 axis, in percent of the plot height. */
export const PY = (v: number): number => 100 - v;
/** A risk score (0 to 1) on the shared axis. */
export const riskValue = (risk: number): number => risk * 100;
/** A category level (0 to 4) on the shared axis. */
export const levelValue = (level: number): number => level * 25;

/** One week of the visible window. */
export type WeekPoint = {
  /** ISO date of the week. */
  week: string;
  risk: number;
  /** Null where the week has no level for the category: no marker is drawn there. */
  levels: Record<Category, number | null>;
};

/** The visible window of the chart for the active range. */
export type ChartView = {
  /** The weeks shown, oldest first; the last one is the latest week. */
  points: WeekPoint[];
  /** Index of the highest risk among the weeks before the latest; -1 with fewer than two such weeks. */
  maxIndex: number;
  /** Index of the lowest risk among the weeks before the latest; -1 with fewer than two such weeks. */
  minIndex: number;
  /** Indexes of the weeks that get an x label (the latest week has its own tag). */
  labelled: number[];
};

/** Indexes of the weeks to label: every second one up to 16 weeks, about eight above that. */
function labelCadence(n: number): number[] {
  // Two weeks sit at opposite edges, so the first never meets the latest week's tag.
  if (n === 2) return [0];
  const step = n <= DENSE_LABEL_WEEKS ? 2 : Math.ceil(n / SPARSE_LABELS);
  const out: number[] = [];
  // The last label keeps clear of the latest week's tag.
  for (let i = 0; i < n - 1 - Math.ceil(step / 2); i += step) out.push(i);
  return out;
}

/**
 * The chart's visible window for a range: the last N weeks of the snapshot, the extremes among
 * them, and which weeks are labelled.
 *
 * @param snapshot - The week on screen.
 * @param range - The active range button.
 */
export function useChartScale(snapshot: CountrySnapshot, range: RangeKey): ChartView {
  return useMemo(() => {
    const total = snapshot.weeks.length;
    const count = Math.min(RANGE_WEEKS[range] ?? total, total);
    const start = total - count;
    const points: WeekPoint[] = [];
    for (let i = start; i < total; i++) {
      const levels = {} as Record<Category, number | null>;
      for (const category of CATEGORIES) levels[category] = snapshot.series.categories[category][i] ?? null;
      points.push({ week: snapshot.weeks[i], risk: snapshot.series.risk[i], levels });
    }
    let maxIndex = -1;
    let minIndex = -1;
    // One earlier week would be both MAX and MIN, so the tags need two.
    for (let i = 0; points.length > 2 && i < points.length - 1; i++) {
      if (maxIndex < 0 || points[i].risk >= points[maxIndex].risk) maxIndex = i;
      if (minIndex < 0 || points[i].risk < points[minIndex].risk) minIndex = i;
    }
    return { points, maxIndex, minIndex, labelled: labelCadence(count) };
  }, [snapshot, range]);
}

/** One week as it is drawn right now: positions in plot percent, possibly mid-morph. */
export type Plotted = {
  /** Weeks back from the latest (0 is the latest). Stable while the window changes, so it is the React key. */
  back: number;
  /** ISO date of the week this point is (or is becoming). */
  week: string;
  /** Horizontal position, percent of the plot width. Below 0 while entering or leaving on the left. */
  x: number;
  /** Vertical position of the risk score, percent of the plot height. */
  risk: number;
  /** Vertical position of each category level, percent of the plot height; null where the week has no level. */
  levels: Record<Category, number | null>;
  /** 1 when settled; between 0 and 1 while the week fades in or out during a range change. */
  alpha: number;
};

/** The settled drawing of a view. */
function plot(view: ChartView): Plotted[] {
  const n = view.points.length;
  return view.points.map((point, i) => {
    const levels = {} as Record<Category, number | null>;
    for (const category of CATEGORIES) {
      const level = point.levels[category];
      levels[category] = level === null ? null : PY(levelValue(level));
    }
    return { back: n - 1 - i, week: point.week, x: PX(i, n), risk: PY(riskValue(point.risk)), levels, alpha: 1 };
  });
}

const mix = (a: number, b: number, t: number): number => a + (b - a) * t;

/** A level mid-morph; a level missing on either side has nothing to travel from, so it takes the end state. */
const mixLevel = (a: number | null, b: number | null, t: number): number | null => (a === null || b === null ? b : mix(a, b, t));

/** Where the week `back` weeks before the latest sits in a window of `n` weeks (off the plot when `back >= n`). */
// A one-week window spaces weeks a plot width apart, so earlier weeks still leave to the left.
const xOf = (back: number, n: number): number => 100 - (100 * back) / Math.max(1, n - 1);

/**
 * The drawing between two settled drawings. Weeks are matched by their distance from the
 * latest week, so the latest stays pinned at the right edge; weeks only one side has slide in
 * from (or out to) the left while they fade.
 */
function between(from: Plotted[], to: Plotted[], t: number): Plotted[] {
  const fromByBack = new Map(from.map((p) => [p.back, p]));
  const toByBack = new Map(to.map((p) => [p.back, p]));
  const out: Plotted[] = [];
  for (let back = Math.max(from.length, to.length) - 1; back >= 0; back--) {
    const a = fromByBack.get(back);
    const b = toByBack.get(back);
    const shape = b ?? a!;
    const start = a ?? { ...shape, x: xOf(back, from.length), alpha: 0 };
    const end = b ?? { ...shape, x: xOf(back, to.length), alpha: 0 };
    const levels = {} as Record<Category, number | null>;
    for (const category of CATEGORIES) levels[category] = mixLevel(start.levels[category], end.levels[category], t);
    out.push({
      back,
      week: shape.week,
      x: mix(start.x, end.x, t),
      risk: mix(start.risk, end.risk, t),
      levels,
      alpha: mix(start.alpha, end.alpha, t),
    });
  }
  return out;
}

/**
 * The chart's drawing, morphing from the previous view to the new one whenever the range or the
 * week changes (ANIMATION_SPEC section 2). With reduced motion it jumps.
 *
 * @param view - The window to draw.
 * @returns The points to draw this frame, oldest first, and whether a morph is running.
 */
export function useChartGeometry(view: ChartView): { plotted: Plotted[]; morphing: boolean } {
  const { reduced } = useLoad();
  const [state, setState] = useState(() => ({ view, plotted: plot(view), morphing: false }));
  /** What is on screen right now, so an interrupted morph continues from where it got to. */
  const shown = useRef(state.plotted);

  useEffect(() => {
    if (view === state.view) return;
    const to = plot(view);
    const land = () => {
      shown.current = to;
      setState({ view, plotted: to, morphing: false });
    };
    if (reduced) {
      land();
      return;
    }
    const from = shown.current;
    const controls = animate(0, 1, {
      duration: sec(CD.morph),
      ease: EASE.count,
      onUpdate: (t) => {
        const plotted = between(from, to, t);
        shown.current = plotted;
        setState({ view: state.view, plotted, morphing: true });
      },
      onComplete: land,
    });
    return () => controls.stop();
    // A new view is the only thing that starts a morph.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [view, reduced]);

  return { plotted: state.plotted, morphing: state.morphing };
}

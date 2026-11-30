// app/lib/worldmap/animation.ts
//
// The one timeline. Every load delay, duration, stagger and easing on the page is a named
// constant here (ANIMATION_SPEC sections 1 and 2). All times are milliseconds.

/**
 * The pace of the whole page. Every load and update timing below is multiplied by it:
 * 1 is the animation spec's pace, 1.2 is 20 % slower. Hover feedback, idle loop periods and the
 * reduced-motion fade are not affected.
 */
export const TEMPO = 1.2;

/** The same timings, multiplied by `TEMPO` and rounded to whole milliseconds. */
export function paced<K extends string>(times: Record<K, number>): Record<K, number> {
  const out = {} as Record<K, number>;
  for (const key of Object.keys(times) as K[]) out[key] = Math.round(times[key] * TEMPO);
  return out;
}

/**
 * When each layer starts. The background and the map's sweep start at the first paint (see
 * MapFrame). Everything below is measured from the moment the live map has drawn, so the layers
 * always arrive in this order: the map, the risk scores just behind its sweep, then the UI
 * (header, sidebars, bottom bar).
 */
export const T = paced({
  terminator: 0,
  markers: 400,
  header: 1100,
  left: 1250,
  right: 1400,
  bottom: 1650,
  /** The sequence has landed; idle loops may start. */
  done: 3000,
});

/** How long each kind of motion takes. */
export const D = {
  ...paced({
    mapSweep: 900,
    /** The picture of the map fading out as the live map takes over. */
    mapSwap: 300,
    mapBorders: 1100,
    mapLabel: 300,
    terminator: 800,
    markerPop: 280,
    markerArc: 600,
    markerRipple: 700,
    markerSelect: 350,
    header: 450,
    headerRule: 600,
    tabBar: 350,
    panel: 500,
    bracket: 300,
    block: 400,
    count: 600,
    countBig: 700,
    sparkline: 700,
    sparkDot: 250,
    sectionWipe: 350,
    gauge: 700,
    bar: 500,
    bottom: 500,
    tickRise: 300,
    meanDrop: 350,
    fadeIn: 200,
    rowFade: 300,
    categoryRow: 250,
    dotLight: 200,
    severityFlash: 700,
    /** Updates (section 3). */
    update: 600,
    flash: 1000,
    colorFade: 400,
    rowHighlight: 1200,
    listLayout: 450,
    listSwap: 250,
    pan: 700,
    swapOut: 200,
    /** A modal rising into view, and its backdrop fading. */
    modal: 320,
    modalFade: 200,
    swapIn: 320,
    weekSweep: 500,
  }),
  /** Reduced motion: everything is a short fade, whatever the tempo. */
  reduced: 150,
};

/** Gaps between siblings that enter one after another, or between a container and its first child. */
export const STAGGER = paced({
  marker: 12,
  headerChild: 40,
  /** From a panel's entrance to its first block. */
  panelToBlock: 200,
  block: 60,
  swapBlock: 50,
  row: 50,
  newsCard: 70,
  gauge: 60,
  tick: 8,
  bandSegment: 120,
  /** From the bottom bar's entrance to its first column. */
  barToColumn: 150,
  column: 80,
  /** From the live news column to its play triangle. */
  playButton: 150,
  alertRow: 70,
  /** From an alert row's arrival to its severity flash. */
  severityFlash: 400,
  /** From an event row's fade to its first importance dot. */
  rowToDots: 200,
  importanceDot: 60,
  modelChar: 20,
});

/** Cubic bezier curves, in the array form `motion` takes. */
export const EASE = {
  /** UI entering: fast out, soft landing. */
  enter: [0.2, 0.8, 0.2, 1],
  /** Count-ups and bar growth. */
  count: [0.3, 0, 0.2, 1],
} as const;

/** Milliseconds to the seconds `motion` works in. */
export const sec = (ms: number): number => ms / 1000;

/** `some-name` from `someName`. */
export const kebab = (name: string): string => name.replace(/[A-Z]/g, (letter) => `-${letter.toLowerCase()}`);

/**
 * The timeline as CSS custom properties (`--t-markers: 120ms`, `--d-map-sweep: 1080ms`,
 * `--stagger-tick: 10ms`), set on the page root so CSS transitions and keyframes read the same
 * constants as the `motion` code.
 */
export function timelineVars(): Record<string, string> {
  const vars: Record<string, string> = {};
  for (const [name, ms] of Object.entries(T)) vars[`--t-${kebab(name)}`] = `${ms}ms`;
  for (const [name, ms] of Object.entries(D)) vars[`--d-${kebab(name)}`] = `${ms}ms`;
  for (const [name, ms] of Object.entries(STAGGER)) vars[`--stagger-${kebab(name)}`] = `${ms}ms`;
  return vars;
}

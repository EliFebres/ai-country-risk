// app/lib/worldmap/animation.ts
//
// The one timeline. Every load delay, duration, stagger and easing on the page is a named
// constant here (ANIMATION_SPEC sections 1 and 2). All times are milliseconds.

/** When each layer starts, measured from the start of the load sequence. */
export const T = {
  background: 0,
  map: 150,
  header: 300,
  terminator: 700,
  markers: 900,
  left: 1000,
  right: 1150,
  bottom: 1400,
  /** The sequence has landed; idle loops may start. */
  done: 2400,
} as const;

/** How long each kind of motion takes. */
export const D = {
  bgColor: 400,
  bgGrid: 600,
  bgGlow: 900,
  mapSweep: 900,
  mapBorders: 1100,
  mapLabel: 300,
  terminator: 800,
  markerPop: 280,
  markerArc: 600,
  markerRipple: 700,
  header: 450,
  headerRule: 600,
  tabBar: 350,
  panel: 500,
  bracket: 300,
  block: 400,
  count: 600,
  countBig: 700,
  sparkline: 700,
  sectionWipe: 350,
  gauge: 700,
  bar: 500,
  bottom: 500,
  /** Updates (section 3). */
  update: 600,
  flash: 1000,
  listLayout: 450,
  listSwap: 250,
  pan: 700,
  swapOut: 200,
  swapIn: 320,
  weekSweep: 500,
  /** Reduced motion: everything is a short fade. */
  reduced: 150,
} as const;

/** Gaps between siblings that enter one after another. */
export const STAGGER = {
  marker: 12,
  headerChild: 40,
  block: 60,
  swapBlock: 50,
  row: 50,
  newsCard: 70,
  tick: 8,
  bandSegment: 120,
  column: 80,
  alertRow: 70,
  importanceDot: 60,
  modelChar: 20,
} as const;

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
const kebab = (name: string): string => name.replace(/[A-Z]/g, (letter) => `-${letter.toLowerCase()}`);

/**
 * The timeline as CSS custom properties (`--t-map: 150ms`, `--d-map-sweep: 900ms`,
 * `--stagger-tick: 8ms`), set on the stage so CSS transitions and keyframes read the same
 * constants as the `motion` code.
 */
export function timelineVars(): Record<string, string> {
  const vars: Record<string, string> = {};
  for (const [name, ms] of Object.entries(T)) vars[`--t-${kebab(name)}`] = `${ms}ms`;
  for (const [name, ms] of Object.entries(D)) vars[`--d-${kebab(name)}`] = `${ms}ms`;
  for (const [name, ms] of Object.entries(STAGGER)) vars[`--stagger-${kebab(name)}`] = `${ms}ms`;
  return vars;
}

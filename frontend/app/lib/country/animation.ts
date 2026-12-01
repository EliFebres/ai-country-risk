// app/lib/country/animation.ts
//
// The Country Detail page's timeline (ANIMATION_SPEC sections 1 to 3). Every load delay,
// duration and stagger of the page is a named constant here, in milliseconds, at the same
// TEMPO as the World Map. Idle loop periods and hover feedback are not paced.

import { D, kebab, paced, STAGGER, T } from '../worldmap/animation';

/** When each element of the page starts, measured from the start of the load sequence. */
export const CT = paced({
  header: 300,
  chartFrame: 500,
  readout: 700,
  /** The risk line starts drawing. */
  line: 800,
  brief: 900,
  pulse: 1300,
  feed: 1500,
  inputs: 1700,
  /** The latest point's stack, once the line has arrived. */
  latest: 1900,
  legend: 2100,
  /** The sequence has landed; idle loops may start. */
  done: 2900,
});

/** How long each kind of motion on the page takes. */
export const CD = paced({
  /** A bracket arm, an axis line. */
  bracket: 250,
  gridMajor: 300,
  gridMinor: 200,
  fade: 300,
  /** The risk line drawing left to right; the score counts up over the same time. */
  line: 1100,
  /** The glow pass trails the line by this much. */
  glowLag: 80,
  dotPop: 220,
  /** From a dot's pop to its spine. */
  spineLag: 120,
  spine: 350,
  markerPop: 200,
  latestGlow: 400,
  latestRing: 350,
  tag: 300,
  crosshair: 400,
  hairline: 400,
  briefBracket: 500,
  sectionWipe: 350,
  paragraph: 400,
  row: 300,
  halo: 600,
  /** The sphere's edges drawing, first to last. */
  sphereEdges: 500,
  sphereParticles: 300,
  bar: 500,
  curve: 450,
  count: 600,
  /** Updates (section 2). */
  morph: 600,
  tagSwapOut: 250,
  tagSwapIn: 250,
  textOut: 200,
  textIn: 300,
  stateFade: 700,
  legendDot: 300,
  pulseOnce: 350,
});

/** Gaps between siblings that enter one after another. */
export const CS = paced({
  axisLabel: 40,
  tick: 12,
  marker: 30,
  spineLabel: 60,
  categoryDelta: 60,
  legend: 50,
  section: 90,
  watchRow: 60,
  /** Sphere nodes, back to front. */
  node: 4,
  compositionRow: 70,
  articleRow: 60,
  chip: 80,
  curve: 30,
  inputRow: 50,
  /** Characters of the country chip's name. */
  chipChar: 20,
});

/** Hover feedback and idle loop periods. Not paced: they are not part of the load sequence. */
export const LOOP = {
  /** The hover crosshair moving between weeks. */
  hoverMove: 120,
  hoverLeave: 200,
  linkHover: 200,
  hotGlow: 2400,
  dashedRing: 18000,
  latestSpine: 3000,
  crosshairMarch: 6000,
  scanEvery: 14000,
  bracketDip: 8000,
  scoreGlow: 4000,
  deltaPulse: 1600,
  briefBracket: 10000,
  barEdge: 3000,
  watchBlinkEvery: 2000,
  compositionMarker: 2000,
  /** The feed spark: a wait between these two, then one run along a curve. */
  sparkMinGap: 4000,
  sparkMaxGap: 7000,
  sparkTravel: 900,
  trendPulse: 2200,
};

/**
 * The page's timeline as CSS custom properties: the World Map's (`--t-*`, `--d-*`, `--stagger-*`,
 * which the shared header reads) with the header's start moved to this page's, plus this page's
 * own `--ct-*` (starts), `--cd-*` (durations), `--cs-*` (staggers) and `--loop-*` (loops).
 */
export function countryTimelineVars(): Record<string, string> {
  const vars: Record<string, string> = {};
  for (const [name, ms] of Object.entries(T)) vars[`--t-${kebab(name)}`] = `${ms}ms`;
  for (const [name, ms] of Object.entries(D)) vars[`--d-${kebab(name)}`] = `${ms}ms`;
  for (const [name, ms] of Object.entries(STAGGER)) vars[`--stagger-${kebab(name)}`] = `${ms}ms`;
  vars['--t-header'] = `${CT.header}ms`;
  for (const [name, ms] of Object.entries(CT)) vars[`--ct-${kebab(name)}`] = `${ms}ms`;
  for (const [name, ms] of Object.entries(CD)) vars[`--cd-${kebab(name)}`] = `${ms}ms`;
  for (const [name, ms] of Object.entries(CS)) vars[`--cs-${kebab(name)}`] = `${ms}ms`;
  for (const [name, ms] of Object.entries(LOOP)) vars[`--loop-${kebab(name)}`] = `${ms}ms`;
  return vars;
}

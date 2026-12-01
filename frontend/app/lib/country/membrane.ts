// app/lib/country/membrane.ts
//
// The Risk Pulse sphere: a wireframe membrane in three risk states. A port of the design's
// generator (handoff/country-detail/reference/membrane.py) with a seeded PRNG, so the sphere is
// built at runtime from the state and is the same on every render. There is no whole-body
// motion: every node jitters on its own closed track and every edge follows its two end nodes,
// so the mesh breathes (calm) or strains (chaotic). The motion is SMIL; this file only returns
// the numbers, components/country/pulse/Membrane.tsx draws them.

import { seededRandom } from '../worldmap/perturb';
import type { PulseState } from './types';

/** What changes between the three states. */
type StateSpec = {
  /** Mesh color, the brighter color of hot edges, hubs and debris, and the halo's glow color. */
  color: string;
  bright: string;
  glow: string;
  /** How far a node strays from its place, in px of the 300 px canvas. */
  amplitude: number;
  /** A node's loop lasts between these, in seconds. */
  durMin: number;
  durMax: number;
  /** Period of the hub pulse and base of the hot-edge flash, in seconds. */
  pulse: number;
  /** Dots thrown off the surface. */
  debris: number;
  /** How far outside the sphere the surface particles reach, as a fraction of the radius. */
  spread: number;
  /** Edges that flash. */
  hotEdges: number;
  /** Where debris ends, in radii, and how long its flight lasts, in seconds. */
  debrisReach: number;
  debrisDurMin: number;
  debrisDurMax: number;
};

/** The three states (DESIGN_SPEC section 6, state table). */
export const MEMBRANE_STATES: Record<PulseState, StateSpec> = {
  low: { color: '#4ade80', bright: '#d9ffe6', glow: '#22c55e', amplitude: 0.9, durMin: 4.5, durMax: 7.5, pulse: 5.0, debris: 0, spread: 0.05, hotEdges: 6, debrisReach: 1.35, debrisDurMin: 1.6, debrisDurMax: 3.2 },
  medium: { color: '#9fc4ff', bright: '#eef5ff', glow: '#5f9bff', amplitude: 2.6, durMin: 1.4, durMax: 2.6, pulse: 2.2, debris: 10, spread: 0.1, hotEdges: 6, debrisReach: 1.35, debrisDurMin: 1.6, debrisDurMax: 3.2 },
  high: { color: '#ff4d4d', bright: '#ffe3e3', glow: '#ff2a2a', amplitude: 7.5, durMin: 0.5, durMax: 1.0, pulse: 0.7, debris: 40, spread: 0.38, hotEdges: 14, debrisReach: 1.9, debrisDurMin: 0.9, debrisDurMax: 1.7 },
};

/** Canvas size (the SVG's viewBox), in px. */
export const MEMBRANE_SIZE = 300;
/** Sphere radius as a fraction of the canvas. */
const RADIUS_RATIO = 0.36;
/** The halo's radius, in sphere radii. */
const HALO_RATIO = 1.32;
/** Points on the sphere. */
const NODE_COUNT = 84;
/** Each node is joined to this many nearest neighbors. */
const NEIGHBORS = 4;
/** Random offsets on a node's closed track. */
const TRACK_STOPS = 4;
/** Nodes that carry a glowing hub, picked among those not far behind the sphere. */
const HUB_COUNT = 9;
const HUB_MIN_Z = -0.2;
/** Surface particles. Performance lever: 110 in the design, 80 if the sphere is too costly. */
export const PARTICLE_COUNT = 110;
/** The sphere's tilt: about x, then about y, in degrees. */
const TILT_X = 22;
const TILT_Y = -16;
/** Start offsets between successive hot edges and hubs, in seconds. */
const HOT_STEP = 0.37;
const HUB_STEP = 0.29;

/** A value's closed loop for a SMIL `<animate>`: values, duration and (negative) start. */
export type Loop = { values: string; dur: string; begin: string };

/** One node's motion: its x and y loops share a duration and a start. */
export type Track = { xs: string; ys: string; dur: string; begin: string };

/** Everything needed to draw one sphere. Coordinates are px of the `MEMBRANE_SIZE` canvas. */
export type Membrane = {
  state: PulseState;
  color: string;
  bright: string;
  glow: string;
  center: number;
  haloRadius: number;
  /** The nodes, in generator order. `depth` is the node's rank from the back (0 is furthest). */
  nodes: { x: number; y: number; front: boolean; depth: number; track: Track }[];
  /** The edges, back to front, as indexes into `nodes`. */
  edges: { a: number; b: number; opacity: number }[];
  /** Edges that flash in the bright color. */
  hotEdges: { a: number; b: number; flash: Loop }[];
  /** Nodes that carry a pulsing hub. */
  hubs: { node: number; pulse: Loop }[];
  particles: { x: number; y: number; r: number; opacity: number; cx: Loop; cy: Loop }[];
  debris: { x0: number; y0: number; x1: number; y1: number; dur: string; begin: string }[];
};

type Point3 = [number, number, number];

const f1 = (v: number): string => v.toFixed(1);
const f2 = (v: number): string => v.toFixed(2);
const radians = (degrees: number): number => (degrees * Math.PI) / 180;

/** `count` points spread evenly on a unit sphere (a Fibonacci sphere), tilted for a three-quarter view. */
function spherePoints(count: number): Point3[] {
  const golden = Math.PI * (3 - Math.sqrt(5));
  const a = radians(TILT_X);
  const b = radians(TILT_Y);
  const points: Point3[] = [];
  for (let i = 0; i < count; i++) {
    const y = 1 - (i / (count - 1)) * 2;
    const r = Math.sqrt(Math.max(0, 1 - y * y));
    const x = Math.cos(golden * i) * r;
    const z = Math.sin(golden * i) * r;
    const y1 = y * Math.cos(a) - z * Math.sin(a);
    const z1 = y * Math.sin(a) + z * Math.cos(a);
    points.push([x * Math.cos(b) + z1 * Math.sin(b), y1, -x * Math.sin(b) + z1 * Math.cos(b)]);
  }
  return points;
}

/** `count` items drawn without replacement. */
function sample<T>(items: T[], count: number, random: () => number): T[] {
  const pool = [...items];
  const out: T[] = [];
  while (out.length < count && pool.length > 0) out.push(pool.splice(Math.floor(random() * pool.length), 1)[0]);
  return out;
}

/**
 * Build the sphere of one state.
 *
 * @param state - low (calm), medium (active) or high (chaotic).
 * @param particleCount - Surface particles to scatter.
 * @returns The sphere's parts; the same state always returns the same sphere.
 */
export function buildMembrane(state: PulseState, particleCount: number = PARTICLE_COUNT): Membrane {
  const spec = MEMBRANE_STATES[state];
  // One seed for all three states, as in the design's generator: the three spheres share a mesh.
  const random = seededRandom('membrane:5');
  const uniform = (lo: number, hi: number): number => lo + (hi - lo) * random();
  const center = MEMBRANE_SIZE / 2;
  const radius = MEMBRANE_SIZE * RADIUS_RATIO;
  const points = spherePoints(NODE_COUNT);
  const project = (p: Point3): [number, number] => [center + p[0] * radius, center + p[1] * radius];

  // One motion track per node: random offsets closing back on the start, own duration and phase.
  const tracks: Track[] = points.map((p) => {
    const [x, y] = project(p);
    const offsets = Array.from({ length: TRACK_STOPS }, () => [uniform(-spec.amplitude, spec.amplitude), uniform(-spec.amplitude, spec.amplitude)]);
    const dur = uniform(spec.durMin, spec.durMax);
    const begin = -uniform(0, dur);
    return {
      xs: [x, ...offsets.map(([dx]) => x + dx), x].map(f1).join(';'),
      ys: [y, ...offsets.map(([, dy]) => y + dy), y].map(f1).join(';'),
      dur: `${f2(dur)}s`,
      begin: `${f2(begin)}s`,
    };
  });

  // Each node joined to its nearest neighbors in 3D, without duplicates.
  const edgeKeys = new Set<string>();
  points.forEach((p, i) => {
    points
      .map((q, j) => ({ j, distance: Math.hypot(p[0] - q[0], p[1] - q[1], p[2] - q[2]) }))
      .filter(({ j }) => j !== i)
      .sort((m, n) => m.distance - n.distance || m.j - n.j)
      .slice(0, NEIGHBORS)
      .forEach(({ j }) => edgeKeys.add(`${Math.min(i, j)}:${Math.max(i, j)}`));
  });
  const pairs = [...edgeKeys].map((key) => key.split(':').map(Number) as [number, number]).sort((m, n) => m[0] - n[0] || m[1] - n[1]);
  const edges = [...pairs]
    .sort((m, n) => points[m[0]][2] + points[m[1]][2] - (points[n[0]][2] + points[n[1]][2]))
    .map(([a, b]) => ({ a, b, opacity: 0.18 + 0.55 * (0.5 + 0.25 * (points[a][2] + points[b][2])) }));

  const hotEdges = sample(pairs, spec.hotEdges, random).map(([a, b], k) => ({
    a,
    b,
    flash: { values: '0;.9;0', dur: `${f2(spec.pulse * 1.3)}s`, begin: `${f2((k * HOT_STEP) % spec.pulse)}s` },
  }));

  const byDepth = points.map((p, index) => ({ index, z: p[2] })).sort((m, n) => m.z - n.z);
  const depthOf = new Map(byDepth.map(({ index }, depth) => [index, depth]));
  const nodes = points.map((p, index) => {
    const [x, y] = project(p);
    return { x, y, front: p[2] > 0, depth: depthOf.get(index)!, track: tracks[index] };
  });

  const hubCandidates = points.map((p, index) => ({ index, z: p[2] })).filter(({ z }) => z > HUB_MIN_Z).map(({ index }) => index);
  const hubs = sample(hubCandidates, HUB_COUNT, random).map((node, n) => ({
    node,
    pulse: { values: '.9;.25;.9', dur: `${f2(spec.pulse)}s`, begin: `${f2((n * HUB_STEP) % spec.pulse)}s` },
  }));

  // Surface particles, drifting lightly around the membrane.
  const particles = Array.from({ length: particleCount }, () => {
    const theta = 2 * Math.PI * random();
    const phi = Math.acos(2 * random() - 1);
    const reach = 1 + random() * spec.spread;
    const [x, y] = project([Math.sin(phi) * Math.cos(theta) * reach, Math.cos(phi) * reach, 0]);
    const drift = spec.amplitude * 0.7;
    const dx = uniform(-drift, drift);
    const dy = uniform(-drift, drift);
    const dur = uniform(spec.durMin, spec.durMax) * 1.3;
    const r = uniform(0.5, 1.3);
    const opacity = uniform(0.25, 0.8);
    const loop = (v: number, d: number): Loop => ({
      values: [v, v + d, v - d * 0.6, v].map(f1).join(';'),
      dur: `${f2(dur)}s`,
      begin: `${f2(-uniform(0, dur))}s`,
    });
    return { x, y, r, opacity, cx: loop(x, dx), cy: loop(y, dy) };
  });

  // Debris thrown off the surface (medium: slow drift; high: flung outward).
  const debris = Array.from({ length: spec.debris }, () => {
    const theta = uniform(0, 2 * Math.PI);
    const r0 = radius * uniform(1.0, 1.1);
    const r1 = radius * spec.debrisReach;
    const dur = uniform(spec.debrisDurMin, spec.debrisDurMax);
    return {
      x0: center + Math.cos(theta) * r0,
      y0: center + Math.sin(theta) * r0,
      x1: center + Math.cos(theta) * r1,
      y1: center + Math.sin(theta) * r1,
      dur: `${f2(dur)}s`,
      begin: `${f2(-uniform(0, dur))}s`,
    };
  });

  return { state, color: spec.color, bright: spec.bright, glow: spec.glow, center, haloRadius: radius * HALO_RATIO, nodes, edges, hotEdges, hubs, particles, debris };
}

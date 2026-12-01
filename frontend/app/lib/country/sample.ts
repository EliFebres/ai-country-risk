// app/lib/country/sample.ts
//
// The static sample behind the design phase. data.ts is the only importer.
// sample/country.json holds Portugal's 16 real weeks; the history is extended backwards with a
// seeded walk so the 6M, 1Y and ALL ranges have something to show. The 16 real weeks are untouched.
// Every other rated country gets a snapshot derived from its World Map score.

import { COUNTRY_COORDS } from '../country-coords';
import { getWorldSnapshot } from '../worldmap/data';
import { CATEGORIES } from '../worldmap/tokens';
import { weeksBefore } from '../worldmap/format';
import { seededRandom } from '../worldmap/perturb';
import type { Category } from '../worldmap/types';
import country from './sample/country.json';
import { briefFor, compositionFor, extremes, keyInputsFor, perturbCountry, pulseStateOf } from './perturb';
import type { CountrySnapshot } from './types';

/** Weeks of history the sample offers in total. */
export const HISTORY_WEEKS = 52;
/** Largest week-over-week move of the risk score in the generated history. */
const MAX_RISK_STEP = 0.025;
/** Largest week-over-week move of a category level in the generated history. */
const MAX_LEVEL_STEP = 0.15;
/** Largest week-over-week move of the world mean in the generated history. */
const MAX_WORLD_STEP = 0.008;

const clamp = (x: number, lo: number, hi: number): number => Math.max(lo, Math.min(hi, x));
const round = (x: number, digits: number): number => Number(x.toFixed(digits));

/**
 * Prepend seeded values to a series until it has `total` entries. The walk starts from the
 * oldest real value and steps backwards, so the real values keep their place at the end.
 */
function extendBack(series: number[], total: number, seed: string, step: number, lo: number, hi: number, digits: number): number[] {
  const random = seededRandom(seed);
  const out = [...series];
  while (out.length < total) out.unshift(round(clamp(out[0] + (random() * 2 - 1) * step, lo, hi), digits));
  return out;
}

/**
 * A snapshot with its history extended backwards to `HISTORY_WEEKS` weeks.
 *
 * @param snapshot - A snapshot with fewer weeks (the JSON's 16).
 * @param seed - Seeds the walk; one country always gets the same history.
 */
export function extendHistory(snapshot: CountrySnapshot, seed: string): CountrySnapshot {
  const added = HISTORY_WEEKS - snapshot.weeks.length;
  if (added <= 0) return snapshot;
  const weeks = [...snapshot.weeks];
  while (weeks.length < HISTORY_WEEKS) weeks.unshift(weeksBefore(weeks[0], 1));
  const categories = {} as Record<Category, number[]>;
  for (const category of CATEGORIES) {
    categories[category] = extendBack(snapshot.series.categories[category], HISTORY_WEEKS, `${seed}:${category}`, MAX_LEVEL_STEP, 0.2, 3.9, 1);
  }
  return {
    ...snapshot,
    weeks,
    series: {
      risk: extendBack(snapshot.series.risk, HISTORY_WEEKS, `${seed}:risk`, MAX_RISK_STEP, 0.02, 0.98, 2),
      categories,
      world_mean: extendBack(snapshot.series.world_mean, HISTORY_WEEKS, 'world-mean', MAX_WORLD_STEP, 0.3, 0.8, 3),
      max_index: snapshot.series.max_index + added,
      min_index: snapshot.series.min_index + added,
    },
  };
}

/** Portugal's latest week: sample/country.json with the history extended. */
export const PORTUGAL: CountrySnapshot = extendHistory(country as unknown as CountrySnapshot, 'history:PT');

/** Index of the newest week in `weeks` (which is ordered oldest first). */
export const LATEST_WEEK_INDEX = HISTORY_WEEKS - 1;

/** Weeks the World Map sample covers; its week 0 is this many weeks into the country history. */
const WORLD_WEEKS = getWorldSnapshot().weeks.length;
const WORLD_OFFSET = HISTORY_WEEKS - WORLD_WEEKS;
/** Largest distance of a derived country's category level from four times its score. */
const LEVEL_SPREAD = 1.2;

/** A seeded series of `HISTORY_WEEKS` values that ends at `last`, with `previous` before it. */
function seriesEndingAt(last: number, previous: number, seed: string, step: number, lo: number, hi: number, digits: number): number[] {
  return extendBack([previous, last], HISTORY_WEEKS, seed, step, lo, hi, digits);
}

/**
 * The newest snapshot of a country the sample has no file for, derived from its World Map
 * score: a seeded history ending at the score, seeded levels, composition and key inputs, the
 * sample's brief with the country's numbers, and the sample's seven articles.
 */
function deriveLatest(iso2: string): CountrySnapshot | null {
  const world = getWorldSnapshot();
  const summary = world.countries[iso2];
  if (!summary) return null;
  const random = seededRandom(`levels:${iso2}`);
  const categories = {} as Record<Category, number[]>;
  const level = {} as Record<Category, number>;
  const levelDelta = {} as Record<Category, number>;
  for (const category of CATEGORIES) {
    const latest = round(clamp(summary.score * 4 + (random() * 2 - 1) * LEVEL_SPREAD, 0.2, 3.9), 1);
    const previous = round(clamp(latest + (random() * 2 - 1) * MAX_LEVEL_STEP, 0.2, 3.9), 1);
    categories[category] = seriesEndingAt(latest, previous, `history:${iso2}:${category}`, MAX_LEVEL_STEP, 0.2, 3.9, 1);
    level[category] = latest;
    levelDelta[category] = round(latest - previous, 1);
  }
  const risk = seriesEndingAt(summary.score, summary.prev_score, `history:${iso2}:risk`, MAX_RISK_STEP, 0.02, 0.98, 2);
  return {
    ...PORTUGAL,
    header: { ...PORTUGAL.header, country: { iso2, name: summary.name } },
    series: { risk, categories, world_mean: PORTUGAL.series.world_mean, ...extremes(risk) },
    readout: {
      score: summary.score,
      delta_wk: summary.delta,
      rank: summary.rank,
      rated: world.header.coverage.rated,
      vs_world: round(summary.score - world.world.mean, 2),
      repeat_spread: round(0.02 + random() * 0.04, 2),
      category_delta_wk: levelDelta,
      category_level: level,
    },
    brief: briefFor(PORTUGAL.brief, summary.score, summary.delta, WORLD_WEEKS),
    key_inputs: keyInputsFor(PORTUGAL.key_inputs, `inputs:${iso2}`),
    pulse: {
      ...PORTUGAL.pulse,
      state: pulseStateOf(summary.score),
      composition: compositionFor(PORTUGAL.pulse.composition, level, `composition:${iso2}`),
    },
  };
}

/** Derived snapshots, built once per country. */
const derived = new Map<string, CountrySnapshot | null>();

/**
 * The page's data for one country in one week of the sample.
 *
 * @param iso2 - Country code, upper case.
 * @param weekIndex - Index into the newest snapshot's `weeks` (oldest first). The newest week
 *                    returns the country's snapshot as is; earlier weeks a seeded perturbation.
 * @returns The snapshot, or null when the country is not rated (not in `COUNTRY_COORDS`).
 */
export function sampleCountry(iso2: string, weekIndex: number = LATEST_WEEK_INDEX): CountrySnapshot | null {
  if (!(iso2 in COUNTRY_COORDS)) return null;
  if (!derived.has(iso2)) derived.set(iso2, iso2 === PORTUGAL.header.country.iso2 ? PORTUGAL : deriveLatest(iso2));
  const latest = derived.get(iso2) ?? null;
  if (!latest || weekIndex >= LATEST_WEEK_INDEX) return latest;
  const worldIndex = Math.max(0, weekIndex - WORLD_OFFSET);
  const rank = getWorldSnapshot(worldIndex).countries[iso2]?.rank ?? latest.readout.rank;
  return perturbCountry(latest, weekIndex, { rank, week: worldIndex + 1 });
}

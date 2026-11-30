// app/lib/country/sample.ts
//
// The static sample behind the design phase. data.ts is the only importer.
// sample/country.json holds Portugal's 16 real weeks; the history is extended backwards with a
// seeded walk so the 6M, 1Y and ALL ranges have something to show. The 16 real weeks are untouched.

import { CATEGORIES } from '../worldmap/tokens';
import { weeksBefore } from '../worldmap/format';
import { seededRandom } from '../worldmap/perturb';
import type { Category } from '../worldmap/types';
import country from './sample/country.json';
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

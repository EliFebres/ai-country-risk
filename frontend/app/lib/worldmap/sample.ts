// app/lib/worldmap/sample.ts
//
// The static sample behind the design phase. data.ts is the only importer.

import world from './sample/world.json';
import { perturbSnapshot, deriveDetail } from './perturb';
import type { CountryDetail, WorldSnapshot } from './types';

/** The latest week exactly as sample/world.json has it. */
const LATEST = world as unknown as WorldSnapshot;

/** Index of the newest week in `weeks` (which is ordered oldest first). */
export const LATEST_WEEK_INDEX = LATEST.weeks.length - 1;

/**
 * The page's data for one week of the sample.
 *
 * @param weekIndex - Index into `weeks` (oldest first). The newest week returns the file as is;
 *                    earlier weeks return a deterministic perturbation of it.
 */
export function sampleSnapshot(weekIndex: number = LATEST_WEEK_INDEX): WorldSnapshot {
  if (weekIndex >= LATEST_WEEK_INDEX) return LATEST;
  return perturbSnapshot(LATEST, weekIndex);
}

/**
 * The left sidebar's data for one country in one week of the sample.
 *
 * @param iso2 - Country code.
 * @param weekIndex - Index into `weeks` (oldest first).
 */
export function sampleDetail(iso2: string, weekIndex: number = LATEST_WEEK_INDEX): CountryDetail {
  const snapshot = sampleSnapshot(weekIndex);
  if (iso2 === snapshot.selected_detail.iso2) return snapshot.selected_detail;
  return deriveDetail(snapshot, iso2, weekIndex);
}

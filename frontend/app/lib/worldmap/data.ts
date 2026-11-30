// app/lib/worldmap/data.ts
//
// The one door the page gets its data through. Today it returns the static sample; at wire-up
// these two functions fetch the same types from the API and nothing above this file changes.

import { LATEST_WEEK_INDEX, sampleDetail, sampleSnapshot } from './sample';
import type { CountryDetail, WorldSnapshot } from './types';

export { LATEST_WEEK_INDEX };

/** Everything the World Map page shows for one week (`weekIndex` into `weeks`, oldest first). */
export function getWorldSnapshot(weekIndex: number = LATEST_WEEK_INDEX): WorldSnapshot {
  return sampleSnapshot(weekIndex);
}

/** The left sidebar's content for one country in one week. */
export function getCountryDetail(iso2: string, weekIndex: number = LATEST_WEEK_INDEX): CountryDetail {
  return sampleDetail(iso2, weekIndex);
}

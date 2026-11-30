// app/lib/country/data.ts
//
// The one door the Country Detail page gets its data through. Today it returns the static
// sample; at wire-up this function fetches the same type from the API and nothing above this
// file changes.

import { LATEST_WEEK_INDEX, PORTUGAL } from './sample';
import type { CountrySnapshot } from './types';

export { LATEST_WEEK_INDEX };

/**
 * Everything the Country Detail page shows for one country in one week.
 *
 * @param iso2 - Country code, upper case.
 * @param weekIndex - Index into the latest snapshot's `weeks` (oldest first).
 * @returns The snapshot, or null when the country is not rated.
 */
export function getCountrySnapshot(iso2: string, weekIndex: number = LATEST_WEEK_INDEX): CountrySnapshot | null {
  if (iso2 !== PORTUGAL.header.country.iso2 || weekIndex !== LATEST_WEEK_INDEX) return null;
  return PORTUGAL;
}

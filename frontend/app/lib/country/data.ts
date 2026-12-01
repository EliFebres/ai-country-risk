// app/lib/country/data.ts
// The Country Detail page's server-side reads: cached database rows shaped into the page's contract.

import 'server-only';
import { unstable_cache } from 'next/cache';
import {
  readArticles,
  readCountryHistory,
  readCountryRow,
  readIndicatorSeries,
  readLedgerWatchItems,
  readOutlook,
  readRepeat,
  readShownWatchItems,
  readWorldMeans,
} from '../db';
import { getRoster, getWeeks, getWeekScores, resolveWeek } from '../worldmap/data';
import { REGISTRY } from '../worldmap/shape';
import { shapeCountry, type CountryRows } from './shape';
import type { CountrySnapshot } from './types';

/** Weekly data refreshes hourly. */
const WEEKLY_REVALIDATE = 3600;
/** The form of a country code. */
const ISO2 = /^[A-Z]{2}$/;

const getWorldMeans = unstable_cache(readWorldMeans, ['db:world-means'], { revalidate: WEEKLY_REVALIDATE });

const getCountryRows = unstable_cache(
  async (iso2: string, week: string): Promise<CountryRows | null> => {
    const [weeks, roster, history] = await Promise.all([getWeeks(), getRoster(), readCountryHistory(iso2, week)]);
    const runDate = history[history.length - 1]?.run_date;
    if (runDate === undefined) return null;
    // Only the latest week's shown items live on watch_item; earlier weeks are read back from their watch run.
    const watchRead = runDate === weeks[weeks.length - 1] ? readShownWatchItems(iso2) : readLedgerWatchItems(iso2, runDate);
    const [weekScores, worldMeans, row, articles, outlook, watch, repeat, series] = await Promise.all([
      getWeekScores([runDate]),
      getWorldMeans(runDate),
      readCountryRow(iso2, runDate),
      readArticles(iso2, runDate),
      readOutlook(iso2, runDate),
      watchRead,
      readRepeat(iso2, runDate),
      readIndicatorSeries(iso2, runDate, Object.keys(REGISTRY.indicators)),
    ]);
    return { iso2, weeks, roster, history, weekScores, worldMeans, row, articles, outlook, watch, repeat, series };
  },
  ['db:country-rows'],
  { revalidate: WEEKLY_REVALIDATE },
);

/**
 * Everything the Country Detail page shows for one country in one week.
 *
 * @param iso2 - Country code, either case.
 * @param week - ISO date of the week; an unknown or malformed one gives the latest.
 * @returns The snapshot, or null when the country is not rated in or before that week.
 */
export async function getCountrySnapshot(iso2: string, week?: string): Promise<CountrySnapshot | null> {
  const code = iso2.toUpperCase();
  if (!ISO2.test(code)) return null;
  const [weeks, roster] = await Promise.all([getWeeks(), getRoster()]);
  const runDate = resolveWeek(weeks, week);
  if (runDate === null || !roster.some((c) => c.iso2 === code)) return null;
  const rows = await getCountryRows(code, runDate);
  return rows === null ? null : shapeCountry(rows);
}

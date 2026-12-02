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
import { getRoster, getWeeks, getWeekScores, resolveWeek, WEEKLY_REVALIDATE } from '../worldmap/data';
import { REGISTRY } from '../worldmap/shape';
import { shapeCountry, type CountryRows } from './shape';
import type { CountryNeighbours, CountrySnapshot } from './types';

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
 * One country's Country Detail snapshot (`iso2` in either case) in `week`, or the latest week when `week` is unknown.
 * Null when the country is not rated in or before that week.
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

/**
 * The rated countries before and after `iso2` by name in `week` (or the latest week), wrapping at the ends.
 * Null when there is no other rated country to step to.
 */
export async function getCountryNeighbours(iso2: string, week?: string): Promise<CountryNeighbours | null> {
  const code = iso2.toUpperCase();
  const [weeks, roster] = await Promise.all([getWeeks(), getRoster()]);
  const runDate = resolveWeek(weeks, week);
  if (runDate === null) return null;
  const rated = new Set((await getWeekScores([runDate])).map((row) => row.iso2));
  const order = roster
    .filter((country) => rated.has(country.iso2))
    .sort((a, b) => a.name.localeCompare(b.name))
    .map((country) => country.iso2);
  if (!order.some((other) => other !== code)) return null;
  const index = order.indexOf(code);
  // A country that is not rated has no place in the order: its arrows lead to the two ends.
  if (index === -1) return { prev: order[order.length - 1], next: order[0] };
  return { prev: order[(index - 1 + order.length) % order.length], next: order[(index + 1) % order.length] };
}

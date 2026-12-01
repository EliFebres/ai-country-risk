// app/lib/worldmap/data.ts
// The World Map's server-side reads: cached database rows shaped into the page's contract.

import 'server-only';
import { unstable_cache } from 'next/cache';
import { readAlerts, readCalendar, readQuotes, readRoster, readWeeks, readWeekScores, readWorldDetails } from '../db';
import { GAUGE_CODES, shapeMarkets, shapeWorld, weekWindow, type WorldRows } from './shape';
import type { MarketPrice, WorldSnapshot } from './types';

/** Weekly data refreshes hourly. */
const WEEKLY_REVALIDATE = 3600;
/** Quotes refresh every minute. */
const QUOTES_REVALIDATE = 60;
/** Calendar events the bottom bar lists at most. */
const CALENDAR_LIMIT = 20;
/** The form of a week in a URL. */
const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

/** Every stored week, oldest first (cached). */
export const getWeeks = unstable_cache(readWeeks, ['db:weeks'], { revalidate: WEEKLY_REVALIDATE });

/** The country table (cached). */
export const getRoster = unstable_cache(readRoster, ['db:roster'], { revalidate: WEEKLY_REVALIDATE });

/** Every country's scores in the given weeks (cached per week list). */
export const getWeekScores = unstable_cache(readWeekScores, ['db:week-scores'], { revalidate: WEEKLY_REVALIDATE });

const getQuotes = unstable_cache(readQuotes, ['db:quotes'], { revalidate: QUOTES_REVALIDATE });

const getCalendar = unstable_cache(() => readCalendar(CALENDAR_LIMIT), ['db:calendar'], { revalidate: WEEKLY_REVALIDATE });

const getWorldRows = unstable_cache(
  async (runDate: string): Promise<WorldRows> => {
    const [weeks, roster] = await Promise.all([getWeeks(), getRoster()]);
    const { last16 } = weekWindow(weeks, runDate);
    const [scores, details, alerts, events] = await Promise.all([
      getWeekScores(last16),
      readWorldDetails(runDate, GAUGE_CODES),
      readAlerts(runDate),
      getCalendar(),
    ]);
    return { weeks, runDate, roster, scores, details, alerts, events };
  },
  ['db:world-rows'],
  { revalidate: WEEKLY_REVALIDATE },
);

/**
 * The week to show: `week` when it is a stored week, otherwise the latest.
 *
 * @returns The ISO date, or null when no week is stored.
 */
export function resolveWeek(weeks: string[], week?: string | null): string | null {
  if (week && ISO_DATE.test(week) && weeks.includes(week)) return week;
  return weeks[weeks.length - 1] ?? null;
}

/** The markets table with the latest quotes (refreshed every minute). */
export async function getMarketPrices(): Promise<MarketPrice[]> {
  return shapeMarkets(await getQuotes());
}

/**
 * Everything the World Map page shows for one week.
 *
 * @param week - ISO date of the week; an unknown or malformed one gives the latest.
 * @returns The snapshot, or null when the database holds no week.
 */
export async function getWorldSnapshot(week?: string): Promise<WorldSnapshot | null> {
  const runDate = resolveWeek(await getWeeks(), week);
  if (runDate === null) return null;
  // Prices are fetched beside the hourly rows, not inside them, so they keep their one-minute refresh.
  const [rows, markets] = await Promise.all([getWorldRows(runDate), getMarketPrices()]);
  return shapeWorld(rows, markets, new Date());
}

// The World Map's server-side reads: cached database rows shaped into the page's contract.

import 'server-only';
import { unstable_cache } from 'next/cache';
import { readAlerts, readCalendar, readRoster, readWeeks, readWeekScores, readWorldDetails } from '../db';
import { GAUGE_CODES, shapeWorld, weekWindow, type WorldRows } from './shape';
import type { WorldSnapshot } from './types';

/** Seconds the weekly rows stay cached: three hours (the data itself changes once a week). */
export const WEEKLY_REVALIDATE = 3 * 3600;
/** Calendar events the bottom bar lists at most: a safety cap above a full week of them. */
const CALENDAR_LIMIT = 200;
/** The form of a week in a URL. */
const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

/** Every stored week, oldest first (cached). */
export const getWeeks = unstable_cache(readWeeks, ['db:weeks'], { revalidate: WEEKLY_REVALIDATE });

/** The country table (cached). */
export const getRoster = unstable_cache(readRoster, ['db:roster'], { revalidate: WEEKLY_REVALIDATE });

/** Every country's scores in the given weeks (cached per week list). */
export const getWeekScores = unstable_cache(readWeekScores, ['db:week-scores'], { revalidate: WEEKLY_REVALIDATE });

const getWorldRows = unstable_cache(
  async (runDate: string): Promise<Omit<WorldRows, 'events'>> => {
    const [weeks, roster] = await Promise.all([getWeeks(), getRoster()]);
    const { last16 } = weekWindow(weeks, runDate);
    const [scores, details, alerts] = await Promise.all([
      getWeekScores(last16),
      readWorldDetails(runDate, GAUGE_CODES),
      readAlerts(runDate),
    ]);
    return { weeks, runDate, roster, scores, details, alerts };
  },
  ['db:world-rows'],
  { revalidate: WEEKLY_REVALIDATE },
);

/** The week to show: `week` when it is a stored week, otherwise the latest; null when no week is stored. */
export function resolveWeek(weeks: string[], week?: string | null): string | null {
  if (week && ISO_DATE.test(week) && weeks.includes(week)) return week;
  return weeks[weeks.length - 1] ?? null;
}

/** The World Map snapshot of `week`, or of the latest week when `week` is unknown; null when no week is stored. */
export async function getWorldSnapshot(week?: string): Promise<WorldSnapshot | null> {
  const runDate = resolveWeek(await getWeeks(), week);
  if (runDate === null) return null;
  // The calendar is read uncached: it is laid out around "now", so a cached copy would show a stale day.
  const [rows, events] = await Promise.all([getWorldRows(runDate), readCalendar(CALENDAR_LIMIT)]);
  return shapeWorld({ ...rows, events }, new Date());
}

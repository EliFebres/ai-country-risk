// How the Country Detail page writes its dates and codes, beyond what lib/worldmap/format.ts offers.

import { formatDelta, formatScore, formatWeekShort, isMonthlyPeriod, MISSING, MONTHS } from '../worldmap/format';

const MS_PER_DAY = 86_400_000;

/** A UTC date from an ISO day (`2026-10-19`). */
const utc = (iso: string): Date => new Date(`${iso}T00:00:00Z`);

/** Whole days from one ISO date to another. */
const daysBetween = (from: string, to: string): number => Math.round((utc(to).getTime() - utc(from).getTime()) / MS_PER_DAY);

/**
 * The ISO date of the Monday starting the week an article's display date (`OCT 19`) falls in, or null when it cannot be read.
 * Article dates carry no year, so it comes from `runDate`, one year back when that would put the article after the run.
 */
export function articleWeek(display: string, runDate: string): string | null {
  const [monthName, dayText] = display.trim().split(/\s+/);
  const month = MONTHS.indexOf(monthName?.toUpperCase());
  const day = Number(dayText);
  if (month < 0 || !Number.isFinite(day)) return null;
  const run = utc(runDate);
  let date = new Date(Date.UTC(run.getUTCFullYear(), month, day));
  // Up to a week after the run date still belongs to this year (the run date is the week's Monday).
  if (date.getTime() - run.getTime() > 7 * MS_PER_DAY) date = new Date(Date.UTC(run.getUTCFullYear() - 1, month, day));
  const sinceMonday = (date.getUTCDay() + 6) % 7;
  return new Date(date.getTime() - sinceMonday * MS_PER_DAY).toISOString().slice(0, 10);
}

/** An article's impact on the score: `+0.02`, `-0.01`. */
export function formatImpact(impact: number | null): string {
  return impact === null ? MISSING : `${impact >= 0 ? '+' : '-'}${Math.abs(impact).toFixed(2)}`;
}

/** The ISO 8601 week number of an ISO date (`2026-11-30` is week 49). */
export function isoWeek(iso: string): number {
  const date = utc(iso);
  // The ISO week is the one holding the date's Thursday.
  date.setUTCDate(date.getUTCDate() + 3 - ((date.getUTCDay() + 6) % 7));
  const yearStart = Date.UTC(date.getUTCFullYear(), 0, 1);
  return Math.floor((date.getTime() - yearStart) / MS_PER_DAY / 7) + 1;
}

/** The current-state header code: `WK 49 // +0.01`, or `WK 49 // –` with no change. */
export function formatWeekMeta(runDate: string, delta: number | null): string {
  return `WK ${isoWeek(runDate)} // ${formatDelta(delta)}`;
}

/** The outlook header code: `4 WK VIEW // 0.59 - 0.64`, or `4 WK VIEW // –` with no horizon. */
export function formatHorizonMeta(low: number | null, high: number | null): string {
  if (low === null || high === null) return `4 WK VIEW // ${MISSING}`;
  return `4 WK VIEW // ${formatScore(low)} - ${formatScore(high)}`;
}

/** A watch item's due date as the list writes it: `THIS WK` within the run's week, else `DEC 10`. */
export function formatDue(dueDate: string | null, runDate: string): string | null {
  if (dueDate === null) return null;
  const days = daysBetween(runDate, dueDate);
  return days >= 0 && days < 7 ? 'THIS WK' : formatWeekShort(dueDate);
}

/** The watch list's header code: `3 ITEMS`, `1 ITEM`, `0 ITEMS`. */
export function formatItemCount(count: number): string {
  return `${count} ${count === 1 ? 'ITEM' : 'ITEMS'}`;
}

/**
 * A key input's vintage: source code and period for yearly data (`WGI 2025`), or days from `as_of` to the run date
 * for monthly data (`IMF 16D`); `source` is the registry's short code, null when unknown.
 */
export function formatVintage(source: string | null, period: number | string, asOf: string | null, runDate: string): string {
  const age = isMonthlyPeriod(period) && asOf !== null ? `${Math.max(0, daysBetween(asOf.slice(0, 10), runDate))}D` : String(period);
  return source === null ? age : `${source} ${age}`;
}

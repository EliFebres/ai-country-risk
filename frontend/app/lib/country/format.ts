// app/lib/country/format.ts
// How the Country Detail page writes its dates and codes, beyond what lib/worldmap/format.ts offers.

import { formatDelta, formatScore, formatWeekShort, isMonthlyPeriod, MISSING } from '../worldmap/format';

const MONTHS = ['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC'];
const MS_PER_DAY = 86_400_000;

/** A UTC date from an ISO day (`2026-10-19`). */
const utc = (iso: string): Date => new Date(`${iso}T00:00:00Z`);

/**
 * The ISO date of the Monday that starts the week an article falls in. Article dates carry no
 * year (`OCT 19`); the year is taken from the run date, stepping back one when that would put
 * the article after it (an article from December read in January).
 *
 * @param display - The article's display date, `MMM DD`.
 * @param runDate - ISO date of the week on screen.
 * @returns The week's ISO date, or null when the display date cannot be read.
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

/** A display date (`OCT 19`) the given number of days before an ISO date. */
export function displayDateBefore(iso: string, days: number): string {
  const date = new Date(utc(iso).getTime() - days * MS_PER_DAY);
  return `${MONTHS[date.getUTCMonth()]} ${String(date.getUTCDate()).padStart(2, '0')}`;
}

/** An article's impact on the score: `+0.02`, `-0.01`. */
export const formatImpact = (impact: number | null): string =>
  impact === null ? MISSING : `${impact >= 0 ? '+' : '-'}${Math.abs(impact).toFixed(2)}`;

/** Whole days from one ISO date to another. */
const daysBetween = (from: string, to: string): number => Math.round((utc(to).getTime() - utc(from).getTime()) / MS_PER_DAY);

/** The ISO 8601 week number of an ISO date (`2026-11-30` is week 49). */
export function isoWeek(iso: string): number {
  const date = utc(iso);
  // The ISO week is the one holding the date's Thursday.
  date.setUTCDate(date.getUTCDate() + 3 - ((date.getUTCDay() + 6) % 7));
  const yearStart = Date.UTC(date.getUTCFullYear(), 0, 1);
  return Math.floor((date.getTime() - yearStart) / MS_PER_DAY / 7) + 1;
}

/** The current-state header code: `WK 49 // +0.01`, or `WK 49 // –` with no change. */
export const formatWeekMeta = (runDate: string, delta: number | null): string =>
  `WK ${isoWeek(runDate)} // ${formatDelta(delta)}`;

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
export const formatItemCount = (count: number): string => `${count} ${count === 1 ? 'ITEM' : 'ITEMS'}`;

/**
 * A key input's vintage: the source code and the period for yearly data (`WGI 2025`), or the
 * days from its `as_of` to the run date for monthly data (`IMF 16D`).
 *
 * @param source - The registry's short code for the source, or null when unknown.
 * @param period - The indicator's period.
 * @param asOf - ISO date the figure became knowable, or null when unknown.
 * @param runDate - ISO date of the week shown.
 */
export function formatVintage(source: string | null, period: number | string, asOf: string | null, runDate: string): string {
  const age = isMonthlyPeriod(period) && asOf !== null ? `${Math.max(0, daysBetween(asOf.slice(0, 10), runDate))}D` : String(period);
  return source === null ? age : `${source} ${age}`;
}

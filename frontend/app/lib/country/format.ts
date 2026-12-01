// app/lib/country/format.ts
//
// How the Country Detail page reads and writes its dates and numbers, beyond what the World Map's
// format.ts already offers.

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
export const formatImpact = (impact: number): string => `${impact >= 0 ? '+' : '-'}${Math.abs(impact).toFixed(2)}`;

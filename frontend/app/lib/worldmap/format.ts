// app/lib/worldmap/format.ts
//
// How the World Map page writes its numbers and dates.

const MONTHS = ['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC'];

/** Values this close to zero are written and colored as zero. */
const ZERO_EPSILON = 0.005;

/** A score with two decimals: `0.63`. */
export const formatScore = (score: number): string => score.toFixed(2);

/**
 * A signed change: `+0.01`, `-0.01`, and `0.00` when it rounds to zero.
 *
 * @param delta - The change.
 * @param digits - Decimals to show.
 */
export function formatDelta(delta: number, digits: number = 2): string {
  if (Math.abs(delta) < ZERO_EPSILON) return (0).toFixed(digits);
  return `${delta > 0 ? '+' : '-'}${Math.abs(delta).toFixed(digits)}`;
}

/** The tone of a change: risk going up is the accent color, down is teal, flat is dim. */
export function deltaTone(delta: number): 'accent' | 'teal' | 'dim' {
  if (Math.abs(delta) < ZERO_EPSILON) return 'dim';
  return delta > 0 ? 'accent' : 'teal';
}

/** A local clock time on the 12-hour clock: `8:30 AM`. */
export function formatClockTime(date: Date): string {
  const hours = date.getHours();
  const minutes = String(date.getMinutes()).padStart(2, '0');
  return `${hours % 12 === 0 ? 12 : hours % 12}:${minutes} ${hours < 12 ? 'AM' : 'PM'}`;
}

/** A local calendar day as a sortable key: `2026-10-19`. */
export function localDayKey(date: Date): string {
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${date.getFullYear()}-${month}-${day}`;
}

const WEEKDAYS = ['SUN', 'MON', 'TUE', 'WED', 'THU', 'FRI', 'SAT'];
const MS_PER_DAY = 86_400_000;

/**
 * A day relative to now, in local time: `Today`, `Tomorrow`, `Yesterday`, or the weekday
 * (`THU`), each with its date (`OCT 19`).
 */
export function formatRelativeDay(date: Date, now: Date): { name: string; date: string } {
  const startOf = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((startOf(date) - startOf(now)) / MS_PER_DAY);
  const name = days === 0 ? 'Today' : days === 1 ? 'Tomorrow' : days === -1 ? 'Yesterday' : WEEKDAYS[date.getDay()];
  return { name, date: `${MONTHS[date.getMonth()]} ${String(date.getDate()).padStart(2, '0')}` };
}

/** Locale for prices, fixed so thousands separators do not change with the visitor's settings. */
const PRICE_LOCALE = 'en-US';

/**
 * A market price as the original dashboard's Prices pane wrote it: a yield with two decimals
 * and a percent sign, prices of 1,000 and up with separators and one decimal, prices from 1 with
 * two decimals, smaller prices with four. Missing: a dash.
 *
 * @param px - The price or yield.
 * @param isYield - The price is a bond yield in percent.
 */
export function formatPrice(px: number | null, isYield: boolean): string {
  if (px === null) return '-';
  if (isYield) return `${px.toFixed(2)}%`;
  if (px >= 1000) return px.toLocaleString(PRICE_LOCALE, { maximumFractionDigits: 1 });
  if (px >= 1) return px.toFixed(2);
  return px.toFixed(4);
}

/**
 * A market change: `+0.42%` for prices, `+0.04` (points) for bond yields. Missing: a dash.
 *
 * @param change - The change, in percent (or points for yields).
 * @param isYield - The row is a bond yield.
 */
export function formatPriceChange(change: number | null, isYield: boolean): string {
  if (change === null) return '-';
  const signed = `${change >= 0 ? '+' : ''}${change.toFixed(2)}`;
  return isYield ? signed : `${signed}%`;
}

/** Split an ISO date (`2026-10-19`) into numbers without going through a time zone. */
function parts(iso: string): { year: number; month: number; day: number } {
  const [year, month, day] = iso.split('-').map(Number);
  return { year, month, day };
}

/** A week as the picker shows it: `OCT 19, 2026`. */
export function formatWeekLong(iso: string): string {
  const { year, month, day } = parts(iso);
  return `${MONTHS[month - 1]} ${String(day).padStart(2, '0')}, ${year}`;
}

/** A week as captions show it: `OCT 19`. */
export function formatWeekShort(iso: string): string {
  const { month, day } = parts(iso);
  return `${MONTHS[month - 1]} ${String(day).padStart(2, '0')}`;
}

/** The ISO date `weeks` weeks before an ISO date. */
export function weeksBefore(iso: string, weeks: number): string {
  const { year, month, day } = parts(iso);
  const date = new Date(Date.UTC(year, month - 1, day - weeks * 7));
  return date.toISOString().slice(0, 10);
}

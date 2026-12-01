// app/lib/worldmap/format.ts
// How both pages write numbers, dates and ages; a missing value is written as `MISSING`.

/** What the pages write in place of a value the database does not hold. */
export const MISSING = '–';

const MONTHS = ['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC'];

/** Values this close to zero are written and colored as zero. */
const ZERO_EPSILON = 0.005;

/** A score with two decimals: `0.63`. */
export const formatScore = (score: number | null): string => (score === null ? MISSING : score.toFixed(2));

/**
 * A signed change: `+0.01`, `-0.01`, and `0.00` when it rounds to zero.
 *
 * @param delta - The change, or null when there is none.
 * @param digits - Decimals to show.
 */
export function formatDelta(delta: number | null, digits: number = 2): string {
  if (delta === null) return MISSING;
  if (Math.abs(delta) < ZERO_EPSILON) return (0).toFixed(digits);
  return `${delta > 0 ? '+' : '-'}${Math.abs(delta).toFixed(digits)}`;
}

/** The tone of a change: risk going up is the accent color, down is teal, flat or missing is dim. */
export function deltaTone(delta: number | null): 'accent' | 'teal' | 'dim' {
  if (delta === null || Math.abs(delta) < ZERO_EPSILON) return 'dim';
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
const MS_PER_MINUTE = 60_000;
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
 * A market price: a yield with two decimals and a percent sign, prices of 1,000 and up with
 * separators and one decimal, prices from 1 with two decimals, smaller prices with four.
 *
 * @param px - The price or yield, or null when the feed has none.
 * @param isYield - The price is a bond yield in percent.
 */
export function formatPrice(px: number | null, isYield: boolean): string {
  if (px === null) return MISSING;
  if (isYield) return `${px.toFixed(2)}%`;
  if (px >= 1000) return px.toLocaleString(PRICE_LOCALE, { maximumFractionDigits: 1 });
  if (px >= 1) return px.toFixed(2);
  return px.toFixed(4);
}

/**
 * A market change: `+0.42%` for prices, `+0.04` (points) for bond yields.
 *
 * @param change - The change, in percent (or points for yields), or null when there is none.
 * @param isYield - The row is a bond yield.
 */
export function formatPriceChange(change: number | null, isYield: boolean): string {
  if (change === null) return MISSING;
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

/** The UTC day of a timestamp as captions show it (`NOV 26`), or null when it cannot be read. */
export function formatDayShort(timestamp: string | null): string | null {
  if (timestamp === null) return null;
  const ms = Date.parse(timestamp);
  if (Number.isNaN(ms)) return null;
  return formatWeekShort(new Date(ms).toISOString().slice(0, 10));
}

/**
 * How long ago a timestamp was: `12m ago`, `5h ago`, `2d ago`.
 *
 * @param timestamp - ISO 8601 timestamp, or null.
 * @param now - The moment to measure from.
 * @returns The age, or null when the timestamp is null or cannot be read.
 */
export function formatAge(timestamp: string | null, now: Date): string | null {
  if (timestamp === null) return null;
  const ms = Date.parse(timestamp);
  if (Number.isNaN(ms)) return null;
  const minutes = Math.max(0, Math.floor((now.getTime() - ms) / MS_PER_MINUTE));
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  return `${Math.floor(hours / 24)}d ago`;
}

/** The sidebar's update stamp: `UPDATED 2D AGO`. */
export function formatUpdated(timestamp: string, now: Date): string {
  return `UPDATED ${(formatAge(timestamp, now) ?? MISSING).toUpperCase()}`;
}

/**
 * An indicator value by its registry unit: percentages with one decimal (`29.7%`),
 * z-scores with two decimals (`-0.53`), anything else with one decimal at most (`476`, `0.8`).
 *
 * @param value - The value as scored.
 * @param unit - The registry unit, or null when the indicator is not in the registry.
 */
export function formatIndicatorValue(value: number, unit: string | null): string {
  if (unit !== null && unit.startsWith('%')) return `${value.toFixed(1)}%`;
  if (unit === 'z-score') return value.toFixed(2);
  return String(Math.round(value * 10) / 10);
}

/** A monthly period as the backend stores it: `2026-09`. */
const MONTHLY_PERIOD = /^(\d{4})-(\d{2})$/;

/** Whether an indicator period is a month (`2026-09`) rather than a year (`2025`). */
export const isMonthlyPeriod = (period: number | string): boolean =>
  typeof period === 'string' && MONTHLY_PERIOD.test(period);

/** An indicator period as the gauges write it: `2025`, `SEP 2026`. */
export function formatPeriod(period: number | string): string {
  const match = typeof period === 'string' ? MONTHLY_PERIOD.exec(period) : null;
  if (match) return `${MONTHS[Number(match[2]) - 1]} ${match[1]}`;
  return String(period);
}

/** A stored summary as one paragraph: its `- ` bullet lines are joined into sentences. */
export function summaryParagraph(summary: string | null): string | null {
  if (summary === null) return null;
  const lines = summary.split('\n').map((line) => line.replace(/^\s*-\s+/, '').trim());
  return lines.filter(Boolean).join(' ') || null;
}

// How both pages write numbers, dates and ages; a missing value is written as `MISSING`.

/** What the pages write in place of a value the database does not hold. */
export const MISSING = '–';

/** Month abbreviations as the pages write them, January first. */
export const MONTHS = ['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC'];

/** Values this close to zero are written and colored as zero. */
const ZERO_EPSILON = 0.005;

/** A score with two decimals: `0.63`. */
export function formatScore(score: number | null): string {
  return score === null ? MISSING : score.toFixed(2);
}

/** A signed change with `digits` decimals: `+0.01`, `-0.01`, and `0.00` when it rounds to zero. */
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

/** A day relative to now, in local time: `Today`, `Tomorrow`, `Yesterday` or the weekday (`THU`), with its date (`OCT 19`). */
export function formatRelativeDay(date: Date, now: Date): { name: string; date: string } {
  const startOf = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((startOf(date) - startOf(now)) / MS_PER_DAY);
  const name = days === 0 ? 'Today' : days === 1 ? 'Tomorrow' : days === -1 ? 'Yesterday' : WEEKDAYS[date.getDay()];
  return { name, date: formatWeekShort(localDayKey(date)) };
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

/** The UTC day of a timestamp as captions show it (`NOV 26`), or null when it cannot be read. */
export function formatDayShort(timestamp: string | null): string | null {
  if (timestamp === null) return null;
  const ms = Date.parse(timestamp);
  if (Number.isNaN(ms)) return null;
  return formatWeekShort(new Date(ms).toISOString().slice(0, 10));
}

/** How long before `now` an ISO timestamp was (`12m ago`, `5h ago`, `2d ago`), or null when it is missing or unreadable. */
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

/** An indicator value by its registry unit (null when unregistered): `29.7%`, z-scores `-0.53`, else one decimal at most (`476`). */
export function formatIndicatorValue(value: number, unit: string | null): string {
  if (unit !== null && unit.startsWith('%')) return `${value.toFixed(1)}%`;
  if (unit === 'z-score') return value.toFixed(2);
  return String(Math.round(value * 10) / 10);
}

/** A monthly period as the backend stores it: `2026-09`. */
const MONTHLY_PERIOD = /^(\d{4})-(\d{2})$/;

/** Whether an indicator period is a month (`2026-09`) rather than a year (`2025`). */
export function isMonthlyPeriod(period: number | string): boolean {
  return typeof period === 'string' && MONTHLY_PERIOD.test(period);
}

/** An indicator period as the gauges write it: `2025`, `SEP 2026`. */
export function formatPeriod(period: number | string): string {
  const match = typeof period === 'string' ? MONTHLY_PERIOD.exec(period) : null;
  if (match) return `${MONTHS[Number(match[2]) - 1]} ${match[1]}`;
  return String(period);
}

/** Bullet glyphs a summary may carry anywhere in its text. */
const BULLET_GLYPHS = /[•·▪●◦‣⁃]/g;
/** A list marker at the start of a line: a dash, an asterisk or a number. */
const LINE_MARKER = /^\s*(?:[-*–—]|\d+[.)])\s+/;

/** A stored summary as one paragraph: bullet markers of any kind are removed and the lines joined into sentences. */
export function summaryParagraph(summary: string | null): string | null {
  if (summary === null) return null;
  const lines = summary.replace(BULLET_GLYPHS, '\n').split('\n').map((line) => line.replace(LINE_MARKER, '').trim());
  return lines.filter(Boolean).join(' ') || null;
}

/** A conflict in a few words and what it added to the score: `MAJOR CONFLICT ABROAD // +0.15`. */
export function formatConflict(conflict: { size: string; theatre: 'abroad' | 'home'; points: number }): string {
  return `${conflict.size} conflict ${conflict.theatre === 'home' ? 'at home' : 'abroad'} // +${conflict.points.toFixed(2)}`;
}

/** What the investability badge says, for a tooltip or a screen reader. */
export const UNINVESTABLE_NOTE = 'The week\'s news says foreign investors are barred. The risk score is not changed by this.';

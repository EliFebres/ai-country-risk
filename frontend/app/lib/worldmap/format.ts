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

/** A market change in percent: `+0.4%`, `-1.8%`. */
export const formatPercent = (pct: number): string => `${pct >= 0 ? '+' : '-'}${Math.abs(pct).toFixed(1)}%`;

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

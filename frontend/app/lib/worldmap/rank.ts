import { MONTHS } from './format';
import type { Category, CountryDetail } from './types';

/** Category levels run from 0 to this. */
const MAX_LEVEL = 4;

/** A period as the gauges write it (`2025`, `SEP 2026`) as a number that orders it; null for anything else. */
function periodOrder(period: string): number | null {
  const match = /^(?:([A-Z]{3}) )?(\d{4})$/.exec(period);
  if (!match) return null;
  return Number(match[2]) * 12 + (match[1] ? MONTHS.indexOf(match[1]) : 0);
}

/** The span of the periods a ranking's readings are from: `2025`, or `2022 – SEP 2026`. Null when none has a period. */
export function periodSpan(rows: { as_of: string | null }[]): string | null {
  const dated = rows
    .map((row) => ({ period: row.as_of, order: row.as_of === null ? null : periodOrder(row.as_of) }))
    .filter((p): p is { period: string; order: number } => p.order !== null)
    .sort((a, b) => a.order - b.order);
  if (dated.length === 0) return null;
  const first = dated[0].period;
  const last = dated[dated.length - 1].period;
  return first === last ? first : `${first} – ${last}`;
}

/** One country's row in a ranking. */
export type RankRow = {
  iso2: string;
  name: string;
  /** The preformatted reading, for example `2.2%`; null when the country has none. */
  value: string | null;
  /** The reading as a 0..1 risk, what the ranking orders by; null when the country has none. */
  progress: number | null;
  /** The period the reading is from, when it has one of its own. */
  as_of: string | null;
  /** 1 = lowest risk; countries with the same risk share a rank. Null when the country has no reading. */
  rank: number | null;
};

type Reading = Pick<RankRow, 'value' | 'progress' | 'as_of'>;

/** Every country's reading, lowest risk first. Ties are ordered by name and share a rank;
 *  countries with no reading come last, unranked. */
function rank(details: Record<string, CountryDetail>, read: (detail: CountryDetail) => Reading): RankRow[] {
  const rows = Object.values(details).map((detail): RankRow => ({ iso2: detail.iso2, name: detail.name, ...read(detail), rank: null }));
  rows.sort((a, b) => {
    if (a.progress === null || b.progress === null) {
      if (a.progress !== b.progress) return a.progress === null ? 1 : -1;
    } else if (a.progress !== b.progress) {
      return a.progress - b.progress;
    }
    return a.name.localeCompare(b.name);
  });
  rows.forEach((row, i) => {
    if (row.progress === null) return;
    const above = rows[i - 1];
    row.rank = above && above.progress === row.progress ? above.rank : i + 1;
  });
  return rows;
}

/** Every country's reading of one gauge (by its place in the gauge row), lowest risk first. */
export function rankGauge(details: Record<string, CountryDetail>, index: number): RankRow[] {
  return rank(details, (detail) => {
    const gauge = detail.gauges[index];
    return { value: gauge?.value ?? null, progress: gauge?.progress ?? null, as_of: gauge?.as_of ?? null };
  });
}

/** Every country's level in one category, lowest first. The level is written to two decimals,
 *  which is exact: a level is a whole score out of 100, divided by 25. */
export function rankCategory(details: Record<string, CountryDetail>, category: Category): RankRow[] {
  return rank(details, (detail) => {
    const level = detail.categories[category] ?? null;
    return { value: level === null ? null : level.toFixed(2), progress: level === null ? null : level / MAX_LEVEL, as_of: null };
  });
}

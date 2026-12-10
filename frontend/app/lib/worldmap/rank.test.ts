import { describe, expect, it } from 'vitest';
import { periodSpan, rankCategory, rankGauge } from './rank';
import type { CountryDetail, Gauge } from './types';

const gauge = (progress: number | null): Gauge => ({
  title: 'Inflation',
  value: progress === null ? null : `${progress * 10}%`,
  progress,
  as_of: progress === null ? null : '2025',
});

/** Details holding only what the ranking reads. */
function details(scores: Record<string, [name: string, progress: number | null]>): Record<string, CountryDetail> {
  return Object.fromEntries(
    Object.entries(scores).map(([iso2, [name, progress]]) => [iso2, { iso2, name, gauges: [gauge(progress)] } as unknown as CountryDetail]),
  );
}

describe('periodSpan', () => {
  it('writes one period when every reading shares it', () => {
    expect(periodSpan([{ as_of: '2025' }, { as_of: '2025' }, { as_of: null }])).toBe('2025');
  });

  it('writes the earliest and latest period, months included', () => {
    expect(periodSpan([{ as_of: 'SEP 2026' }, { as_of: '2022' }, { as_of: 'OCT 2026' }, { as_of: 'DEC 2025' }])).toBe('2022 – OCT 2026');
  });

  it('is null when no reading has a period', () => {
    expect(periodSpan([{ as_of: null }])).toBeNull();
  });
});

describe('rankCategory', () => {
  const levels = (byCountry: Record<string, [name: string, level: number | null]>): Record<string, CountryDetail> =>
    Object.fromEntries(
      Object.entries(byCountry).map(([iso2, [name, level]]) => [iso2, { iso2, name, categories: { ORDER: level } } as unknown as CountryDetail]),
    );

  it('orders lowest level first, sharing a rank on a tie and leaving a missing level last', () => {
    const rows = rankCategory(levels({ TR: ['Türkiye', 3.2], DK: ['Denmark', 0.48], KW: ['Kuwait', null], FI: ['Finland', 0.48] }), 'ORDER');
    expect(rows.map((r) => r.iso2)).toEqual(['DK', 'FI', 'TR', 'KW']);
    expect(rows.map((r) => r.rank)).toEqual([1, 1, 3, null]);
    expect(rows[0]).toEqual({ iso2: 'DK', name: 'Denmark', value: '0.48', progress: 0.12, as_of: null, rank: 1 });
    expect(rows[3].value).toBeNull();
  });
});

describe('rankGauge', () => {
  it('orders lowest risk first', () => {
    const rows = rankGauge(details({ TR: ['Türkiye', 1], DK: ['Denmark', 0], PT: ['Portugal', 0.3] }), 0);
    expect(rows.map((r) => r.iso2)).toEqual(['DK', 'PT', 'TR']);
    expect(rows.map((r) => r.rank)).toEqual([1, 2, 3]);
    expect(rows[1]).toEqual({ iso2: 'PT', name: 'Portugal', value: '3%', progress: 0.3, as_of: '2025', rank: 2 });
  });

  it('orders ties by name and gives them one rank', () => {
    const rows = rankGauge(details({ FI: ['Finland', 0], PT: ['Portugal', 0.3], DK: ['Denmark', 0], AE: ['United Arab Emirates', 0] }), 0);
    expect(rows.map((r) => r.iso2)).toEqual(['DK', 'FI', 'AE', 'PT']);
    expect(rows.map((r) => r.rank)).toEqual([1, 1, 1, 4]);
  });

  it('puts a country with no reading last, unranked', () => {
    const rows = rankGauge(details({ KW: ['Kuwait', null], TR: ['Türkiye', 1], AT: ['Austria', null] }), 0);
    expect(rows.map((r) => r.iso2)).toEqual(['TR', 'AT', 'KW']);
    expect(rows.map((r) => r.rank)).toEqual([1, null, null]);
    expect(rows[2].value).toBeNull();
  });

  it('treats a gauge the country does not have as no reading', () => {
    const rows = rankGauge(details({ TR: ['Türkiye', 1] }), 3);
    expect(rows).toEqual([{ iso2: 'TR', name: 'Türkiye', value: null, progress: null, as_of: null, rank: null }]);
  });
});

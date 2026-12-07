// Tests of the Country Detail page's row shaping, on hand-built rows.

import { describe, expect, it } from 'vitest';
import type { ArticleRow, CountryRow, WatchRow, WeekScoreRow } from '../db';
import { formatWeekMeta, isoWeek } from './format';
import { shapeCountry, type CountryRows } from './shape';

const LATEST = '2026-11-30';

/** `count` Mondays ending on LATEST, oldest first. */
const mondays = (count: number): string[] =>
  Array.from({ length: count }, (_, i) => new Date(Date.parse(`${LATEST}T00:00:00Z`) - (count - 1 - i) * 7 * 86_400_000).toISOString().slice(0, 10));

function score(iso2: string, run_date: string, score_12m: number, ledgers: Partial<WeekScoreRow> = {}): WeekScoreRow {
  return {
    iso2, run_date, score_12m,
    friction_score: 50, order_score: 50, information_score: 50, edge_score: 50,
    scoring_model: 'model-a',
    uninvestable: false,
    ...ledgers,
  };
}

function countryRow(extra: Partial<CountryRow> = {}): CountryRow {
  return {
    iso2: 'TR',
    run_date: LATEST,
    bullet_summary: 'Summary.',
    ledgers: { friction: { data: 63 }, order: { data: 59.7 }, information: { data: null }, edge: { data: 65.2 } },
    news_scores: { friction: { n_answered: 1, n_questions: 6 }, order: { n_answered: 3, n_questions: 6 }, information: { n_answered: 3, n_questions: 3 } },
    indicators: {},
    conflict: null,
    uninvestable: false,
    manifest_indicators: [],
    ...extra,
  };
}

/** Country rows for TR over `count` weeks; TR's score rises 1 point a week to 60. */
function rows(count: number, extra: Partial<CountryRows> = {}): CountryRows {
  const weeks = mondays(count);
  const history = weeks.map((week, i) => score('TR', week, 60 - (count - 1 - i), { friction_score: 40 + i }));
  return {
    iso2: 'TR',
    weeks,
    roster: [{ iso2: 'TR', name: 'Turkey' }, { iso2: 'DK', name: 'Denmark' }, { iso2: 'AE', name: 'United Arab Emirates' }],
    history,
    weekScores: [history[history.length - 1], score('DK', LATEST, 3), score('AE', LATEST, 70)],
    worldMeans: weeks.map((run_date) => ({ run_date, mean: 40 })),
    row: countryRow(),
    articles: [],
    outlook: null,
    watch: [],
    repeat: null,
    series: [],
    ...extra,
  };
}

const article = (id: string, weight: number | null, questions: string[], position: number): ArticleRow => ({
  id, url: `https://e.org/${id}`, title: `Title ${id}`, publisher: 'Pub', published: '2026-11-26T08:00:00Z', weight, questions, position,
});

describe('shapeCountry', () => {
  it('returns null when the country has no row in or before the week', () => {
    expect(shapeCountry(rows(1, { history: [] }))).toBeNull();
  });

  it('divides scores by 100 and ledger scores by 25', () => {
    const snap = shapeCountry(rows(1));
    expect(snap?.readout.score).toBe(0.6);
    expect(snap?.readout.category_level.FRICTION).toBe(40 / 25);
    expect(snap?.series.categories.ORDER).toEqual([2]);
    expect(snap?.readout.vs_world).toBeCloseTo(0.2);
    expect(snap?.readout.rank).toBe(2);
    expect(snap?.readout.rated).toBe(3);
    expect(snap?.readout.uninvestable).toBe(false);
    expect(snap?.readout.conflict).toBeNull();
    expect(snap?.pulse.state).toBe('medium');
  });

  it('has a one-point history in week 1', () => {
    const snap = shapeCountry(rows(1));
    expect(snap?.weeks).toEqual([LATEST]);
    expect(snap?.series.risk).toEqual([0.6]);
    expect(snap?.readout.delta_wk).toBeNull();
    expect(snap?.readout.category_delta_wk.FRICTION).toBeNull();
    expect(snap?.ranges).toEqual([
      { key: '3M', enabled: false }, { key: '6M', enabled: false }, { key: '1Y', enabled: false }, { key: 'ALL', enabled: true },
    ]);
    expect(snap?.range_default).toBe('ALL');
    expect(snap?.series.max_index).toBeNull();
    expect(snap?.series.min_index).toBeNull();
    expect(snap?.brief.current_state.meta).toBe('WK 49 // –');
  });

  it('brings the weekly changes alive in week 2', () => {
    const snap = shapeCountry(rows(2));
    expect(snap?.series.risk).toEqual([0.59, 0.6]);
    expect(snap?.readout.delta_wk).toBeCloseTo(0.01);
    expect(snap?.readout.category_delta_wk.FRICTION).toBeCloseTo(1 / 25);
    expect(snap?.readout.category_delta_wk.ORDER).toBe(0);
    expect(snap?.series.max_index).toBe(0);
    expect(snap?.series.min_index).toBe(0);
    expect(snap?.brief.current_state.meta).toBe('WK 49 // +0.01');
  });

  it('enables 3M from 16 weeks and finds the extremes within it', () => {
    const snap = shapeCountry(rows(20));
    expect(snap?.series.risk).toHaveLength(20);
    expect(snap?.ranges.map((r) => r.enabled)).toEqual([true, false, false, true]);
    expect(snap?.range_default).toBe('3M');
    // The 3M window is indices 4..19; the latest (19) is left out.
    expect(snap?.series.max_index).toBe(18);
    expect(snap?.series.min_index).toBe(4);
  });

  it('turns no outlook, no repeat row and a null ledger into nulls', () => {
    const base = rows(1);
    base.history = [{ ...base.history[0], edge_score: null }];
    base.weekScores[0] = base.history[0];
    const snap = shapeCountry(base);
    expect(snap?.brief.headed).toEqual({ meta: '4 WK VIEW // –', text: null, horizon_low: null, horizon_high: null });
    expect(snap?.readout.repeat_spread).toBeNull();
    expect(snap?.readout.category_level.EDGE).toBeNull();
    expect(snap?.pulse.composition.EDGE).toEqual({ level: null, news_delta: null, data_level: 65.2 / 25, checklist_answered: null, checklist_total: null });
    expect(snap?.pulse.composition.INFORMATION.data_level).toBeNull();
    expect(snap?.pulse.composition.INFORMATION.news_delta).toBeNull();
    expect(snap?.pulse.evidence).toEqual({ passed: 0, total: 0 });
    expect(snap?.brief.watch_list).toEqual({ meta: '0 ITEMS', items: [] });
    expect(snap?.pulse.vintages).toBeNull();
  });

  it('shapes the outlook and the repeat spread', () => {
    const snap = shapeCountry(
      rows(1, { outlook: { headed_text: '59-66, up.', score_low: 59, score_high: 64, confidence: 0.38 }, repeat: { spread_12m: 1 } }),
    );
    expect(snap?.brief.headed).toEqual({ meta: '4 WK VIEW // 0.59 - 0.64', text: '59-66, up.', horizon_low: 0.59, horizon_high: 0.64 });
    expect(snap?.readout.repeat_spread).toBe(0.01);
  });

  it('keeps the watch list in the order it is given (shown_rank or the ledger order)', () => {
    const watch: WatchRow[] = [
      { item_id: 'c', title: 'Third', due_date: '2027-01-12', position: 3 },
      { item_id: 'a', title: 'First', due_date: '2026-12-03', position: 1 },
      { item_id: 'b', title: 'Second', due_date: null, position: 2 },
    ];
    const list = shapeCountry(rows(1, { watch }))?.brief.watch_list;
    expect(list?.items.map((i) => i.text)).toEqual(['First', 'Second', 'Third']);
    expect(list?.items.map((i) => i.when)).toEqual(['THIS WK', null, 'JAN 12']);
    expect(list?.meta).toBe('3 ITEMS');
  });

  it('lists only cited articles, heaviest first, with their categories', () => {
    const articles = [article('a1', 0, [], 1), article('a2', 2, ['O2'], 2), article('a3', 5, ['I3', 'F1', 'I1'], 3), article('a4', 2, ['E1'], 4)];
    const snap = shapeCountry(rows(1, { articles }));
    const list = snap?.articles;
    expect(snap?.pulse.evidence).toEqual({ passed: 3, total: 4 });
    expect(list?.map((a) => a.url)).toEqual(['https://e.org/a3', 'https://e.org/a2', 'https://e.org/a4']);
    expect(list?.[0]).toEqual({ date: 'NOV 26', source: 'Pub', title: 'Title a3', impact: 0.05, categories: ['FRICTION', 'INFORMATION'], url: 'https://e.org/a3' });
  });

  it('throws on a question code with an unknown letter', () => {
    expect(() => shapeCountry(rows(1, { articles: [article('a1', 2, ['X1'], 1)] }))).toThrow(/unknown letter/);
  });

  it('throws on a score_12m that is not an integer from 0 to 100', () => {
    const base = rows(1);
    base.history = [{ ...base.history[0], score_12m: 140 }];
    expect(() => shapeCountry(base)).toThrow(/score_12m 140/);
  });

  it('orders key inputs by category then registry and writes their value, vintage and trend', () => {
    const row = countryRow({
      indicators: {
        'RSF.PRESS.SCORE': { score: 95.1, value: 27.94, ledger: 'information', period: 2025 },
        'GOV_WGI_CC.EST': { score: 63.2, value: -0.5281, ledger: 'friction', period: 2025 },
        'FP.CPI.TOTL.ZG': { score: 100, value: 29.73, ledger: 'friction', period: '2026-09' },
      },
      manifest_indicators: [
        { code: 'FP.CPI.TOTL.ZG', period: '2026-09', source: 'IMF', as_of: '2026-11-14' },
        { code: 'GOV_WGI_CC.EST', period: 2025, source: 'World Bank WGI', as_of: '2026-11-30' },
        { code: 'RSF.PRESS.SCORE', period: 2025, source: 'RSF World Press Freedom Index', as_of: '2026-05-03' },
      ],
    });
    const series = [
      { indicator_code: 'GOV_WGI_CC.EST', source: 'World Bank WGI', period: 2024, as_of: '2025-11-30', value: -0.6, vintage: 2 },
      { indicator_code: 'GOV_WGI_CC.EST', source: 'World Bank WGI', period: 2023, as_of: '2025-11-30', value: 0, vintage: 2 },
      { indicator_code: 'RSF.PRESS.SCORE', source: 'RSF World Press Freedom Index', period: 2025, as_of: '2026-05-03', value: 27.94, vintage: 1 },
    ];
    const snap = shapeCountry(rows(1, { row, series }));
    expect(snap?.key_inputs).toEqual([
      { category: 'FRICTION', name: 'Inflation', value: '29.7%', trend: 'flat', vintage: 'IMF 16D' },
      { category: 'FRICTION', name: 'Control of corruption', value: '-0.53', trend: 'up', vintage: 'WGI 2025' },
      { category: 'INFORMATION', name: 'Press freedom', value: '27.9', trend: 'flat', vintage: 'RSF 2025' },
    ]);
    expect(snap?.pulse.vintages).toBe('IMF 16D // WGI 2025 // RSF 2025');
  });
});

describe('format', () => {
  it('writes the ISO week of the run date', () => {
    expect(isoWeek('2026-11-30')).toBe(49);
    expect(isoWeek('2027-01-01')).toBe(53);
    expect(isoWeek('2026-01-01')).toBe(1);
    expect(formatWeekMeta('2026-11-30', -0.02)).toBe('WK 49 // -0.02');
  });
});

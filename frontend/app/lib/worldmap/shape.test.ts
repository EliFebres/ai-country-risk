// Tests of the World Map's row shaping, on hand-built rows.

import { describe, expect, it } from 'vitest';
import type { AlertRow, RosterRow, WeekScoreRow, WorldDetailRow } from '../db';
import { formatAge, MISSING, formatDelta, formatScore, formatConflict, summaryParagraph } from './format';
import { shapeConflict, shapeWorld, type WorldRows } from './shape';

const NOW = new Date('2026-12-02T12:00:00Z');
const LATEST = '2026-11-30';

/** `count` Mondays ending on LATEST, oldest first. */
const mondays = (count: number): string[] =>
  Array.from({ length: count }, (_, i) => new Date(Date.parse(`${LATEST}T00:00:00Z`) - (count - 1 - i) * 7 * 86_400_000).toISOString().slice(0, 10));

const ROSTER: RosterRow[] = [
  { iso2: 'TR', name: 'Turkey' },
  { iso2: 'DK', name: 'Denmark' },
  { iso2: 'AE', name: 'United Arab Emirates' },
];

function score(iso2: string, run_date: string, score_12m: number, ledgers: Partial<WeekScoreRow> = {}): WeekScoreRow {
  return {
    iso2,
    run_date,
    score_12m,
    friction_score: 50,
    order_score: 50,
    information_score: 50,
    edge_score: 50,
    scoring_model: 'model-a',
    uninvestable: false,
    ...ledgers,
  };
}

function detail(iso2: string, run_date: string, extra: Partial<WorldDetailRow> = {}): WorldDetailRow {
  return { iso2, run_date, created_at: '2026-11-30T12:00:00Z', bullet_summary: `${iso2} summary`, top_articles: [], gauges: null, conflict: null, ...extra };
}

/** World rows for `weeks` weeks where each country's score is its base plus `step` per week. */
function world(weekCount: number, extra: Partial<WorldRows> = {}): WorldRows {
  const weeks = mondays(weekCount);
  const bases: Record<string, number> = { TR: 60, DK: 23, AE: 30 };
  const scores = weeks.flatMap((week, w) =>
    Object.entries(bases).map(([iso2, base]) => score(iso2, week, base - (weekCount - 1 - w), { friction_score: 40 + w })),
  );
  return {
    weeks,
    runDate: LATEST,
    roster: ROSTER,
    scores,
    details: Object.keys(bases).map((iso2) => detail(iso2, LATEST)),
    alerts: [],
    events: [],
    ...extra,
  };
}

describe('shapeWorld', () => {
  it('divides scores by 100 and ledger scores by 25', () => {
    const snap = shapeWorld(world(1), NOW);
    expect(snap.countries.TR.score).toBe(0.6);
    expect(snap.details.TR.categories.FRICTION).toBe(40 / 25);
    expect(snap.details.TR.categories.ORDER).toBe(2);
    expect(snap.world.mean).toBeCloseTo((60 + 23 + 30) / 300);
  });

  it('ranks highest first, ties by name, and selects rank 1', () => {
    const rows = world(1);
    rows.scores = [score('TR', LATEST, 30), score('DK', LATEST, 10), score('AE', LATEST, 30)];
    const snap = shapeWorld(rows, NOW);
    expect(snap.countries.TR.rank).toBe(1);
    expect(snap.countries.AE.rank).toBe(2);
    expect(snap.countries.DK.rank).toBe(3);
    expect(snap.selected).toBe('TR');
    expect(snap.world.highest.map((r) => r.iso2)).toEqual(['TR', 'AE', 'DK']);
    expect(snap.world.lowest.map((r) => r.iso2)).toEqual(['DK', 'AE', 'TR']);
  });

  it('counts an empty band as 0', () => {
    const snap = shapeWorld(world(1), NOW);
    expect(snap.world.bands).toEqual({ high: 0, elev: 1, low: 2 });
  });

  it('turns a null ledger and a missing gauge indicator into null', () => {
    const rows = world(1);
    rows.scores = rows.scores.map((s) => (s.iso2 === 'TR' ? { ...s, edge_score: null } : s));
    rows.details = rows.details.map((d) =>
      d.iso2 === 'TR' ? { ...d, gauges: { 'FP.CPI.TOTL.ZG': { score: 100, value: 29.73, period: '2026-09' } } } : d,
    );
    const snap = shapeWorld(rows, NOW);
    expect(snap.details.TR.categories.EDGE).toBeNull();
    const [inflation, ruleOfLaw] = snap.details.TR.gauges;
    expect(inflation).toEqual({ title: 'Inflation', value: '29.7%', progress: 1, as_of: 'SEP 2026' });
    expect(ruleOfLaw).toEqual({ title: 'Rule of law', value: null, progress: null, as_of: null });
  });

  it('keeps a gauge score of 0 as progress 0, not null', () => {
    const rows = world(1);
    rows.details = rows.details.map((d) =>
      d.iso2 === 'TR' ? { ...d, gauges: { 'FP.CPI.TOTL.ZG': { score: 0, value: 2.18, period: '2026-09' } } } : d,
    );
    const [inflation] = shapeWorld(rows, NOW).details.TR.gauges;
    expect(inflation).toEqual({ title: 'Inflation', value: '2.2%', progress: 0, as_of: 'SEP 2026' });
  });

  it('has no changes in week 1', () => {
    const snap = shapeWorld(world(1), NOW);
    expect(snap.countries.TR.prev_score).toBeNull();
    expect(snap.countries.TR.delta).toBeNull();
    expect(snap.details.TR.delta).toBeNull();
    expect(snap.details.TR.history_16w).toEqual([0.6]);
    expect(snap.world.delta).toBeNull();
    expect(snap.world.delta_4w).toBeNull();
    expect(snap.world.series_16w).toHaveLength(1);
    expect(snap.world.category_trends.FRICTION).toEqual({ mean_level: 40 / 25, move_4w: null });
  });

  it('brings the weekly changes alive in week 2', () => {
    const snap = shapeWorld(world(2), NOW);
    expect(snap.countries.TR.prev_score).toBe(0.59);
    expect(snap.countries.TR.delta).toBeCloseTo(0.01);
    expect(snap.details.TR.history_16w).toEqual([0.59, 0.6]);
    expect(snap.world.delta).toBeCloseTo(0.01);
    expect(snap.world.delta_4w).toBeNull();
  });

  it('keeps 16 weeks of a 20-week history and sets the 4-week moves', () => {
    const snap = shapeWorld(world(20), NOW);
    expect(snap.weeks).toHaveLength(20);
    expect(snap.details.TR.history_16w).toHaveLength(16);
    expect(snap.details.TR.history_16w[15]).toBe(0.6);
    expect(snap.world.series_16w).toHaveLength(16);
    expect(snap.world.delta_4w).toBeCloseTo(0.04);
    expect(snap.world.category_trends.FRICTION.move_4w).toBeCloseTo(4 / 25);
  });

  it('shows an earlier week from its own rows', () => {
    const rows = world(3);
    const snap = shapeWorld({ ...rows, runDate: rows.weeks[1], details: rows.details.map((d) => ({ ...d, run_date: rows.weeks[1] })) }, NOW);
    expect(snap.run_date).toBe(rows.weeks[1]);
    expect(snap.countries.TR.score).toBe(0.59);
    expect(snap.details.TR.history_16w).toEqual([0.58, 0.59]);
  });

  it('drops a country with no row from the history rather than inventing one', () => {
    const rows = world(3);
    rows.scores = rows.scores.filter((s) => !(s.iso2 === 'DK' && s.run_date === rows.weeks[1]));
    const snap = shapeWorld(rows, NOW);
    expect(snap.details.DK.history_16w).toHaveLength(2);
    expect(snap.countries.DK.delta).toBeNull();
  });

  it('throws on a score_12m that is not an integer from 0 to 100', () => {
    const rows = world(1);
    rows.scores[0] = { ...rows.scores[0], score_12m: 101 };
    expect(() => shapeWorld(rows, NOW)).toThrow(/score_12m 101/);
    rows.scores[0] = { ...rows.scores[0], score_12m: 60.5 };
    expect(() => shapeWorld(rows, NOW)).toThrow(/score_12m 60.5/);
  });

  it('throws on a ledger score outside 0 to 100', () => {
    const rows = world(1);
    rows.scores[0] = { ...rows.scores[0], order_score: 120 };
    expect(() => shapeWorld(rows, NOW)).toThrow(/ledger score 120/);
  });

  it('shapes alerts and rejects an unknown severity', () => {
    const alert: AlertRow = {
      rank: 1, severity: 'Critical', topic: 'Conflict', iso2: 'TR', source: null,
      published_at: '2026-12-02T07:00:00Z', title: 'A title', url: 'https://example.org', importance: null, rationale: null,
    };
    const snap = shapeWorld(world(1, { alerts: [alert] }), NOW);
    expect(snap.bottom.alerts[0]).toMatchObject({ severity: 'Critical', age: '5h ago', source: null, importance: null });
    expect(() => shapeWorld(world(1, { alerts: [{ ...alert, severity: 'Severe' }] }), NOW)).toThrow(/unknown severity/);
  });

  it('maps calendar importance and rejects an unknown one', () => {
    const event = { event_time: '2026-12-03T13:30:00Z', country_code: 'US', country_name: 'United States', event: 'CPI', importance: 'h' };
    expect(shapeWorld(world(1, { events: [event] }), NOW).bottom.events[0].importance).toBe('high');
    expect(() => shapeWorld(world(1, { events: [{ ...event, importance: 'x' }] }), NOW)).toThrow(/unknown importance/);
  });

  it('shows the investability badge and the conflict without changing the score', () => {
    const rows = world(1);
    const plain = shapeWorld(rows, NOW);
    expect(plain.countries.TR.uninvestable).toBe(false);
    expect(plain.details.TR.conflict).toBeNull();

    rows.scores = rows.scores.map((row) => (row.iso2 === 'TR' ? { ...row, uninvestable: true } : row));
    rows.details = rows.details.map((row) => (row.iso2 === 'TR' ? { ...row, conflict: { scale: 3, theatre: 'abroad', points: 15 } } : row));
    const snap = shapeWorld(rows, NOW);
    expect(snap.countries.TR.uninvestable).toBe(true);
    expect(snap.details.TR.uninvestable).toBe(true);
    expect(snap.world.highest[0]).toMatchObject({ iso2: 'TR', uninvestable: true });
    expect(snap.details.TR.conflict).toEqual({ size: 'major', theatre: 'abroad', points: 0.15 });
    expect(formatConflict(snap.details.TR.conflict!)).toBe('major conflict abroad // +0.15');
    expect(snap.countries.TR.score).toBe(plain.countries.TR.score);
    expect(snap.countries.DK.uninvestable).toBe(false);
  });

  it('reads a conflict that added nothing as no conflict, and rejects one it cannot name', () => {
    expect(shapeConflict(null, 'x')).toBeNull();
    expect(shapeConflict({ scale: 0, theatre: null, points: 0 }, 'x')).toBeNull();
    expect(shapeConflict({ scale: null, theatre: null }, 'x')).toBeNull();
    expect(shapeConflict({ scale: 1, theatre: 'home', points: 10 }, 'x')).toEqual({ size: 'minor', theatre: 'home', points: 0.1 });
    expect(() => shapeConflict({ scale: 5, theatre: 'home', points: 10 }, 'x')).toThrow(/conflict scale/);
    expect(() => shapeConflict({ scale: 2, theatre: 'sea', points: 10 }, 'x')).toThrow(/conflict theatre/);
  });

  it('keeps the three first news cards by rank', () => {
    const article = (rank: number) => ({ rank, source: 'S', title: `T${rank}`, url: `https://e.org/${rank}`, image: null, published_at: null });
    const rows = world(1);
    rows.details[0] = detail('TR', LATEST, { top_articles: [article(4), article(2), article(1), article(3)] });
    const news = shapeWorld(rows, NOW).details.TR.news;
    expect(news.map((n) => n.title)).toEqual(['T1', 'T2', 'T3']);
    expect(news[0].age).toBeNull();
  });
});

describe('format', () => {
  it('writes a missing value as the en dash', () => {
    expect(MISSING).toBe('–');
    expect(formatScore(null)).toBe(MISSING);
    expect(formatDelta(null)).toBe(MISSING);
    expect(formatAge('2026-11-30T12:00:00Z', NOW)).toBe('2d ago');
  });

  it('joins a summary into one paragraph without bullet markers', () => {
    expect(summaryParagraph('• Stress is in confidence. • A tax proposal is unapproved.')).toBe('Stress is in confidence. A tax proposal is unapproved.');
    expect(summaryParagraph('- First point.\n* Second point.')).toBe('First point. Second point.');
    expect(summaryParagraph('A sentence - with a dash.')).toBe('A sentence - with a dash.');
    expect(summaryParagraph('• ')).toBeNull();
  });
});

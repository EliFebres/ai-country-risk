// app/lib/country/shape.ts
// Pure functions turning database rows into the Country Detail page's contract type (see DATA.md).

import type {
  ArticleRow,
  CountryRow,
  OutlookRow,
  RepeatRow,
  RosterRow,
  SeriesRow,
  WatchRow,
  WeekScoreRow,
  WorldMeanRow,
} from '../db';
import { formatDayShort, formatIndicatorValue, summaryParagraph } from '../worldmap/format';
import {
  byCategory,
  diff,
  LEDGER_COLUMN,
  LEDGER_NAME,
  levelOf,
  mostCommon,
  nameOf,
  rankRows,
  REGISTRY,
  REPO_URL,
  scoreOf,
  TITLE,
  weekWindow,
} from '../worldmap/shape';
import { CATEGORIES, pulseStateOf, STATE_BANDS } from '../worldmap/tokens';
import type { Category } from '../worldmap/types';
import { formatDue, formatHorizonMeta, formatItemCount, formatVintage, formatWeekMeta } from './format';
import type { Article, Composition, CountrySnapshot, KeyInput, RangeKey, RangeOption, Trend, WatchItem } from './types';

/** Weeks of history each range needs; ALL is always enabled. */
const RANGE_WEEKS: Record<Exclude<RangeKey, 'ALL'>, number> = { '3M': 16, '6M': 28, '1Y': 52 };

/** Items the backend shows on a full watch list. */
const WATCH_LIST_SIZE = 5;

/** Vintages the Risk Pulse footer lists. */
const PULSE_VINTAGES = 3;

/** The category a checklist question code (`O2`) belongs to, by its letter. */
const QUESTION_CATEGORY: Record<string, Category> = { F: 'FRICTION', O: 'ORDER', I: 'INFORMATION', E: 'EDGE' };

const isNumber = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value);

/** The chart's range buttons for a history of `count` weeks, and the one selected on load. */
export function rangesFor(count: number): { ranges: RangeOption[]; range_default: RangeKey } {
  const ranges: RangeOption[] = [
    ...(Object.keys(RANGE_WEEKS) as Exclude<RangeKey, 'ALL'>[]).map((key) => ({ key, enabled: count >= RANGE_WEEKS[key] })),
    { key: 'ALL', enabled: true },
  ];
  return { ranges, range_default: count >= RANGE_WEEKS['3M'] ? '3M' : 'ALL' };
}

/** Indices of the highest and lowest risk before the last point, within the last `span` points. */
function extremes(risk: number[], span: number | null): { max_index: number | null; min_index: number | null } {
  const end = risk.length - 1;
  const start = span === null ? 0 : Math.max(0, risk.length - span);
  let max: number | null = null;
  let min: number | null = null;
  for (let i = start; i < end; i++) {
    if (max === null || risk[i] > risk[max]) max = i;
    if (min === null || risk[i] < risk[min]) min = i;
  }
  return { max_index: max, min_index: min };
}

/** The categories a question list touched, in display order. @throws Error on an unknown question letter. */
function categoriesOf(questions: string[], where: string): Category[] {
  const touched = new Set<Category>();
  for (const code of questions) {
    const category = QUESTION_CATEGORY[code.charAt(0)];
    if (category === undefined) throw new Error(`${where}: question code ${code} has an unknown letter`);
    touched.add(category);
  }
  return CATEGORIES.filter((c) => touched.has(c));
}

/** The articles a question cited, heaviest first (manifest order on ties). */
function shapeArticles(rows: ArticleRow[], where: string): Article[] {
  return rows
    .flatMap((row) =>
      // Weight 0 means no question cited it; an entry without a link or title cannot be shown.
      isNumber(row.weight) && row.weight > 0 && row.url !== null && row.title !== null
        ? [{ row, weight: row.weight, url: row.url, title: row.title }]
        : [],
    )
    .sort((a, b) => b.weight - a.weight || a.row.position - b.row.position)
    .map(({ row, weight, url, title }) => ({
      date: formatDayShort(row.published),
      source: row.publisher,
      title,
      impact: weight / 100,
      categories: categoriesOf(row.questions ?? [], `${where} article ${row.id ?? url}`),
      url,
    }));
}

/** The registry's position of every indicator code. */
const REGISTRY_ORDER = new Map(Object.keys(REGISTRY.indicators).map((code, index) => [code, index]));

/** The category of a backend ledger name (`friction`). */
const CATEGORY_OF_LEDGER = new Map<string, Category>(CATEGORIES.map((c) => [LEDGER_NAME[c], c]));

/** A key input's direction against the previous vintage of its series; flat without one. */
function trendOf(value: number, code: string, source: string | null, series: SeriesRow[]): Trend {
  const previous = series
    .filter((s) => s.indicator_code === code && s.vintage === 2 && (source === null || s.source === source))
    .sort((a, b) => b.period - a.period)[0];
  if (previous === undefined || previous.value === value) return 'flat';
  return value > previous.value ? 'up' : 'down';
}

/** Every scored indicator of the snapshot, in category then registry order. */
function shapeKeyInputs(row: CountryRow | null, series: SeriesRow[], runDate: string): KeyInput[] {
  const where = `${row?.iso2 ?? ''} ${runDate}`;
  const vintages = new Map((row?.manifest_indicators ?? []).map((m) => [m.code, m]));
  const inputs = Object.entries(row?.indicators ?? {}).flatMap(([code, entry]) => {
    const value = entry.value;
    if (!isNumber(value)) return [];
    const registered = REGISTRY.indicators[code];
    const ledger = entry.ledger ?? registered?.ledger ?? null;
    const category = ledger === null ? undefined : CATEGORY_OF_LEDGER.get(ledger);
    if (category === undefined) throw new Error(`${where} indicator ${code}: unknown ledger ${String(ledger)}`);
    const manifest = vintages.get(code);
    const sourceName = manifest?.source ?? null;
    const sourceCode = sourceName === null ? null : REGISTRY.sources[sourceName] ?? sourceName;
    const period = entry.period ?? manifest?.period ?? null;
    const input: KeyInput = {
      category,
      name: registered?.name ?? code,
      value: formatIndicatorValue(value, registered?.unit ?? null),
      trend: trendOf(value, code, sourceName, series),
      vintage: period === null ? sourceCode ?? code : formatVintage(sourceCode, period, manifest?.as_of ?? null, runDate),
    };
    return [{ input, order: [CATEGORIES.indexOf(category), REGISTRY_ORDER.get(code) ?? Infinity, code] as const }];
  });
  return inputs
    .sort((a, b) => a.order[0] - b.order[0] || a.order[1] - b.order[1] || a.order[2].localeCompare(b.order[2]))
    .map((entry) => entry.input);
}

/** The watch list in the backend's order. */
function shapeWatch(rows: WatchRow[], runDate: string): WatchItem[] {
  return [...rows]
    .sort((a, b) => a.position - b.position)
    .map((row) => ({ text: row.title, when: formatDue(row.due_date, runDate), due_date: row.due_date }));
}

/** A 0..100 outlook score as 0..1. @throws Error when it is outside 0 to 100. */
function horizonOf(raw: number | null, where: string): number | null {
  if (raw === null) return null;
  if (!isNumber(raw) || raw < 0 || raw > 100) throw new Error(`${where}: outlook score ${String(raw)} is outside 0 to 100`);
  return raw / 100;
}

/** The rows one country's Country Detail week is built from. */
export type CountryRows = {
  iso2: string;
  /** Every stored week, oldest first. */
  weeks: string[];
  roster: RosterRow[];
  /** This country's scores in every week up to the one asked for. */
  history: WeekScoreRow[];
  /** Every country's scores in the week shown (the last of `history`). */
  weekScores: WeekScoreRow[];
  /** World means (0..100) of (at least) every week in `history`. */
  worldMeans: WorldMeanRow[];
  row: CountryRow | null;
  articles: ArticleRow[];
  outlook: OutlookRow | null;
  watch: WatchRow[];
  repeat: RepeatRow | null;
  series: SeriesRow[];
};

/**
 * One week of the Country Detail page for one country.
 *
 * @param rows - The database rows (see `CountryRows`).
 * @returns The snapshot, or null when the country has no row in or before the week.
 */
export function shapeCountry(rows: CountryRows): CountrySnapshot | null {
  const history = [...rows.history].sort((a, b) => a.run_date.localeCompare(b.run_date));
  const latest = history[history.length - 1];
  if (latest === undefined) return null;
  const { iso2 } = rows;
  const runDate = latest.run_date;
  const where = `${iso2} ${runDate}`;
  const names = new Map(rows.roster.map((c) => [c.iso2, c.name]));
  const means = new Map(rows.worldMeans.map((m) => [m.run_date, m.mean / 100]));
  const meanOf = (week: string): number => {
    const mean = means.get(week);
    if (mean === undefined) throw new Error(`${iso2} ${week}: a snapshot but no world mean`);
    return mean;
  };

  const { prev } = weekWindow(rows.weeks, runDate);
  const prevRow = history.find((h) => h.run_date === prev);
  const score = scoreOf(latest.score_12m, where);
  const delta = prevRow === undefined ? null : (latest.score_12m - prevRow.score_12m) / 100;
  const level = byCategory((c) => levelOf(latest[LEDGER_COLUMN[c]], `${where} ${c}`));
  const prevLevel = byCategory((c) => (prevRow === undefined ? null : levelOf(prevRow[LEDGER_COLUMN[c]], `${iso2} ${prevRow.run_date} ${c}`)));
  const risk = history.map((h) => scoreOf(h.score_12m, `${iso2} ${h.run_date}`));
  const { ranges, range_default } = rangesFor(history.length);
  const ranked = rankRows(rows.weekScores.filter((r) => r.run_date === runDate), names);
  const rank = ranked.findIndex((r) => r.iso2 === iso2) + 1;
  if (rank === 0) throw new Error(`${where}: missing from the week's scores`);
  const worldMean = meanOf(runDate);

  const watch = shapeWatch(rows.watch, runDate);
  const keyInputs = shapeKeyInputs(rows.row, rows.series, runDate);
  const vintages = [...new Set(keyInputs.map((k) => k.vintage))].slice(0, PULSE_VINTAGES);
  const ledgers = rows.row?.ledgers ?? {};
  const newsScores = rows.row?.news_scores ?? {};
  const composition = byCategory((c): Composition => {
    const dataScore = ledgers[LEDGER_NAME[c]]?.data ?? null;
    const dataLevel = levelOf(dataScore, `${where} ${c} data`);
    const checklist = newsScores[LEDGER_NAME[c]];
    // Differencing the 0..100 scores before dividing keeps the delta free of float noise.
    const newsDelta = diff(latest[LEDGER_COLUMN[c]], dataScore);
    return {
      level: level[c],
      news_delta: newsDelta === null ? null : Math.round(newsDelta * 1e6) / 1e6 / 25,
      data_level: dataLevel,
      checklist_answered: checklist?.n_answered ?? null,
      checklist_total: checklist?.n_questions ?? null,
    };
  });
  const evidence = CATEGORIES.reduce(
    (sum, c) => ({
      passed: sum.passed + (composition[c].checklist_answered ?? 0),
      total: sum.total + (composition[c].checklist_total ?? 0),
    }),
    { passed: 0, total: 0 },
  );
  const outlook = rows.outlook;
  const horizonLow = horizonOf(outlook?.score_low ?? null, where);
  const horizonHigh = horizonOf(outlook?.score_high ?? null, where);

  return {
    run_date: runDate,
    weeks: history.map((h) => h.run_date),
    header: {
      title: TITLE,
      country: { iso2, name: nameOf(names, iso2) },
      coverage: { rated: ranked.length, total: rows.roster.length },
      model: mostCommon(ranked.map((r) => r.scoring_model)),
      repo_url: REPO_URL,
    },
    series: {
      risk,
      categories: byCategory((c) => history.map((h) => levelOf(h[LEDGER_COLUMN[c]], `${iso2} ${h.run_date} ${c}`))),
      world_mean: history.map((h) => meanOf(h.run_date)),
      ...extremes(risk, range_default === 'ALL' ? null : RANGE_WEEKS[range_default]),
    },
    readout: {
      score,
      delta_wk: delta,
      rank,
      rated: ranked.length,
      vs_world: score - worldMean,
      repeat_spread: isNumber(rows.repeat?.spread_12m) ? rows.repeat.spread_12m / 100 : null,
      category_delta_wk: byCategory((c) => diff(level[c], prevLevel[c])),
      category_level: level,
    },
    ranges,
    range_default,
    brief: {
      generated: 'GENERATED WEEKLY',
      current_state: { meta: formatWeekMeta(runDate, delta), bar_pct: latest.score_12m, text: summaryParagraph(rows.row?.bullet_summary ?? null) },
      headed: {
        meta: formatHorizonMeta(horizonLow, horizonHigh),
        bar_pct: isNumber(outlook?.confidence) ? Math.round(outlook.confidence * 1000) / 10 : null,
        text: outlook?.headed_text ?? null,
        horizon_low: horizonLow,
        horizon_high: horizonHigh,
      },
      watch_list: { meta: formatItemCount(watch.length), bar_pct: (watch.length * 100) / WATCH_LIST_SIZE, items: watch },
    },
    articles: shapeArticles(rows.articles, where),
    category_order: [...CATEGORIES],
    key_inputs: keyInputs,
    pulse: {
      state: pulseStateOf(score),
      state_bands: STATE_BANDS,
      composition,
      evidence,
      vintages: vintages.length === 0 ? null : vintages.join(' // '),
    },
  };
}

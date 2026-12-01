// app/lib/worldmap/shape.ts
// Pure functions turning database rows into the World Map's contract types (see DATA.md).

import type { AlertRow, CalendarRow, QuoteRow, RosterRow, WeekScoreRow, WorldDetailRow } from '../db';
import registryJson from '../indicators.json';
import marketsJson from '../markets.json';
import { LIVE_CHANNELS } from './channels';
import { formatAge, formatIndicatorValue, formatPeriod, formatUpdated, summaryParagraph } from './format';
import { bandOf, CATEGORIES, stateOf } from './tokens';
import type {
  Alert,
  AlertSeverity,
  AssetClass,
  CalendarEvent,
  Category,
  CategoryTrend,
  CountryDetail,
  CountrySummary,
  Gauge,
  Importance,
  MarketPrice,
  NewsItem,
  RankedCountry,
  RiskBand,
  WorldSnapshot,
} from './types';

/** The header's product title. */
export const TITLE = 'AI Country Risk';

/** The header's link to the source repository. */
export const REPO_URL = 'https://github.com/EliFebres/ai-country-risk';

/** Weeks in every sparkline. */
export const HISTORY_WEEKS = 16;

/** Rows in each of the highest / lowest lists. */
const LIST_SIZE = 7;

/** News cards per country. */
const NEWS_CARDS = 3;

/** One indicator of the backend's registry. */
export type RegistryIndicator = { label: string; name: string; unit: string | null; ledger: string; scored: boolean };

/** The backend's indicator registry: source short codes by full name, and indicators in registry order. */
export type Registry = { sources: Record<string, string>; indicators: Record<string, RegistryIndicator> };

/** The indicator registry exported from the backend. */
export const REGISTRY: Registry = registryJson;

/** The four gauges, one indicator per category. */
export const GAUGE_CODES: string[] = ['FP.CPI.TOTL.ZG', 'GOV_WGI_RL.EST', 'RSF.PRESS.SCORE', 'SE.XPD.TOTL.GD.ZS'];

/** The `risk_snapshot` column holding each category's ledger score. */
export const LEDGER_COLUMN: Record<Category, 'friction_score' | 'order_score' | 'information_score' | 'edge_score'> = {
  FRICTION: 'friction_score',
  ORDER: 'order_score',
  INFORMATION: 'information_score',
  EDGE: 'edge_score',
};

/** Each category's ledger name in the backend (`manifest.scoring.ledgers` keys, registry `ledger`). */
export const LEDGER_NAME: Record<Category, string> = {
  FRICTION: 'friction',
  ORDER: 'order',
  INFORMATION: 'information',
  EDGE: 'edge',
};

const isNumber = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value);

/**
 * A stored `score_12m` as a 0..1 score.
 *
 * @throws Error when it is not an integer from 0 to 100.
 */
export function scoreOf(raw: number, where: string): number {
  if (!Number.isInteger(raw) || raw < 0 || raw > 100) throw new Error(`${where}: score_12m ${String(raw)} is not an integer from 0 to 100`);
  return raw / 100;
}

/**
 * A ledger score (0..100) as a category level (0..4); null when it is missing.
 *
 * @throws Error when it is a number outside 0 to 100, or not a number at all.
 */
export function levelOf(raw: number | null | undefined, where: string): number | null {
  if (raw === null || raw === undefined) return null;
  if (!isNumber(raw) || raw < 0 || raw > 100) throw new Error(`${where}: ledger score ${String(raw)} is outside 0 to 100`);
  return raw / 25;
}

/** A record with one value per category, built by `fn`. */
export function byCategory<T>(fn: (category: Category) => T): Record<Category, T> {
  const out = {} as Record<Category, T>;
  for (const category of CATEGORIES) out[category] = fn(category);
  return out;
}

/** `a - b`, or null when either is missing. */
export const diff = (a: number | null, b: number | null): number | null => (a === null || b === null ? null : a - b);

/** The most common non-null value, or null when there is none (ties go to the first seen). */
export function mostCommon(values: (string | null)[]): string | null {
  const counts = new Map<string, number>();
  let best: string | null = null;
  for (const value of values) {
    if (value === null) continue;
    const count = (counts.get(value) ?? 0) + 1;
    counts.set(value, count);
    if (best === null || count > (counts.get(best) ?? 0)) best = value;
  }
  return best;
}

/** A country's name from the roster. @throws Error when the roster does not hold it. */
export function nameOf(names: Map<string, string>, iso2: string): string {
  const name = names.get(iso2);
  if (name === undefined) throw new Error(`country ${iso2} has a snapshot but no row in the country table`);
  return name;
}

/** One week's rows ranked by score, highest first, ties by country name. */
export function rankRows(rows: WeekScoreRow[], names: Map<string, string>): WeekScoreRow[] {
  return [...rows].sort((a, b) => b.score_12m - a.score_12m || nameOf(names, a.iso2).localeCompare(nameOf(names, b.iso2)));
}

/** The world mean (0..1) of one week's rows, or null when no country is rated. */
export function worldMeanOf(rows: WeekScoreRow[]): number | null {
  if (rows.length === 0) return null;
  for (const row of rows) scoreOf(row.score_12m, `${row.iso2} ${row.run_date}`);
  // Summing the stored integers before dividing keeps the mean free of float noise.
  return rows.reduce((sum, row) => sum + row.score_12m, 0) / rows.length / 100;
}

/** The mean level (0..4) of one category over one week's rows, or null when no row has it. */
function meanLevel(rows: WeekScoreRow[], category: Category): number | null {
  const scores = rows
    .map((row) => row[LEDGER_COLUMN[category]])
    .filter((raw, i): raw is number => levelOf(raw, `${rows[i].iso2} ${rows[i].run_date} ${category}`) !== null);
  return scores.length === 0 ? null : scores.reduce((a, b) => a + b, 0) / scores.length / 25;
}

/** Group score rows by week, then by country. */
export function byWeek(rows: WeekScoreRow[]): Map<string, Map<string, WeekScoreRow>> {
  const weeks = new Map<string, Map<string, WeekScoreRow>>();
  for (const row of rows) {
    const week = weeks.get(row.run_date) ?? new Map<string, WeekScoreRow>();
    week.set(row.iso2, row);
    weeks.set(row.run_date, week);
  }
  return weeks;
}

/** The weeks around one week: the 16 up to it, the one before and the one four before. */
export function weekWindow(weeks: string[], runDate: string): { last16: string[]; prev: string | null; prev4: string | null } {
  const index = weeks.indexOf(runDate);
  if (index < 0) throw new Error(`week ${runDate} is not one of the stored weeks`);
  return {
    last16: weeks.slice(Math.max(0, index - HISTORY_WEEKS + 1), index + 1),
    prev: weeks[index - 1] ?? null,
    prev4: weeks[index - 4] ?? null,
  };
}

const SEVERITIES: AlertSeverity[] = ['Critical', 'Caution', 'Watch'];

/** One alert row as the bottom bar shows it. @throws Error on an unknown severity or a missing title. */
function shapeAlert(row: AlertRow, now: Date): Alert {
  const severity = SEVERITIES.find((s) => s === row.severity);
  if (severity === undefined) throw new Error(`alert rank ${row.rank}: unknown severity ${String(row.severity)}`);
  if (row.title === null) throw new Error(`alert rank ${row.rank}: no title`);
  return {
    rank: row.rank,
    severity,
    topic: row.topic,
    iso2: row.iso2,
    source: row.source,
    age: formatAge(row.published_at, now),
    title: row.title,
    url: row.url,
    importance: row.importance,
    rationale: row.rationale,
  };
}

const IMPORTANCE: Record<string, Importance> = { h: 'high', m: 'medium', l: 'low' };

/** One calendar row as the timeline shows it. @throws Error on an unknown importance. */
function shapeEvent(row: CalendarRow): CalendarEvent {
  const importance = row.importance === null ? undefined : IMPORTANCE[row.importance];
  if (importance === undefined) throw new Error(`calendar event ${row.event}: unknown importance ${String(row.importance)}`);
  // The feed names nearly every country; the code is the stored fallback for one it does not.
  return { event_time: row.event_time, country: row.country_name ?? row.country_code, event: row.event, importance };
}

const ASSET_CLASSES: AssetClass[] = ['stocks', 'bonds', 'crypto', 'commodities'];

/** One asset of the backend's price list (markets.json). */
export type MarketAsset = { symbol: string; label: string; asset_class: string; is_yield: boolean; sort_order: number };

/**
 * The markets table: every listed asset with its latest quote, or nulls when it has none.
 *
 * @throws Error on an asset class the table does not know.
 */
export function shapeMarkets(quotes: QuoteRow[], assets: MarketAsset[] = marketsJson): MarketPrice[] {
  const bySymbol = new Map(quotes.map((quote) => [quote.symbol, quote]));
  return [...assets]
    .sort((a, b) => a.sort_order - b.sort_order)
    .map((asset) => {
      const assetClass = ASSET_CLASSES.find((c) => c === asset.asset_class);
      if (assetClass === undefined) throw new Error(`market ${asset.symbol}: unknown asset class ${asset.asset_class}`);
      const quote = bySymbol.get(asset.symbol);
      return {
        symbol: asset.symbol,
        label: asset.label,
        asset_class: assetClass,
        is_yield: asset.is_yield,
        px: quote?.px ?? null,
        chg: quote?.chg ?? null,
        q: quote?.q ?? null,
        ytd: quote?.ytd ?? null,
        sort_order: asset.sort_order,
      };
    });
}

/** The four gauges of one country. @throws Error on an indicator risk score outside 0 to 100. */
function shapeGauges(row: WorldDetailRow): Gauge[] {
  return GAUGE_CODES.map((code) => {
    const registered = REGISTRY.indicators[code];
    const entry = row.gauges?.[code];
    const score = entry?.score;
    if (isNumber(score) && (score < 0 || score > 100)) throw new Error(`${row.iso2} ${code}: indicator score ${score} is outside 0 to 100`);
    return {
      title: registered?.name ?? code,
      value: isNumber(entry?.value) ? formatIndicatorValue(entry.value, registered?.unit ?? null) : null,
      progress: isNumber(score) ? score / 100 : null,
      as_of: entry?.period === null || entry?.period === undefined ? null : formatPeriod(entry.period),
    };
  });
}

/** The first news cards of one country, by stored rank. */
function shapeNews(row: WorldDetailRow, now: Date): NewsItem[] {
  // A card needs a source, a title and a link; an entry missing one is not shown.
  return (row.top_articles ?? [])
    .flatMap((a) =>
      a.source !== null && a.title !== null && a.url !== null
        ? [{ rank: a.rank ?? Infinity, item: { source: a.source, title: a.title, url: a.url, image: a.image, age: formatAge(a.published_at, now) } }]
        : [],
    )
    .sort((a, b) => a.rank - b.rank)
    .slice(0, NEWS_CARDS)
    .map((entry) => entry.item);
}

/** The rows one World Map week is built from. */
export type WorldRows = {
  /** Every stored week, oldest first. */
  weeks: string[];
  /** The week shown; one of `weeks`. */
  runDate: string;
  roster: RosterRow[];
  /** Every country's scores in (at least) the 16 weeks up to `runDate`. */
  scores: WeekScoreRow[];
  /** Every rated country's sidebar fields in `runDate`. */
  details: WorldDetailRow[];
  alerts: AlertRow[];
  events: CalendarRow[];
};

/**
 * One week of the World Map page.
 *
 * @param rows - The database rows (see `WorldRows`).
 * @param markets - The current markets table.
 * @param now - The moment ages are measured from.
 */
export function shapeWorld(rows: WorldRows, markets: MarketPrice[], now: Date): WorldSnapshot {
  const { runDate } = rows;
  const names = new Map(rows.roster.map((c) => [c.iso2, c.name]));
  const weeks = byWeek(rows.scores);
  const window = weekWindow(rows.weeks, runDate);
  const rowsOf = (week: string | null): WeekScoreRow[] => (week === null ? [] : [...(weeks.get(week)?.values() ?? [])]);
  const current = rankRows(rowsOf(runDate), names);
  const prevWeek = window.prev === null ? undefined : weeks.get(window.prev);
  const mean = worldMeanOf(current);
  const detailRows = new Map(rows.details.map((d) => [d.iso2, d]));

  const countries: Record<string, CountrySummary> = {};
  const details: Record<string, CountryDetail> = {};
  current.forEach((row, index) => {
    const where = `${row.iso2} ${runDate}`;
    const score = scoreOf(row.score_12m, where);
    const prevRow = prevWeek?.get(row.iso2);
    const prevScore = prevRow === undefined ? null : scoreOf(prevRow.score_12m, `${row.iso2} ${prevRow.run_date}`);
    const delta = prevRow === undefined ? null : (row.score_12m - prevRow.score_12m) / 100;
    const name = nameOf(names, row.iso2);
    countries[row.iso2] = { name, score, prev_score: prevScore, delta, rank: index + 1, band: bandOf(score) };

    const detail = detailRows.get(row.iso2);
    if (detail === undefined) throw new Error(`${where}: scores but no sidebar row`);
    const categories = byCategory((c) => levelOf(row[LEDGER_COLUMN[c]], `${where} ${c}`));
    details[row.iso2] = {
      iso2: row.iso2,
      name,
      state: stateOf(score),
      updated: formatUpdated(detail.created_at, now),
      score,
      delta,
      // The mean is null only when no country is rated, which cannot happen inside this loop.
      world_mean: mean ?? score,
      history_16w: window.last16.flatMap((week) => {
        const past = weeks.get(week)?.get(row.iso2);
        return past === undefined ? [] : [scoreOf(past.score_12m, `${row.iso2} ${week}`)];
      }),
      categories,
      gauges: shapeGauges(detail),
      ai_summary: summaryParagraph(detail.bullet_summary),
      news: shapeNews(detail, now),
    };
  });

  const meanOf = (week: string | null): number | null => worldMeanOf(rowsOf(week));
  const bands: Record<RiskBand, number> = { low: 0, elev: 0, high: 0 };
  for (const country of Object.values(countries)) bands[country.band] += 1;
  const prev4Rows = rowsOf(window.prev4);
  const category_trends = byCategory((c): CategoryTrend => {
    const level = meanLevel(current, c);
    return { mean_level: level, move_4w: window.prev4 === null ? null : diff(level, meanLevel(prev4Rows, c)) };
  });
  const ranked = (row: WeekScoreRow): RankedCountry => ({ iso2: row.iso2, name: countries[row.iso2].name, score: countries[row.iso2].score });

  return {
    run_date: runDate,
    weeks: rows.weeks,
    header: {
      title: TITLE,
      coverage: { rated: current.length, total: rows.roster.length },
      model: mostCommon(current.map((row) => row.scoring_model)),
      repo_url: REPO_URL,
    },
    selected: current[0]?.iso2 ?? null,
    countries,
    details,
    world: {
      mean,
      delta: diff(mean, meanOf(window.prev)),
      delta_4w: diff(mean, meanOf(window.prev4)),
      series_16w: window.last16.map(meanOf).filter((m): m is number => m !== null),
      bands,
      category_trends,
      highest: current.slice(0, LIST_SIZE).map(ranked),
      lowest: current.slice(-LIST_SIZE).reverse().map(ranked),
    },
    bottom: {
      live_news: { live: true, channels: LIVE_CHANNELS },
      alerts: [...rows.alerts].sort((a, b) => a.rank - b.rank).map((row) => shapeAlert(row, now)),
      events: rows.events.map(shapeEvent),
      markets,
    },
  };
}

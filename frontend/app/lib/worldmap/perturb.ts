// app/lib/worldmap/perturb.ts
//
// Deterministic sample variation, so the update animations have something to show in the design
// phase. Earlier weeks are the latest week with seeded score moves; countries other than the
// sample's selected one get a plausible detail derived from their score. Nothing here survives
// wire-up: the API returns real weeks and real details.

import { bandOf, stateOf, CATEGORIES } from './tokens';
import type {
  Category,
  CountryDetail,
  CountrySummary,
  Gauge,
  RankedCountry,
  RiskBand,
  WorldSnapshot,
} from './types';

/** Largest score move a perturbed week applies to a country. */
const MAX_SCORE_MOVE = 0.08;
/** Largest week-over-week move inside a generated history. */
const MAX_HISTORY_STEP = 0.03;
/** Largest move of a category's mean level between weeks. */
const MAX_LEVEL_MOVE = 0.3;
/** Largest move of a market's daily change between weeks, in percentage points. */
const MAX_MARKET_MOVE = 1.2;
/** Largest move of an alert's importance score between weeks. */
const MAX_IMPORTANCE_MOVE = 0.08;
/** Largest move of a bond yield's daily change between weeks, in points. */
const MAX_YIELD_MOVE = 0.06;
/** Rows in each of the highest / lowest lists. */
const LIST_SIZE = 7;
/** Points in every sparkline. */
const HISTORY_WEEKS = 16;
/** Category levels run 0..4. */
const MAX_LEVEL = 4;

const round2 = (x: number): number => Math.round(x * 100) / 100;
const round1 = (x: number): number => Math.round(x * 10) / 10;
const clamp = (x: number, lo: number, hi: number): number => Math.max(lo, Math.min(hi, x));

/** Hash a string to a 32-bit seed (FNV-1a). */
function hash(text: string): number {
  let h = 2166136261;
  for (let i = 0; i < text.length; i++) {
    h ^= text.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

/**
 * A seeded random number generator (mulberry32).
 *
 * @param seed - Any string; the same string always yields the same sequence.
 * @returns A function returning the next number in `[0, 1)`.
 */
export function seededRandom(seed: string): () => number {
  let a = hash(seed);
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** A seeded number in `[-max, max]`. */
const spread = (random: () => number, max: number): number => (random() * 2 - 1) * max;

/** A country's score in a perturbed week: the latest score moved by a seeded amount. */
function perturbedScore(latest: WorldSnapshot, iso2: string, weekIndex: number): number {
  // The sample's selected country follows its own published history, so its sparkline stays true.
  if (iso2 === latest.selected_detail.iso2) return latest.selected_detail.history_16w[weekIndex];
  const move = spread(seededRandom(`score:${iso2}:${weekIndex}`), MAX_SCORE_MOVE);
  return round2(clamp(latest.countries[iso2].score + move, 0.02, 0.98));
}

/** The last `HISTORY_WEEKS` points of a series as seen from `weekIndex`, padded at the front. */
function shiftSeries(series: number[], weekIndex: number, seed: string): number[] {
  const seen = series.slice(0, weekIndex + 1);
  const random = seededRandom(seed);
  while (seen.length < HISTORY_WEEKS) {
    seen.unshift(round2(clamp(seen[0] + spread(random, MAX_HISTORY_STEP), 0.02, 0.98)));
  }
  return seen;
}

/** Rank countries from the highest score down and return the ordered ISO2 codes. */
function rankOrder(scores: Record<string, number>): string[] {
  return Object.keys(scores).sort((a, b) => scores[b] - scores[a] || a.localeCompare(b));
}

/**
 * The page's data for an earlier week: the latest week with seeded score moves; bands, ranks,
 * deltas, the highest / lowest lists, band counts and the sparklines follow.
 *
 * @param latest - The newest week (sample/world.json).
 * @param weekIndex - Index into `latest.weeks`, oldest first.
 */
export function perturbSnapshot(latest: WorldSnapshot, weekIndex: number): WorldSnapshot {
  const isoCodes = Object.keys(latest.countries);
  const scores: Record<string, number> = {};
  const previous: Record<string, number> = {};
  for (const iso2 of isoCodes) {
    scores[iso2] = perturbedScore(latest, iso2, weekIndex);
    previous[iso2] =
      weekIndex > 0
        ? perturbedScore(latest, iso2, weekIndex - 1)
        : round2(clamp(scores[iso2] + spread(seededRandom(`prev:${iso2}`), 0.02), 0.02, 0.98));
  }

  const order = rankOrder(scores);
  const countries: Record<string, CountrySummary> = {};
  const bands: Record<RiskBand, number> = { low: 0, elev: 0, high: 0 };
  order.forEach((iso2, index) => {
    const band = bandOf(scores[iso2]);
    bands[band] += 1;
    countries[iso2] = {
      name: latest.countries[iso2].name,
      score: scores[iso2],
      prev_score: previous[iso2],
      delta: round2(scores[iso2] - previous[iso2]),
      rank: index + 1,
      band,
    };
  });

  const ranked = (iso2: string): RankedCountry => ({
    iso2,
    name: countries[iso2].name,
    score: countries[iso2].score,
  });
  const mean = round2(isoCodes.reduce((sum, iso2) => sum + scores[iso2], 0) / isoCodes.length);
  const series = shiftSeries(latest.world.series_16w, weekIndex, 'world-series');
  const previousMean = series[series.length - 2];
  series[series.length - 1] = mean;

  const random = seededRandom(`week:${weekIndex}`);
  const category_trends = {} as WorldSnapshot['world']['category_trends'];
  for (const category of CATEGORIES) {
    const base = latest.world.category_trends[category];
    category_trends[category] = {
      mean_level: round1(clamp(base.mean_level + spread(random, MAX_LEVEL_MOVE), 0.2, 3.8)),
      move_4w: round1(base.move_4w + spread(random, 0.2)),
    };
  }

  // Nudge each alert's importance, re-rank by it (as the backend ranker does) and re-number,
  // so the list visibly re-orders while each article keeps its own severity.
  const alerts = latest.bottom.alerts
    .map((alert) => ({ ...alert, importance: round2(clamp(alert.importance + spread(random, MAX_IMPORTANCE_MOVE), 0, 1)) }))
    .sort((a, b) => b.importance - a.importance)
    .map((alert, index) => ({ ...alert, rank: index + 1 }));
  const markets = latest.bottom.markets.map((market) => ({
    ...market,
    chg:
      market.chg === null
        ? null
        : round2(market.chg + spread(random, market.is_yield ? MAX_YIELD_MOVE : MAX_MARKET_MOVE)),
  }));

  const snapshot: WorldSnapshot = {
    ...latest,
    run_date: latest.weeks[weekIndex],
    countries,
    world: {
      mean,
      delta: round2(mean - previousMean),
      delta_4w: round2(mean - series[series.length - 5]),
      series_16w: series,
      bands,
      category_trends,
      highest: order.slice(0, LIST_SIZE).map(ranked),
      lowest: order.slice(-LIST_SIZE).reverse().map(ranked),
    },
    bottom: { ...latest.bottom, alerts, markets },
  };
  snapshot.selected_detail = {
    ...latest.selected_detail,
    score: countries[latest.selected].score,
    delta: countries[latest.selected].delta,
    world_mean: mean,
    state: stateOf(countries[latest.selected].score),
    history_16w: shiftSeries(latest.selected_detail.history_16w, weekIndex, 'selected-history'),
  };
  return snapshot;
}

/** A seeded 16-week history that ends at `score`. */
function historyEndingAt(score: number, seed: string): number[] {
  const random = seededRandom(seed);
  const history = [score];
  while (history.length < HISTORY_WEEKS) {
    history.unshift(round2(clamp(history[0] + spread(random, MAX_HISTORY_STEP), 0.02, 0.98)));
  }
  return history;
}

/** The four sample gauges with seeded values. */
function gaugesFor(seed: string): Gauge[] {
  const random = seededRandom(seed);
  const progress = (): number => round2(0.15 + random() * 0.7);
  const ruleOfLaw = progress();
  const inflation = progress();
  const interest = progress();
  const growth = progress();
  const signed = (x: number, digits: number): string => `${x >= 0 ? '+' : ''}${x.toFixed(digits)}`;
  return [
    { title: 'Rule of law', value: signed(ruleOfLaw * 2 - 1, 2), progress: ruleOfLaw, as_of: 'WGI 2025' },
    { title: 'Inflation', value: `${(inflation * 20).toFixed(1)}%`, progress: inflation, as_of: 'SEP 2026' },
    { title: 'Interest burden', value: `${(interest * 25).toFixed(1)}%`, progress: interest, as_of: 'FY2025' },
    { title: 'GDP per capita', value: `${signed(growth * 6 - 1.5, 1)}%`, progress: growth, as_of: 'Q2 2026' },
  ];
}

const BAND_WORD: Record<RiskBand, string> = { low: 'low', elev: 'elevated', high: 'high' };

/** The templated AI summary of a derived detail. */
function summaryFor(detail: Omit<CountryDetail, 'ai_summary'>): string {
  const lead = CATEGORIES.reduce((top, c) => (detail.categories[c] > detail.categories[top] ? c : top));
  const leadName = lead.charAt(0) + lead.slice(1).toLowerCase();
  const trend = detail.delta > 0 ? 'rose' : detail.delta < 0 ? 'eased' : 'held steady';
  const low = clamp(detail.score - 0.03, 0, 1).toFixed(2);
  const high = clamp(detail.score + 0.03, 0, 1).toFixed(2);
  return (
    `Risk in ${detail.name} is ${BAND_WORD[bandOf(detail.score)]} at ${detail.score.toFixed(2)} and ${trend} ` +
    `this week, led by ${leadName}. The state reads as ${detail.state}. The model expects ` +
    `${low} to ${high} over the next four weeks, moving first with ${leadName}.`
  );
}

/**
 * A plausible left-sidebar detail for a country the sample has no detail for, derived from its
 * score: a seeded history ending at the score, seeded category levels and gauges, a templated
 * AI summary, and the sample's three news cards.
 *
 * @param snapshot - The week being shown.
 * @param iso2 - Country code; unknown codes fall back to the snapshot's own detail.
 * @param weekIndex - Index into `weeks`, part of the seed so weeks differ.
 */
export function deriveDetail(snapshot: WorldSnapshot, iso2: string, weekIndex: number): CountryDetail {
  const country = snapshot.countries[iso2];
  if (!country) return snapshot.selected_detail;
  const random = seededRandom(`levels:${iso2}`);
  const categories = {} as Record<Category, number>;
  for (const category of CATEGORIES) {
    categories[category] = round1(clamp(country.score * MAX_LEVEL + spread(random, 1.2), 0.2, 3.9));
  }
  const detail = {
    iso2,
    name: country.name,
    state: stateOf(country.score),
    updated: snapshot.selected_detail.updated,
    score: country.score,
    delta: country.delta,
    world_mean: snapshot.world.mean,
    history_16w: historyEndingAt(country.score, `history:${iso2}:${weekIndex}`),
    categories,
    gauges: gaugesFor(`gauges:${iso2}`),
    news: snapshot.selected_detail.news,
  };
  return { ...detail, ai_summary: summaryFor(detail) };
}

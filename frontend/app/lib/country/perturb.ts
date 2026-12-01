// app/lib/country/perturb.ts
//
// Deterministic sample variation for the Country Detail page, so the update animations have
// something to show in the design phase. An earlier week is the latest snapshot cut off at that
// week (the history is real, so the chart stays true) with everything that describes "this
// week" recomputed or nudged by a seeded amount. Nothing here survives wire-up.

import { bandOf, CATEGORIES } from '../worldmap/tokens';
import { seededRandom } from '../worldmap/perturb';
import type { Category } from '../worldmap/types';
import { displayDateBefore } from './format';
import type { Composition, CountrySnapshot, KeyInput, PulseState, Trend } from './types';

/** Weeks in the default range, whose extremes `series.max_index` and `min_index` name. */
const DEFAULT_RANGE_WEEKS = 16;
/** Half-width of the four-week view around the score. */
const HORIZON = 0.03;
/** Largest relative move of a key input between weeks. */
const MAX_INPUT_MOVE = 0.06;
/** News deltas the sample draws from. */
const NEWS_DELTAS = [-0.2, -0.1, 0, 0.1, 0.2, 0.3];
/** Largest move of an article's impact between weeks. */
const MAX_IMPACT_MOVE = 0.01;

const TRENDS: Trend[] = ['up', 'down', 'flat'];
const BAND_WORD = { low: 'low', elev: 'elevated', high: 'high' } as const;

const round = (x: number, digits: number): number => Number(x.toFixed(digits));
const clamp = (x: number, lo: number, hi: number): number => Math.max(lo, Math.min(hi, x));
const signed = (x: number, digits: number): string => `${x >= 0 ? '+' : '-'}${Math.abs(x).toFixed(digits)}`;

/** The Risk Pulse state of a score: low `< 0.40`, medium `0.40 to 0.70`, high `> 0.70`. */
export function pulseStateOf(score: number): PulseState {
  if (score > 0.7) return 'high';
  if (score >= 0.4) return 'medium';
  return 'low';
}

/**
 * The brief's two paragraphs and metas with a country's own numbers in them: the sample's texts
 * with the band, the score and the four-week range replaced.
 *
 * @param brief - The sample's brief.
 * @param score - The country's score this week.
 * @param delta - Its weekly change.
 * @param week - The week's number among the picker's weeks (1 is the oldest).
 */
export function briefFor(brief: CountrySnapshot['brief'], score: number, delta: number, week: number): CountrySnapshot['brief'] {
  const low = clamp(round(score - HORIZON, 2), 0, 1);
  const high = clamp(round(score + HORIZON, 2), 0, 1);
  return {
    ...brief,
    current_state: {
      ...brief.current_state,
      meta: `WK ${week} // ${signed(delta, 2)}`,
      text: brief.current_state.text.replace(/in the \w+ band at \d\.\d\d/, `in the ${BAND_WORD[bandOf(score)]} band at ${score.toFixed(2)}`),
    },
    headed: {
      ...brief.headed,
      meta: `4 WK VIEW // ${low.toFixed(2)} - ${high.toFixed(2)}`,
      horizon_low: low,
      horizon_high: high,
      text: brief.headed.text.replace(/between \d\.\d\d and \d\.\d\d/, `between ${low.toFixed(2)} and ${high.toFixed(2)}`),
    },
  };
}

/** The composition of each category at its level, with seeded news deltas. */
export function compositionFor(
  base: Record<Category, Composition>,
  levels: Record<Category, number>,
  seed: string,
): Record<Category, Composition> {
  const random = seededRandom(seed);
  const out = {} as Record<Category, Composition>;
  for (const category of CATEGORIES) {
    const level = levels[category];
    const news = NEWS_DELTAS[Math.floor(random() * NEWS_DELTAS.length)];
    const data = clamp(round(level - news, 1), 0, 4);
    out[category] = { ...base[category], level, data_level: data, news_delta: round(level - data, 1) };
  }
  return out;
}

/** The key inputs with seeded values (each keeps its format) and trends. */
export function keyInputsFor(inputs: KeyInput[], seed: string): KeyInput[] {
  const random = seededRandom(seed);
  return inputs.map((input) => {
    const match = input.value.match(/^(-?\d+(?:\.(\d+))?)(.*)$/);
    const trend = TRENDS[Math.floor(random() * TRENDS.length)];
    if (!match) return { ...input, trend };
    const decimals = match[2]?.length ?? 0;
    const moved = Number(match[1]) * (1 + (random() * 2 - 1) * MAX_INPUT_MOVE);
    return { ...input, trend, value: `${moved.toFixed(decimals)}${match[3]}` };
  });
}

/** Indexes of the highest and lowest risk before the latest week, within the default range. */
export function extremes(risk: number[]): { max_index: number; min_index: number } {
  const last = risk.length - 1;
  let max = Math.max(0, last - DEFAULT_RANGE_WEEKS + 1);
  let min = max;
  for (let i = max; i < last; i++) {
    if (risk[i] >= risk[max]) max = i;
    if (risk[i] < risk[min]) min = i;
  }
  return { max_index: max, min_index: min };
}

/** What only the caller knows about the week: the country's place in the world that week. */
export type WeekContext = {
  rank: number;
  /** The week's number among the picker's weeks (1 is the oldest). */
  week: number;
};

/**
 * The page's data for an earlier week: the history cut off at that week, the readout, brief
 * metas, composition and Risk Pulse state recomputed from it, and the key inputs and the feed
 * nudged by seeded amounts so every element visibly updates.
 *
 * @param latest - The country's newest snapshot, with its full history.
 * @param weekIndex - Index into `latest.weeks`, oldest first.
 * @param context - The country's rank that week and the week's number.
 */
export function perturbCountry(latest: CountrySnapshot, weekIndex: number, context: WeekContext): CountrySnapshot {
  const iso2 = latest.header.country.iso2;
  const seed = `${iso2}:${weekIndex}`;
  const cut = <T>(series: T[]): T[] => series.slice(0, weekIndex + 1);
  const risk = cut(latest.series.risk);
  const world = cut(latest.series.world_mean);
  const categories = {} as Record<Category, number[]>;
  const level = {} as Record<Category, number>;
  const levelDelta = {} as Record<Category, number>;
  for (const category of CATEGORIES) {
    const series = cut(latest.series.categories[category]);
    categories[category] = series;
    level[category] = series[weekIndex];
    levelDelta[category] = round(series[weekIndex] - (series[weekIndex - 1] ?? series[weekIndex]), 1);
  }
  const score = risk[weekIndex];
  const delta = round(score - (risk[weekIndex - 1] ?? score), 2);
  const runDate = latest.weeks[weekIndex];
  const random = seededRandom(`week:${seed}`);

  // The feed of that week: the same articles in another order, dated back from that week's
  // Monday, with nudged impacts. The week is part of each URL so the rows are new rows.
  const shift = (latest.weeks.length - 1 - weekIndex) % latest.articles.length;
  const articles = latest.articles.map((_, index) => {
    const article = latest.articles[(index + shift) % latest.articles.length];
    const impact = round(article.impact + (random() * 2 - 1) * MAX_IMPACT_MOVE, 2);
    return {
      ...article,
      date: displayDateBefore(runDate, index),
      impact: impact === 0 ? article.impact : impact,
      url: `${article.url}?week=${runDate}`,
    };
  });

  return {
    ...latest,
    run_date: runDate,
    weeks: cut(latest.weeks),
    series: { risk, categories, world_mean: world, ...extremes(risk) },
    readout: {
      ...latest.readout,
      score,
      delta_wk: delta,
      rank: context.rank,
      vs_world: round(score - world[weekIndex], 2),
      repeat_spread: round(0.02 + random() * 0.04, 2),
      category_delta_wk: levelDelta,
      category_level: level,
    },
    brief: briefFor(latest.brief, score, delta, context.week),
    articles,
    key_inputs: keyInputsFor(latest.key_inputs, `inputs:${seed}`),
    pulse: {
      ...latest.pulse,
      state: pulseStateOf(score),
      composition: compositionFor(latest.pulse.composition, level, `composition:${seed}`),
      evidence: { ...latest.pulse.evidence, passed: Math.round(latest.pulse.evidence.total * (0.5 + random() * 0.4)) },
    },
  };
}

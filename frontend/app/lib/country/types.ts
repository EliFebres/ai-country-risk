// app/lib/country/types.ts
//
// The data contract of the Country Detail page. It mirrors sample/country.json field by field;
// at wire-up the API returns this same shape and nothing above lib/country/data.ts changes.

import type { Category } from '../worldmap/types';

/** A range button of the chart. Ranges are week counts (see `RANGE_WEEKS` in useChartScale). */
export type RangeKey = '3M' | '6M' | '1Y' | 'ALL';

/** The Risk Pulse state as the data names it: low is calm, medium is active, high is chaotic. */
export type PulseState = 'low' | 'medium' | 'high';

/** One written section of the model brief. */
export type BriefSection = {
  /** The code at the right of the section header (`WK 16 // +0.01`). */
  meta: string;
  /** Width of the section header's bar, in percent. */
  bar_pct: number;
  /** The paragraph. */
  text: string;
};

/** One row of the watch list. */
export type WatchItem = {
  text: string;
  /** How the due date is written (`THIS WK`, `OCT 24`). */
  when: string;
  /** ISO date the item is due. */
  due_date: string;
};

/** One article of the feed and the categories it touched. */
export type Article = {
  /** Display date without a year (`OCT 19`). */
  date: string;
  source: string;
  title: string;
  /** The article's effect on the risk score; positive raises risk. */
  impact: number;
  categories: Category[];
  url: string;
};

/** Direction of a key input since its previous vintage. */
export type Trend = 'up' | 'down' | 'flat';

/** One data input behind a category level. */
export type KeyInput = {
  category: Category;
  name: string;
  /** Already formatted (`7.8%`, `-0.4`, `61`). */
  value: string;
  trend: Trend;
  /** Source and age of the figure (`CPI 12D`). */
  vintage: string;
};

/** How a category's level is made: the data half, the news delta, and the checklist behind it. */
export type Composition = {
  /** The final level, 0 to 4. */
  level: number;
  /** What the news moved it by. */
  news_delta: number;
  /** The level from data alone. */
  data_level: number;
  checklist_answered: number;
  checklist_total: number;
};

/** One week of the Country Detail page for one country: everything the page shows, nothing it computes itself. */
export type CountrySnapshot = {
  /** ISO date of the week shown (the last entry of `weeks`). */
  run_date: string;
  /** Every week of history, ISO Mondays, oldest first. */
  weeks: string[];
  header: {
    title: string;
    country: { iso2: string; name: string };
    coverage: { rated: number; total: number };
    model: string;
    repo_url: string;
  };
  /** One value per entry of `weeks`, oldest first. */
  series: {
    /** Risk score, 0 to 1. */
    risk: number[];
    /** Category levels, 0 to 4. */
    categories: Record<Category, number[]>;
    /** World mean risk, 0 to 1. */
    world_mean: number[];
    /** Index of the highest risk before the latest week, within the default range. */
    max_index: number;
    /** Index of the lowest risk before the latest week, within the default range. */
    min_index: number;
  };
  readout: {
    score: number;
    delta_wk: number;
    rank: number;
    rated: number;
    vs_world: number;
    repeat_spread: number;
    category_delta_wk: Record<Category, number>;
    category_level: Record<Category, number>;
  };
  ranges: RangeKey[];
  range_default: RangeKey;
  brief: {
    generated: string;
    current_state: BriefSection;
    headed: BriefSection & { horizon_low: number; horizon_high: number };
    watch_list: { meta: string; bar_pct: number; items: WatchItem[] };
  };
  articles: Article[];
  category_order: Category[];
  key_inputs: KeyInput[];
  pulse: {
    state: PulseState;
    state_bands: Record<PulseState, string>;
    composition: Record<Category, Composition>;
    evidence: { passed: number; total: number };
    vintages: string;
  };
};

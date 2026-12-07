// The data contract of the Country Detail page; `null` is a value the database does not hold (shown as a dash).

import type { Category, Conflict } from '../worldmap/types';

/** A range button of the chart; each stands for a number of weeks. */
export type RangeKey = '3M' | '6M' | '1Y' | 'ALL';

/** Weeks each range shows; ALL shows the whole history. */
export const RANGE_WEEKS: Record<RangeKey, number | null> = { '3M': 16, '6M': 28, '1Y': 52, ALL: null };

/** A range button and whether the history is long enough for it. */
export type RangeOption = { key: RangeKey; enabled: boolean };

/** The Risk Pulse state as the data names it: low is calm, medium is active, high is chaotic. */
export type PulseState = 'low' | 'medium' | 'high';

/** One written section of the model brief. */
type BriefSection = {
  /** The code at the right of the section header (`WK 49 // +0.01`). */
  meta: string;
  /** The paragraph. */
  text: string | null;
};

/** One row of the watch list. */
export type WatchItem = {
  text: string;
  /** How the due date is written (`THIS WK`, `DEC 10`). */
  when: string | null;
  /** ISO date the item is due. */
  due_date: string | null;
};

/** One article of the feed and the categories it touched. */
export type Article = {
  /** Display date without a year (`NOV 26`). */
  date: string | null;
  source: string | null;
  title: string;
  /** The article's weight in the score: the levels of the questions that cited it, divided by 100. */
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
  /** Already formatted (`29.7%`, `-0.53`, `476`). */
  value: string;
  trend: Trend;
  /** Source and age of the figure (`WGI 2025`, `IMF 16D`). */
  vintage: string;
};

/** How a category's level is made: the data half, the news delta, and the checklist behind it. */
export type Composition = {
  /** The final level, 0 to 4. */
  level: number | null;
  /** What the news moved it by. */
  news_delta: number | null;
  /** The level from data alone. */
  data_level: number | null;
  checklist_answered: number | null;
  checklist_total: number | null;
};

/** One week of the Country Detail page for one country: everything the page shows, nothing it computes itself. */
/** The countries the header's arrows lead to from one country: ISO2 codes. */
export type CountryNeighbours = { prev: string; next: string };

export type CountrySnapshot = {
  /** ISO date of the week shown (the last entry of `weeks`). */
  run_date: string;
  /** The country's weeks up to the one shown, ISO dates, oldest first. */
  weeks: string[];
  header: {
    title: string;
    country: { iso2: string; name: string };
    coverage: { rated: number; total: number };
    model: string | null;
    repo_url: string;
  };
  /** One value per entry of `weeks`, oldest first. */
  series: {
    /** Risk score, 0 to 1. */
    risk: number[];
    /** Category levels, 0 to 4. */
    categories: Record<Category, (number | null)[]>;
    /** World mean risk, 0 to 1. */
    world_mean: number[];
    /** Index of the highest risk before the latest week, within the default range. */
    max_index: number | null;
    /** Index of the lowest risk before the latest week, within the default range. */
    min_index: number | null;
  };
  readout: {
    score: number;
    delta_wk: number | null;
    rank: number;
    rated: number;
    vs_world: number;
    /** The week's news says foreign investors are barred. A badge: it does not change the score. */
    uninvestable: boolean;
    /** The conflict inside `score`, or null. */
    conflict: Conflict | null;
    repeat_spread: number | null;
    category_delta_wk: Record<Category, number | null>;
    category_level: Record<Category, number | null>;
  };
  ranges: RangeOption[];
  range_default: RangeKey;
  brief: {
    generated: string;
    current_state: BriefSection;
    headed: BriefSection & { horizon_low: number | null; horizon_high: number | null };
    watch_list: { meta: string; items: WatchItem[] };
  };
  articles: Article[];
  category_order: Category[];
  key_inputs: KeyInput[];
  pulse: {
    state: PulseState;
    state_bands: Record<PulseState, string>;
    composition: Record<Category, Composition>;
    /** The conflict added on top of the categories, or null when the week's news read none. */
    conflict: Conflict | null;
    evidence: { passed: number; total: number };
    vintages: string | null;
  };
};

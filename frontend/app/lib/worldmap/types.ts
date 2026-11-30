// app/lib/worldmap/types.ts
//
// The data contract of the World Map page. It mirrors sample/world.json field by field.
// At wire-up the API returns these same shapes, so nothing above data.ts changes.

/** Marker and list color band of a score: low `< 0.50`, elev `0.50 to 0.70`, high `> 0.70`. */
export type RiskBand = 'low' | 'elev' | 'high';

/** Risk state of a score: calm `< 0.40`, active `0.40 to 0.70`, chaotic `> 0.70`. */
export type RiskState = 'calm' | 'active' | 'chaotic';

/** The four risk categories, in display order. */
export type Category = 'FRICTION' | 'ORDER' | 'INFORMATION' | 'EDGE';

/** One country as the map and the lists need it. */
export type CountrySummary = {
  name: string;
  score: number;
  prev_score: number;
  delta: number;
  /** 1 is the highest risk. */
  rank: number;
  band: RiskBand;
};

/** One ring gauge in the economic indicators row. */
export type Gauge = {
  title: string;
  /** Preformatted display value, for example `7.8%`. */
  value: string;
  /** 0..1 share of the ring that is filled. */
  progress: number;
  as_of: string;
};

/** One news card in the left sidebar. */
export type NewsItem = {
  source: string;
  title: string;
  age: string;
  url: string;
  image: string | null;
};

/** Everything the left sidebar shows about the selected country. */
export type CountryDetail = {
  iso2: string;
  name: string;
  state: RiskState;
  /** Preformatted, for example `UPDATED 2D AGO`. */
  updated: string;
  score: number;
  delta: number;
  world_mean: number;
  /** 16 weekly scores, oldest first. */
  history_16w: number[];
  categories: Record<Category, number>;
  gauges: Gauge[];
  ai_summary: string;
  news: NewsItem[];
};

/** A row of the highest / lowest lists. */
export type RankedCountry = { iso2: string; name: string; score: number };

/** Mean level (0..4) of one category across the world and its 4-week move. */
export type CategoryTrend = { mean_level: number; move_4w: number };

/** Everything the right sidebar shows about the world. */
export type WorldOverview = {
  mean: number;
  delta: number;
  delta_4w: number;
  /** 16 weekly world means, oldest first. */
  series_16w: number[];
  bands: Record<RiskBand, number>;
  category_trends: Record<Category, CategoryTrend>;
  highest: RankedCountry[];
  lowest: RankedCountry[];
};

/** Severity of an AI alert, most severe first. */
export type AlertSeverity = 'Critical' | 'Caution' | 'Watch';

/** One AI alert row. */
export type Alert = {
  /** 1 is the most important to the global economy this week. */
  rank: number;
  severity: AlertSeverity;
  topic: string;
  iso2: string;
  source: string;
  age: string;
  title: string;
  url: string;
  /** Importance to the global economy, 0..1 (the AI ranker's score; `news_alert.importance`). */
  importance: number;
  /** The ranker's one-line reason for the rank (`news_alert.rationale`). */
  rationale: string;
};

/** Importance of a calendar event. */
export type Importance = 'high' | 'medium' | 'low';

/**
 * One economic calendar event. Mirrors `EconCalendarEvent` in lib/risk-server.ts (whose
 * importance is FMP's h / m / l); the page shows the time in the visitor's own time zone.
 */
export type CalendarEvent = {
  /** When it happens, ISO 8601 UTC. */
  event_time: string;
  /** Display country name, for example "United States" or "Euro Area". */
  country: string;
  event: string;
  importance: Importance;
};

/**
 * One asset row of the markets table (stocks, bonds, crypto, commodities). Mirrors `MarketPrice`
 * in lib/risk-server.ts, read from the `market_price` table.
 */
export type MarketPrice = {
  /** Stable id, for example `SP500`. */
  symbol: string;
  /** Display name, for example `S&P 500` or `US 10Y`. */
  label: string;
  asset_class: AssetClass;
  /** Bonds: the price is a yield in percent and the changes are point differences. */
  is_yield: boolean;
  /** Last price (or yield). Null when the feed has none yet. */
  px: number | null;
  /** Change over one day, in percent (points for yields). */
  chg: number | null;
  /** Change since the quarter started. */
  q: number | null;
  /** Change since the year started. */
  ytd: number | null;
  /** Position within its asset class. */
  sort_order: number;
};

/** The markets table's asset classes. */
export type AssetClass = 'stocks' | 'bonds' | 'crypto' | 'commodities';

/**
 * One live news channel for the stream player. Mirrors `Channel` in lib/terminal-seed.ts, read
 * from the `live_tv_channel` table (so a dead stream can be re-pointed without a deploy).
 */
export type LiveChannel = {
  key: string;
  /** Display name, for example "Bloomberg". */
  label: string;
  /** The YouTube channel id; the player embeds that channel's current live stream. */
  id: string;
};

/** The four columns of the bottom bar. */
export type BottomBarData = {
  live_news: { live: boolean; channels: LiveChannel[] };
  alerts: Alert[];
  events: CalendarEvent[];
  markets: MarketPrice[];
};

/** One week of the World Map page: everything the page shows, nothing it computes itself. */
export type WorldSnapshot = {
  /** ISO date of the Monday. */
  run_date: string;
  /** Every available week, oldest first (the week picker). */
  weeks: string[];
  header: {
    title: string;
    coverage: { rated: number; total: number };
    model: string;
    repo_url: string;
  };
  /** ISO2 of the selected country. */
  selected: string;
  countries: Record<string, CountrySummary>;
  /** The left sidebar. */
  selected_detail: CountryDetail;
  /** The right sidebar. */
  world: WorldOverview;
  bottom: BottomBarData;
};

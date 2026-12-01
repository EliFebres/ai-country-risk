// app/lib/worldmap/types.ts
// The data contract of the World Map page; `null` is a value the database does not hold (shown as a dash).

/** Marker and list color band of a score: low `< 0.50`, elev `0.50 to 0.70`, high `> 0.70`. */
export type RiskBand = 'low' | 'elev' | 'high';

/** Risk state of a score: calm `< 0.40`, active `0.40 to 0.70`, chaotic `> 0.70`. */
export type RiskState = 'calm' | 'active' | 'chaotic';

/** The four risk categories, in display order. */
export type Category = 'FRICTION' | 'ORDER' | 'INFORMATION' | 'EDGE';

/** One rated country as the map and the lists need it. */
export type CountrySummary = {
  name: string;
  /** Risk score, 0 to 1. */
  score: number;
  /** The previous week's score; null when the country has no row that week. */
  prev_score: number | null;
  /** `score - prev_score`. */
  delta: number | null;
  /** 1 is the highest risk. */
  rank: number;
  band: RiskBand;
};

/** One ring gauge in the economic indicators row. */
export type Gauge = {
  title: string;
  /** Preformatted display value, for example `29.7%`. */
  value: string | null;
  /** 0..1 share of the ring that is filled (the indicator's risk score). */
  progress: number | null;
  /** The indicator's period, for example `2025` or `SEP 2026`. */
  as_of: string | null;
};

/** One news card in the left sidebar. */
export type NewsItem = {
  source: string;
  title: string;
  /** For example `2d ago`. */
  age: string | null;
  url: string;
  image: string | null;
};

/** Everything the left sidebar shows about one country. */
export type CountryDetail = {
  iso2: string;
  name: string;
  state: RiskState;
  /** Preformatted, for example `UPDATED 2D AGO`. */
  updated: string;
  score: number;
  delta: number | null;
  world_mean: number;
  /** Weekly scores of the last 16 weeks that have a row, oldest first. */
  history_16w: number[];
  /** Category levels, 0 to 4. */
  categories: Record<Category, number | null>;
  gauges: Gauge[];
  ai_summary: string | null;
  news: NewsItem[];
};

/** A row of the highest / lowest lists. */
export type RankedCountry = { iso2: string; name: string; score: number };

/** Mean level (0..4) of one category across the world and its 4-week move. */
export type CategoryTrend = { mean_level: number | null; move_4w: number | null };

/** Everything the right sidebar shows about the world. */
export type WorldOverview = {
  mean: number | null;
  delta: number | null;
  delta_4w: number | null;
  /** World means of the last 16 weeks, oldest first. */
  series_16w: number[];
  bands: Record<RiskBand, number>;
  category_trends: Record<Category, CategoryTrend>;
  highest: RankedCountry[];
  /** Lowest score first. */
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
  source: string | null;
  age: string | null;
  title: string;
  url: string;
  /** Importance to the global economy, 0..1. */
  importance: number | null;
  /** The ranker's one-line reason for the rank. */
  rationale: string | null;
};

/** Importance of a calendar event. */
export type Importance = 'high' | 'medium' | 'low';

/** One economic calendar event; the page shows the time in the visitor's own time zone. */
export type CalendarEvent = {
  /** When it happens, ISO 8601 UTC. */
  event_time: string;
  /** Display country name, for example "United States" or "Euro Area". */
  country: string;
  event: string;
  importance: Importance;
};

/** One asset row of the markets table (stocks, bonds, crypto, commodities). */
export type MarketPrice = {
  /** Stable id, for example `SP500`. */
  symbol: string;
  /** Display name, for example `S&P 500` or `US 10Y`. */
  label: string;
  asset_class: AssetClass;
  /** Bonds: the price is a yield in percent and the changes are point differences. */
  is_yield: boolean;
  /** Last price (or yield); null when the feed has none. */
  px: number | null;
  /** Change over one day, in percent (points for yields). */
  chg: number | null;
  /** Change since the quarter started. */
  q: number | null;
  /** Change since the year started. */
  ytd: number | null;
  /** Position within the table. */
  sort_order: number;
};

/** The markets table's asset classes. */
export type AssetClass = 'stocks' | 'bonds' | 'crypto' | 'commodities';

/** One live news channel for the stream player. */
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
  /** ISO date of the week shown. */
  run_date: string;
  /** Every available week, oldest first (the week picker). */
  weeks: string[];
  header: {
    title: string;
    coverage: { rated: number; total: number };
    /** The week's most common scoring model. */
    model: string | null;
    repo_url: string;
  };
  /** ISO2 of the country selected on load (rank 1); null when no country is rated. */
  selected: string | null;
  countries: Record<string, CountrySummary>;
  /** The left sidebar's content for every rated country. */
  details: Record<string, CountryDetail>;
  /** The right sidebar. */
  world: WorldOverview;
  bottom: BottomBarData;
};

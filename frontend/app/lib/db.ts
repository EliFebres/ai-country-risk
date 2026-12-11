// Every SQL read the two pages make against the risk database (read-only login); one typed function per read.

import 'server-only';
import { Pool, type QueryResultRow } from 'pg';

/** A UTC timestamp column as ISO 8601 (`2026-11-30T21:28:03Z`). */
const iso = (column: string): string => `to_char(${column} AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"')`;

const globalForPool = globalThis as typeof globalThis & { riskDbPool?: Pool };

/** The shared pool, created on the first query so a build never connects. */
function pool(): Pool {
  if (globalForPool.riskDbPool) return globalForPool.riskDbPool;
  const connectionString = process.env.DATABASE_URL;
  if (!connectionString) throw new Error('DATABASE_URL is not set: the frontend has no database to read.');
  const created = new Pool({ connectionString, ssl: { rejectUnauthorized: false }, max: 3 });
  // An idle client dropped by the server must not take the process down with it.
  created.on('error', (error) => console.error('risk database pool error:', error.message));
  globalForPool.riskDbPool = created;
  return created;
}

/** Run one parameterised query and return its rows. */
async function query<T extends QueryResultRow>(sql: string, params: unknown[] = []): Promise<T[]> {
  const result = await pool().query<T>(sql, params);
  return result.rows;
}

/** One country of the `country` table. */
export type RosterRow = { iso2: string; name: string };

/** One country's scores in one week. */
export type WeekScoreRow = {
  iso2: string;
  run_date: string;
  score_12m: number;
  friction_score: number | null;
  order_score: number | null;
  information_score: number | null;
  edge_score: number | null;
  scoring_model: string | null;
  /** Whether the row carries the investability badge (`restricted_badge`). */
  uninvestable: boolean;
};

/** `manifest.scoring.conflict` of one snapshot: the conflict read from the week's news and the points it added. */
export type ConflictRow = {
  /** 0 none, 1 minor, 2 medium, 3 major; null when the news said nothing. */
  scale?: number | null;
  theatre?: string | null;
  /** Points added to `score_12m`, 0..100. */
  points?: number | null;
};

/** One entry of `risk_snapshot.top_articles`, reduced to what the news cards show. */
type TopArticleRow = {
  rank: number | null;
  source: string | null;
  title: string | null;
  url: string | null;
  image: string | null;
  published_at: string | null;
};

/** One entry of `manifest.scoring.indicators`. */
type ScoredIndicatorRow = {
  code?: string;
  score?: number | null;
  value?: number | null;
  period?: number | string | null;
  ledger?: string | null;
};

/** One entry of `manifest.indicators`. */
type ManifestIndicatorRow = {
  code: string;
  period?: number | string | null;
  source?: string | null;
  as_of?: string | null;
};

/** One rated country's left-sidebar fields in one week. */
export type WorldDetailRow = {
  iso2: string;
  run_date: string;
  created_at: string;
  bullet_summary: string | null;
  top_articles: TopArticleRow[] | null;
  /** The gauge indicators, by code. */
  gauges: Record<string, ScoredIndicatorRow> | null;
  conflict: ConflictRow | null;
};

/** One `news_alert` row. */
export type AlertRow = {
  rank: number;
  severity: string | null;
  topic: string;
  iso2: string;
  source: string | null;
  published_at: string | null;
  title: string | null;
  url: string;
  importance: number | null;
  rationale: string | null;
};

/** One `economic_calendar_event` row. */
export type CalendarRow = {
  event_time: string;
  country_code: string;
  country_name: string | null;
  event: string;
  importance: string | null;
};

/** The world mean score (0..100) of one week. */
export type WorldMeanRow = { run_date: string; mean: number };

/** `manifest.scoring.ledgers` of one snapshot, by lowercase ledger name. */
type LedgersRow = Record<string, { data?: number | null } | undefined>;

/** `manifest.scoring.news_scores` of one snapshot, by lowercase ledger name. */
type NewsScoresRow = Record<string, { n_answered?: number | null; n_questions?: number | null } | undefined>;

/** One country's snapshot fields the Country Detail page reads beyond its scores. */
export type CountryRow = {
  iso2: string;
  run_date: string;
  bullet_summary: string | null;
  ledgers: LedgersRow | null;
  news_scores: NewsScoresRow | null;
  indicators: Record<string, ScoredIndicatorRow> | null;
  manifest_indicators: ManifestIndicatorRow[] | null;
  conflict: ConflictRow | null;
  uninvestable: boolean;
};

/** One selected article of a snapshot, joined to `article` and to its weight in `article_scores`. */
export type ArticleRow = {
  id: string | null;
  url: string | null;
  title: string | null;
  publisher: string | null;
  /** `page_published_at`, else `published_at`. */
  published: string | null;
  weight: number | null;
  questions: string[] | null;
  /** Place in `manifest.selected`, from 1. */
  position: number;
};

/** One `country_outlook` row's headed fields; scores are 0..100. */
export type OutlookRow = {
  headed_text: string | null;
  score_low: number | null;
  score_high: number | null;
  confidence: number | null;
};

/** One shown watch item and its place in the list (from 1). */
export type WatchRow = { item_id: string; title: string; due_date: string | null; position: number };

/** The repeat diagnostic of one country and week; the spread is 0..100. */
export type RepeatRow = { spread_12m: number | null };

/** One `indicator_series` observation; `vintage` is 1 for the latest `as_of` of its series, 2 for the one before. */
export type SeriesRow = {
  indicator_code: string;
  source: string;
  period: number;
  as_of: string;
  value: number;
  vintage: number;
};

/** Every country, by ISO2. */
export function readRoster(): Promise<RosterRow[]> {
  return query<RosterRow>('SELECT iso2::text AS iso2, name FROM country ORDER BY iso2');
}

/** Every week that has a snapshot, oldest first. */
export async function readWeeks(): Promise<string[]> {
  const rows = await query<{ run_date: string }>('SELECT DISTINCT run_date::text AS run_date FROM risk_snapshot ORDER BY 1');
  return rows.map((row) => row.run_date);
}

const SCORE_COLUMNS = `country_iso2::text AS iso2, run_date::text AS run_date, score_12m,
  friction_score, order_score, information_score, edge_score, scoring_model,
  (restricted_badge IS NOT NULL AND jsonb_typeof(restricted_badge) = 'object') AS uninvestable`;

/** Every country's scores in the given weeks. */
export function readWeekScores(weeks: string[]): Promise<WeekScoreRow[]> {
  return query<WeekScoreRow>(`SELECT ${SCORE_COLUMNS} FROM risk_snapshot WHERE run_date = ANY($1::date[])`, [weeks]);
}

/** One country's scores in every week up to and including `week`, oldest first. */
export function readCountryHistory(iso2: string, week: string): Promise<WeekScoreRow[]> {
  return query<WeekScoreRow>(
    `SELECT ${SCORE_COLUMNS} FROM risk_snapshot WHERE country_iso2 = $1 AND run_date <= $2::date ORDER BY run_date`,
    [iso2, week],
  );
}

/** The world mean score of every week up to and including `week`, oldest first. */
export function readWorldMeans(week: string): Promise<WorldMeanRow[]> {
  return query<WorldMeanRow>(
    `SELECT run_date::text AS run_date, AVG(score_12m)::float8 AS mean
       FROM risk_snapshot WHERE run_date <= $1::date GROUP BY run_date ORDER BY run_date`,
    [week],
  );
}

/** Every rated country's left-sidebar fields in one week; `gaugeCodes` picks the scored indicators kept. */
export function readWorldDetails(week: string, gaugeCodes: string[]): Promise<WorldDetailRow[]> {
  return query<WorldDetailRow>(
    `SELECT country_iso2::text AS iso2, run_date::text AS run_date, ${iso('created_at')} AS created_at, bullet_summary,
            (SELECT jsonb_agg(jsonb_build_object('rank', t->'rank', 'source', t->'source', 'title', t->'title',
                                                 'url', t->'url', 'image', t->'image', 'published_at', t->'published_at'))
               FROM jsonb_array_elements(CASE WHEN jsonb_typeof(top_articles) = 'array' THEN top_articles ELSE '[]'::jsonb END) t
            ) AS top_articles,
            (SELECT jsonb_object_agg(e.key, jsonb_build_object('score', e.value->'score', 'value', e.value->'value',
                                                                'period', e.value->'period'))
               FROM jsonb_each(CASE WHEN jsonb_typeof(manifest->'scoring'->'indicators') = 'object'
                                    THEN manifest->'scoring'->'indicators' ELSE '{}'::jsonb END) e
              WHERE e.key = ANY($2::text[])
            ) AS gauges,
            manifest->'scoring'->'conflict' AS conflict
       FROM risk_snapshot WHERE run_date = $1::date`,
    [week, gaugeCodes],
  );
}

/** The week's AI alerts, by rank. */
export function readAlerts(week: string): Promise<AlertRow[]> {
  return query<AlertRow>(
    `SELECT rank, severity, topic, country_iso2::text AS iso2, source, ${iso('published_at')} AS published_at,
            title, url, importance, rationale
       FROM news_alert WHERE run_date = $1::date ORDER BY rank`,
    [week],
  );
}

/** High and medium calendar events from a day ago to seven days ahead, earliest first, at most `limit`.
 *  The day behind covers "earlier today" in every time zone (the page drops what was before the visitor's own
 *  midnight); the table keeps nothing older than that. */
export function readCalendar(limit: number): Promise<CalendarRow[]> {
  return query<CalendarRow>(
    `SELECT ${iso('event_time')} AS event_time, country_code, country_name, event, importance
       FROM economic_calendar_event
      WHERE importance IN ('h', 'm') AND event_time >= now() - interval '1 day' AND event_time < now() + interval '7 days'
      ORDER BY event_time LIMIT $1`,
    [limit],
  );
}

/** One country's snapshot fields beyond its scores in one week, or null when it has no row. */
export async function readCountryRow(iso2: string, week: string): Promise<CountryRow | null> {
  const rows = await query<CountryRow>(
    `SELECT country_iso2::text AS iso2, run_date::text AS run_date, bullet_summary,
            manifest->'scoring'->'ledgers' AS ledgers, manifest->'scoring'->'news_scores' AS news_scores,
            manifest->'scoring'->'indicators' AS indicators, manifest->'indicators' AS manifest_indicators,
            manifest->'scoring'->'conflict' AS conflict,
            (restricted_badge IS NOT NULL AND jsonb_typeof(restricted_badge) = 'object') AS uninvestable
       FROM risk_snapshot WHERE country_iso2 = $1 AND run_date = $2::date`,
    [iso2, week],
  );
  return rows[0] ?? null;
}

/** One country's selected articles in one week, in manifest order. */
export function readArticles(iso2: string, week: string): Promise<ArticleRow[]> {
  return query<ArticleRow>(
    `SELECT s.value->>'id' AS id, s.value->>'url' AS url, COALESCE(s.value->>'title', a.title) AS title,
            a.publisher, ${iso('COALESCE(a.page_published_at, a.published_at)')} AS published,
            (w.score->>'weight')::float8 AS weight,
            CASE WHEN jsonb_typeof(w.score->'questions') = 'array' THEN w.score->'questions' ELSE '[]'::jsonb END AS questions,
            s.ord::int AS position
       FROM risk_snapshot r
      CROSS JOIN LATERAL jsonb_array_elements(
              CASE WHEN jsonb_typeof(r.manifest->'selected') = 'array' THEN r.manifest->'selected' ELSE '[]'::jsonb END
            ) WITH ORDINALITY AS s(value, ord)
       LEFT JOIN article a ON a.url = s.value->>'url' AND a.content_sha256 = s.value->>'content_sha256'
       LEFT JOIN LATERAL (
              SELECT x AS score
                FROM jsonb_array_elements(CASE WHEN jsonb_typeof(r.article_scores) = 'array' THEN r.article_scores ELSE '[]'::jsonb END) x
               WHERE x->>'id' = s.value->>'id' LIMIT 1
            ) w ON true
      WHERE r.country_iso2 = $1 AND r.run_date = $2::date
      ORDER BY s.ord`,
    [iso2, week],
  );
}

/** One country's outlook made in one week, or null when there is none. */
export async function readOutlook(iso2: string, week: string): Promise<OutlookRow | null> {
  const rows = await query<OutlookRow>(
    `SELECT headed_text, (horizon_4w->>'score_low')::float8 AS score_low,
            (horizon_4w->>'score_high')::float8 AS score_high, confidence
       FROM country_outlook WHERE country_iso2 = $1 AND run_date = $2::date`,
    [iso2, week],
  );
  return rows[0] ?? null;
}

/** The watch items shown this week (the latest week), in `shown_rank` order. */
export function readShownWatchItems(iso2: string): Promise<WatchRow[]> {
  return query<WatchRow>(
    `SELECT item_id, title, due_date::text AS due_date, shown_rank AS position
       FROM watch_item WHERE country_iso2 = $1 AND shown_rank IS NOT NULL ORDER BY shown_rank`,
    [iso2],
  );
}

/** The watch items an earlier week showed, in the order its latest watch run stored them. */
export function readLedgerWatchItems(iso2: string, week: string): Promise<WatchRow[]> {
  return query<WatchRow>(
    `WITH run AS (
       SELECT detail->'shown' AS shown FROM run_ledger
        WHERE job_type = 'watch' AND country_iso2 = $1 AND run_date = $2::date
          AND jsonb_typeof(detail->'shown') = 'array'
        ORDER BY started_at DESC LIMIT 1
     )
     SELECT w.item_id, w.title, w.due_date::text AS due_date, s.ord::int AS position
       FROM run CROSS JOIN LATERAL jsonb_array_elements_text(run.shown) WITH ORDINALITY AS s(id, ord)
       JOIN watch_item w ON w.country_iso2 = $1 AND w.item_id = s.id
      ORDER BY s.ord`,
    [iso2, week],
  );
}

/** The repeat diagnostic of one country and week, or null when the country was not repeated. */
export async function readRepeat(iso2: string, week: string): Promise<RepeatRow | null> {
  const rows = await query<RepeatRow>(
    `SELECT (payload->>'spread_12m')::float8 AS spread_12m
       FROM snapshot_diagnostic WHERE kind = 'repeat' AND country_iso2 = $1 AND run_date = $2::date
      ORDER BY created_at DESC LIMIT 1`,
    [iso2, week],
  );
  return rows[0] ?? null;
}

/** The two latest vintages (by `as_of`, up to `week`) of each of one country's series for the given codes. */
export function readIndicatorSeries(iso2: string, week: string, codes: string[]): Promise<SeriesRow[]> {
  return query<SeriesRow>(
    `SELECT indicator_code, source, period, as_of, value, vintage FROM (
       SELECT indicator_code, source, period, as_of::text AS as_of, value,
              dense_rank() OVER (PARTITION BY indicator_code, source ORDER BY as_of DESC)::int AS vintage
         FROM indicator_series
        WHERE country_iso2 = $1 AND as_of <= $2::date AND indicator_code = ANY($3::text[])
     ) ranked WHERE vintage <= 2`,
    [iso2, week, codes],
  );
}

"""The whole schema: twelve tables, one key per kind of fact, with their indexes and reconciliations.

`bootstrap` (`main.py bootstrap`) takes a database to this shape in one transaction and refuses one
that has drifted; every other module writes to these tables and creates none.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from psycopg2.extensions import connection as PgConnection
    from psycopg2.extensions import cursor as PgCursor

__all__ = [
    "TABLES",
    "INDEXES",
    "RECONCILIATIONS",
    "COLUMN_RECONCILIATIONS",
    "STAMPED_FIELDS",
    "OUTLOOK_STAMPED_FIELDS",
    "BODY_STATUSES",
    "ARTIFACT_KINDS",
    "WATCH_KINDS",
    "WATCH_STATUSES",
    "bootstrap",
    "create_all",
    "table_names",
    "verify",
    "expected_columns",
    "drift",
    "SchemaDrift",
]


# How a row was produced rather than what it says: once written never rewritten,
# so the write path refuses an upsert that would change one.
STAMPED_FIELDS: tuple[str, ...] = (
    "prompt_version",
    "data_version",
    "scoring_model",
    "digest_model",
    "gate_model",
    "git_sha",
    "payload_fingerprint",
    # The exact scorer input and request parameters, so a week can be replayed after its model is retired.
    "scorer_input_sha256",
    "scoring_params",
)

# The outlook's own stamps; `lessons_version` because the calibration memo shown to the model
# helped produce the forecast, though its text is outside `outlook_prompt_version`.
OUTLOOK_STAMPED_FIELDS: tuple[str, ...] = (
    "outlook_prompt_version",
    "outlook_model",
    "git_sha",
    "payload_fingerprint",
    "lessons_version",
)

#: How a run read an article. Recorded per article in the manifest, never on
#: the `article` row: it is a fact about the run.
BODY_STATUSES = ("full", "clipped", "digest-only", "title-only")

# `rewrite` is the masking layer's kind. `lessons` is the forecast ledger's
# calibration memo, keyed by the hash of its own text so an unchanged memo keeps
# its version. The CHECK is reconciled on an existing table by RECONCILIATIONS.
ARTIFACT_KINDS = ("relevance", "digest", "rewrite", "lessons", "scorer_input", "prompt")
_KINDS_SQL = ", ".join(f"'{k}'" for k in ARTIFACT_KINDS)

#: What a watch item is. `scheduled_event` comes from the scorer's dated
#: events, `calendar` from `economic_calendar_event`, `development` is an
#: undated thread the outlook says to follow, `deadline` a dated commitment
#: named in an article.
WATCH_KINDS = ("scheduled_event", "calendar", "development", "deadline")
_WATCH_KINDS_SQL = ", ".join(f"'{k}'" for k in WATCH_KINDS)

#: The lifecycle. `open` is the only state a row is written in; the other four
#: are terminal and are set by the resolver, never by the model directly.
WATCH_STATUSES = ("open", "happened", "did_not_happen", "expired", "superseded")
_WATCH_STATUSES_SQL = ", ".join(f"'{k}'" for k in WATCH_STATUSES)


# --- 1. Identity ------------------------------------------------------------

COUNTRY = """
CREATE TABLE IF NOT EXISTS country (
    iso2                 CHAR(2) PRIMARY KEY,
    iso3                 CHAR(3),
    name                 TEXT NOT NULL,
    -- What retrieval searches for: "Hong Kong", not the World Bank's "Hong Kong SAR, China".
    query_name           TEXT,
    tier                 TEXT,
    region               TEXT,
    income_group         TEXT,
    monetary_regime      TEXT,
    -- full | constrained | none.
    monetary_sovereignty TEXT,
    lat                  DOUBLE PRECISION,
    lng                  DOUBLE PRECISION,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now()
)
"""


# --- 2. The evidence --------------------------------------------------------

ARTICLE = """
CREATE TABLE IF NOT EXISTS article (
    -- Only what is true of the article whatever run read it; which country it served,
    -- how it was read and which query found it are facts about a run, in its manifest.
    --
    -- The resolved publisher link: one story arrives under several Google News wrappers.
    url                 TEXT NOT NULL,
    -- The hash of what was read (the clipped text when clipped), so no cache serves a digest
    -- of words the model never saw; in the key, so a changed body is a new row. '' when no body.
    content_sha256      TEXT NOT NULL DEFAULT '',
    wrapper_url         TEXT,
    source_system       TEXT NOT NULL DEFAULT 'google-news',
    publisher           TEXT,
    -- The feed's date and the page's own date, kept apart: a republished piece is
    -- dated to the day it was re-listed, and the disagreement is the signal.
    published_at        TIMESTAMPTZ,
    page_published_at   TIMESTAMPTZ,
    title               TEXT,
    abstract            TEXT,
    body                TEXT,
    body_chars_original INT,
    body_clipped        BOOLEAN NOT NULL DEFAULT FALSE,
    harvested_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (url, content_sha256)
)
"""


# --- 3. Model output, content-addressed -------------------------------------

LLM_ARTIFACT = f"""
CREATE TABLE IF NOT EXISTS llm_artifact (
    content_sha256  TEXT NOT NULL,
    kind            TEXT NOT NULL CHECK (kind IN ({_KINDS_SQL})),
    -- The hash of the prompt text, so the version cannot be forgotten when the prompt changes.
    version         TEXT NOT NULL,
    -- masked | named. In the key: the same text under the two regimes gives two answers.
    mode            TEXT NOT NULL DEFAULT 'named'
                    CHECK (mode IN ('masked', 'named')),
    -- '' for kinds that are not per-country. Already inside the relevance hash; as a
    -- column it makes "every verdict for PT" a query.
    country_iso2    TEXT NOT NULL DEFAULT '',
    model           TEXT NOT NULL,
    payload         JSONB NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (content_sha256, kind, version, mode, country_iso2)
)
"""


# --- 4. The macro record ----------------------------------------------------

INDICATOR_SERIES = """
CREATE TABLE IF NOT EXISTS indicator_series (
    country_iso2   TEXT NOT NULL,
    -- The source's own code (FP.CPI.TOTL.ZG), which does not change as display names do.
    indicator_code TEXT NOT NULL,
    period         INT NOT NULL,
    -- When the number became knowable. In the key, so a revision is a new row and a
    -- score can be re-read against the data as it stood.
    as_of          DATE NOT NULL,
    -- source-published | publication-lag-estimate | first-seen: how as_of was known.
    -- See util/vintage.py.
    as_of_scheme   TEXT NOT NULL,
    value          DOUBLE PRECISION NOT NULL,
    unit           TEXT,
    source         TEXT NOT NULL,
    ledger         TEXT NOT NULL,
    freq           CHAR(1) NOT NULL DEFAULT 'A',
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (country_iso2, indicator_code, period, as_of)
)
"""


# --- 5. The product ---------------------------------------------------------

RISK_SNAPSHOT = """
CREATE TABLE IF NOT EXISTS risk_snapshot (
    country_iso2        CHAR(2) NOT NULL REFERENCES country(iso2),
    -- Stamped once at the top of a run: a run that crosses midnight keeps one date.
    run_date            DATE NOT NULL,

    -- Integers 0-100. Bands and rescaling are display decisions, made by the reader.
    score_12m           INTEGER NOT NULL,
    score_3m            INTEGER NOT NULL,
    friction_score      INTEGER,
    order_score         INTEGER,
    information_score   INTEGER,
    edge_score          INTEGER,

    condition_flags     JSONB,
    bullet_summary      TEXT,
    subscore_evidence   JSONB,
    article_scores      JSONB,
    -- The ordered top articles.
    top_articles        JSONB,

    -- Computed from the census, never authored by the model. Columns rather
    -- than manifest fields so the dashboard reads them without parsing JSON.
    evidence_coverage   INTEGER,
    coverage_components JSONB,

    -- Stamps: immutable once written. See STAMPED_FIELDS.
    payload_fingerprint TEXT,
    prompt_version      TEXT,
    -- What the data half scored: the registry's scoring fields and the inflation source rule.
    data_version        TEXT,
    scoring_model       TEXT,
    digest_model        TEXT,
    gate_model          TEXT,
    seed                INTEGER,
    git_sha             TEXT,
    payload_tokens      INTEGER,
    -- The sha256 of the user turn as sent (kept whole in llm_artifact, kind scorer_input) and
    -- its request parameters. Null on older rows, which can be rebuilt but not proven byte for byte.
    scorer_input_sha256 TEXT,
    scoring_params      TEXT,

    restricted_badge    JSONB,
    -- Everything needed to reconstruct the payload (articles, indicators, census, versions).
    -- A row without one is refused by the writer.
    manifest            JSONB NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (country_iso2, run_date)
)
"""


# --- 6. Measuring the instrument, not the country ---------------------------

SNAPSHOT_DIAGNOSTIC = """
CREATE TABLE IF NOT EXISTS snapshot_diagnostic (
    country_iso2 TEXT NOT NULL,
    run_date     DATE NOT NULL,
    -- What is being measured, such as scorer-calls or outlook-eval.
    kind         TEXT NOT NULL,
    model        TEXT NOT NULL,
    variant      TEXT NOT NULL DEFAULT '',
    payload      JSONB NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (country_iso2, run_date, kind, model, variant)
)
"""


# --- 7. What ran, where, and what it cost -----------------------------------

RUN_LEDGER = """
CREATE TABLE IF NOT EXISTS run_ledger (
    -- The job that wrote the row: etl, outlook, watch, report, run, and so on.
    job_type      TEXT NOT NULL,
    -- '' for work that is not per-country.
    country_iso2  TEXT NOT NULL DEFAULT '',
    run_date      DATE NOT NULL,
    -- In the key, so every attempt is its own row and a retry keeps the failure it retried.
    -- Readers that want one row per (job, country, date) take the latest.
    started_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at   TIMESTAMPTZ,
    status        TEXT NOT NULL,
    -- Where it ran and which database it wrote to, so that is a query. Never credentials.
    host          TEXT,
    db_host       TEXT,
    db_name       TEXT,
    git_sha       TEXT,
    input_tokens  BIGINT,
    output_tokens BIGINT,
    spend_usd     DOUBLE PRECISION,
    detail        JSONB,
    error         TEXT,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (job_type, country_iso2, run_date, started_at)
)
"""


# --- 8. Prices --------------------------------------------------------------

MARKET_PRICE = """
CREATE TABLE IF NOT EXISTS market_price (
    symbol        TEXT NOT NULL,
    -- The observation's own timestamp, in the key, so this is a series.
    ts            TIMESTAMPTZ NOT NULL,
    -- quote | reference-quarter | reference-ytd: the daily reference closes are observations too.
    role          TEXT NOT NULL DEFAULT 'quote'
                  CHECK (role IN ('quote', 'reference-quarter', 'reference-ytd')),
    label         TEXT,
    asset_class   TEXT,
    source_symbol TEXT,
    is_yield      BOOLEAN NOT NULL DEFAULT FALSE,
    px            DOUBLE PRECISION,
    chg           DOUBLE PRECISION,
    q             DOUBLE PRECISION,
    ytd           DOUBLE PRECISION,
    sort_order    INTEGER,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (symbol, ts)
)
"""


# --- 9. Alerts --------------------------------------------------------------

NEWS_ALERT = """
CREATE TABLE IF NOT EXISTS news_alert (
    country_iso2 CHAR(2) NOT NULL,
    run_date     DATE NOT NULL,
    -- The global rank across every country's pooled articles, which is unique
    -- within a country for a given run.
    rank         SMALLINT NOT NULL,
    country_name TEXT,
    url          TEXT NOT NULL,
    title        TEXT,
    source       TEXT,
    published_at TIMESTAMPTZ,
    summary      TEXT,
    image_url    TEXT,
    topic        TEXT NOT NULL,
    severity     TEXT CHECK (severity IN ('Critical', 'Caution', 'Watch')),
    importance   DOUBLE PRECISION,
    rationale    TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (country_iso2, run_date, rank)
)
"""


# --- 10. Calendar -----------------------------------------------------------

ECONOMIC_CALENDAR_EVENT = """
CREATE TABLE IF NOT EXISTS economic_calendar_event (
    -- A hash of (event_time, country_code, event), so the same event keeps its id across runs.
    event_id      TEXT PRIMARY KEY,
    event_time    TIMESTAMPTZ NOT NULL,
    country_code  TEXT NOT NULL,
    country_name  TEXT,
    event         TEXT NOT NULL,
    importance    TEXT CHECK (importance IN ('h', 'm', 'l')),
    currency      TEXT,
    previous      TEXT,
    estimate      TEXT,
    actual        TEXT,
    ai_importance DOUBLE PRECISION,
    ai_rationale  TEXT,
    ai_scored_at  TIMESTAMPTZ,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
)
"""


# --- 11. The forecast -------------------------------------------------------

COUNTRY_OUTLOOK = """
CREATE TABLE IF NOT EXISTS country_outlook (
    country_iso2           CHAR(2) NOT NULL REFERENCES country(iso2),
    -- The date the forecast was made. Everything in it was knowable on this
    -- date and nothing after it; the ledger grades it against the first
    -- snapshot on or after run_date plus the horizon.
    run_date               DATE NOT NULL,

    -- The scoreable parts. Each is {direction: up|flat|down, score_low,
    -- score_high, p_band: {low, elevated, high}}: the model's expected
    -- score_12m interval at the horizon and its probability over the bands.
    horizon_4w             JSONB NOT NULL,
    horizon_12w            JSONB NOT NULL,
    -- Expected direction per ledger at four weeks.
    ledger_direction       JSONB NOT NULL,
    -- Up to five {question, ledger, direction, why, evidence}.
    drivers                JSONB NOT NULL,

    -- The prose, in the neutral article voice. headed_text is what the
    -- Country Detail screen prints; the validator checks that the range and
    -- direction word it quotes match the structured horizons.
    base_case              TEXT,
    upside_risk            TEXT,
    downside_risk          TEXT,
    headed_text            TEXT,
    confidence             DOUBLE PRECISION,
    key_uncertainties      JSONB,
    changes_since_last     TEXT,

    -- Stamps: immutable once written. See OUTLOOK_STAMPED_FIELDS.
    outlook_prompt_version TEXT,
    outlook_model          TEXT,
    git_sha                TEXT,
    payload_fingerprint    TEXT,
    lessons_version        TEXT,
    -- The hash of what it was made from: the snapshot, the open watch items,
    -- the calendar rows, the memo and the previous outlook's date.
    inputs_fingerprint     TEXT,
    payload_tokens         INTEGER,
    -- Block provenance, calendar availability, redactions, violations. A row
    -- without one is refused, the same rule as risk_snapshot.
    manifest               JSONB NOT NULL,
    created_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (country_iso2, run_date)
)
"""


# --- 12. The watch list -----------------------------------------------------

WATCH_ITEM = f"""
CREATE TABLE IF NOT EXISTS watch_item (
    country_iso2        CHAR(2) NOT NULL,
    -- A stable hash of (country, kind, normalized title, anchor week), so the
    -- same thing seen in two weeks is one row with seen_count 2.
    item_id             TEXT NOT NULL,
    kind                TEXT NOT NULL CHECK (kind IN ({_WATCH_KINDS_SQL})),
    -- What is published (/api/outlook): built in code from the cited article's real title,
    -- or the masked text with its placeholders filled. Never sent to a model.
    title               TEXT NOT NULL,
    -- The text as the model wrote it, from masked input: what the outlook's
    -- own history block reads back, and what item_id hashes.
    title_masked        TEXT,
    -- Null for developments, which have no date.
    due_date            DATE,
    -- due_date plus the grace period, or first seen plus the development
    -- expiry. The resolver's clock: open past this is expired.
    window_end          DATE NOT NULL,
    -- One of the checklist question ids. A calendar row has one only when its
    -- event name maps to one (data_fetching/market_config.py, FMP_CALENDAR_QUESTION_MAP).
    question            TEXT,
    expected_direction  TEXT CHECK (expected_direction IN ('up', 'down', 'unclear')),
    -- Computed by code, recomputed every week the item is open.
    importance          DOUBLE PRECISION,
    -- Article ids, a calendar event id, or carried_from.
    source              JSONB,
    first_seen_run_date DATE NOT NULL,
    last_seen_run_date  DATE NOT NULL,
    seen_count          INTEGER NOT NULL DEFAULT 1,
    -- Whether it ever made the displayed top five, so the ledger can say how
    -- many of the things that happened were in front of the analyst.
    ever_shown          BOOLEAN NOT NULL DEFAULT FALSE,
    -- This week's place in the displayed top five (1 first), null otherwise. Readers order by it
    -- and never re-rank, so the top-five rule lives in the backend only.
    shown_rank          INTEGER,
    status              TEXT NOT NULL DEFAULT 'open'
                        CHECK (status IN ({_WATCH_STATUSES_SQL})),
    resolved_run_date   DATE,
    resolution_note     TEXT,
    resolution_evidence JSONB,
    superseded_by       TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (country_iso2, item_id)
)
"""


# Order matters: `risk_snapshot` and `country_outlook` reference `country`.
TABLES: dict[str, str] = {
    "country": COUNTRY,
    "article": ARTICLE,
    "llm_artifact": LLM_ARTIFACT,
    "indicator_series": INDICATOR_SERIES,
    "risk_snapshot": RISK_SNAPSHOT,
    "snapshot_diagnostic": SNAPSHOT_DIAGNOSTIC,
    "run_ledger": RUN_LEDGER,
    "market_price": MARKET_PRICE,
    "news_alert": NEWS_ALERT,
    "economic_calendar_event": ECONOMIC_CALENDAR_EVENT,
    "country_outlook": COUNTRY_OUTLOOK,
    "watch_item": WATCH_ITEM,
}


INDEXES: tuple[str, ...] = (
    # Reconstruction looks a manifest's articles up by the hash of what was read.
    "CREATE INDEX IF NOT EXISTS article_content_idx "
    "ON article (content_sha256)",
    "CREATE INDEX IF NOT EXISTS llm_artifact_kind_idx "
    "ON llm_artifact (kind, mode, country_iso2)",
    "CREATE INDEX IF NOT EXISTS indicator_series_country_code_idx "
    "ON indicator_series (country_iso2, indicator_code, period DESC)",
    # The quality report reads a country's own recent runs.
    "CREATE INDEX IF NOT EXISTS risk_snapshot_country_date_idx "
    "ON risk_snapshot (country_iso2, run_date DESC)",
    "CREATE INDEX IF NOT EXISTS run_ledger_type_date_idx "
    "ON run_ledger (job_type, run_date DESC)",
    "CREATE INDEX IF NOT EXISTS market_price_symbol_role_ts_idx "
    "ON market_price (symbol, role, ts DESC)",
    "CREATE INDEX IF NOT EXISTS news_alert_run_date_idx "
    "ON news_alert (run_date DESC, rank)",
    "CREATE INDEX IF NOT EXISTS econ_event_time_idx "
    "ON economic_calendar_event (event_time)",
    # The forecast ledger reads every outlook of a week, and the API the
    # latest per country.
    "CREATE INDEX IF NOT EXISTS country_outlook_run_date_idx "
    "ON country_outlook (run_date DESC)",
    # The display and the resolver read a country's open items.
    "CREATE INDEX IF NOT EXISTS watch_item_country_status_idx "
    "ON watch_item (country_iso2, status)",
    # The report and the track record read evaluations by kind and variant.
    "CREATE INDEX IF NOT EXISTS snapshot_diagnostic_kind_idx "
    "ON snapshot_diagnostic (kind, variant, run_date)",
)


# Bring an existing table's CHECK constraints up to this shape, which `CREATE TABLE IF NOT EXISTS`
# and `drift()` never notice; each is a no-op once the table agrees.
RECONCILIATIONS: tuple[str, ...] = (
    f"""
    DO $$
    BEGIN
        IF NOT EXISTS (
            SELECT 1 FROM pg_constraint
             WHERE conname = 'llm_artifact_kind_check'
               AND conrelid = 'llm_artifact'::regclass
               AND pg_get_constraintdef(oid) LIKE '%{ARTIFACT_KINDS[-1]}%'
        ) THEN
            ALTER TABLE llm_artifact DROP CONSTRAINT IF EXISTS llm_artifact_kind_check;
            ALTER TABLE llm_artifact ADD CONSTRAINT llm_artifact_kind_check
                CHECK (kind IN ({_KINDS_SQL}));
        END IF;
    END $$
    """,
)


# Columns and keys an existing table may lack. They run before `drift()`, which would otherwise
# refuse the table; each is a no-op once applied.
COLUMN_RECONCILIATIONS: tuple[str, ...] = (
    "ALTER TABLE risk_snapshot ADD COLUMN IF NOT EXISTS scorer_input_sha256 TEXT",
    "ALTER TABLE risk_snapshot ADD COLUMN IF NOT EXISTS scoring_params TEXT",
    "ALTER TABLE watch_item ADD COLUMN IF NOT EXISTS title_masked TEXT",
    # `started_at` in run_ledger's key; a row without one takes its first-insert time.
    """
    DO $$
    BEGIN
        IF NOT EXISTS (
            SELECT 1 FROM pg_constraint
             WHERE conname = 'run_ledger_pkey'
               AND conrelid = to_regclass('public.run_ledger')
               AND pg_get_constraintdef(oid) LIKE '%started_at%'
        ) AND to_regclass('public.run_ledger') IS NOT NULL THEN
            UPDATE run_ledger SET started_at = created_at WHERE started_at IS NULL;
            ALTER TABLE run_ledger ALTER COLUMN started_at SET DEFAULT now();
            ALTER TABLE run_ledger ALTER COLUMN started_at SET NOT NULL;
            ALTER TABLE run_ledger DROP CONSTRAINT IF EXISTS run_ledger_pkey;
            ALTER TABLE run_ledger ADD CONSTRAINT run_ledger_pkey
                PRIMARY KEY (job_type, country_iso2, run_date, started_at);
        END IF;
    END $$
    """,
    "ALTER TABLE risk_snapshot ADD COLUMN IF NOT EXISTS data_version TEXT",
    "ALTER TABLE watch_item ADD COLUMN IF NOT EXISTS shown_rank INTEGER",
)


class SchemaDrift(RuntimeError):
    """A table exists with a shape that is not the one in this module."""


_CONSTRAINT_WORDS = ("primary", "foreign", "unique", "check", "constraint", "exclude")


def expected_columns(ddl: str) -> list[str]:
    """Return the column names one `CREATE TABLE` statement declares, in order.

    Parsed from the DDL rather than kept in a second list that could drift from it.

    Args:
        ddl: One `CREATE TABLE` statement from `TABLES`.

    Returns:
        The column names, constraints and comments skipped.
    """
    body = ddl[ddl.index("(") + 1: ddl.rindex(")")]
    names: list[str] = []
    depth = 0
    for raw in body.splitlines():
        line = raw.split("--", 1)[0].strip()
        if not line:
            continue
        if depth == 0:
            first = line.split()[0].strip(",").lower()
            if first and first not in _CONSTRAINT_WORDS and first.isidentifier():
                names.append(first)
        depth += line.count("(") - line.count(")")
    return names


def drift(cur: PgCursor) -> dict[str, dict[str, Any]]:
    """Compare every existing table's columns and primary key against the shape declared here.

    `CREATE TABLE IF NOT EXISTS` is silent about a table already there in the wrong shape.

    Args:
        cur: An open cursor on the database.

    Returns:
        `{table: {"missing": [...], "unexpected": [...]}}` for each existing table that disagrees,
        with `"primary_key": {"expected", "actual"}` when the key differs; absent tables are not drift.
    """
    out: dict[str, dict[str, Any]] = {}
    for name, ddl in TABLES.items():
        cur.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = %s",
            (name,),
        )
        actual = {r[0] for r in cur.fetchall()}
        if not actual:
            continue
        wanted = set(expected_columns(ddl))
        missing = sorted(wanted - actual)
        unexpected = sorted(actual - wanted)
        key_want, key_have = expected_primary_key(ddl), primary_key(cur, name)
        if missing or unexpected or key_want != key_have:
            out[name] = {"missing": missing, "unexpected": unexpected}
            if key_want != key_have:
                out[name]["primary_key"] = {"expected": key_want, "actual": key_have}
    return out


def expected_primary_key(ddl: str) -> list[str]:
    """Return the primary key one `CREATE TABLE` statement declares, by line or inline on a column.

    Args:
        ddl: One `CREATE TABLE` statement from `TABLES`.

    Returns:
        The key's columns in order, or an empty list if it declares none.
    """
    body = ddl[ddl.index("(") + 1: ddl.rindex(")")]
    lines = [raw.split("--", 1)[0].strip() for raw in body.splitlines()]
    for line in lines:
        m = re.match(r"primary key\s*\(([^)]*)\)", line, re.IGNORECASE)
        if m:
            return [c.strip() for c in m.group(1).split(",")]
    for line in lines:
        if "primary key" in line.lower():
            return [line.split()[0]]
    return []


def primary_key(cur: PgCursor, table: str) -> list[str]:
    """Return the primary key columns the database holds for `table`, in key order.

    Args:
        cur: An open cursor on the database.
        table: A table name in `public`.

    Returns:
        The key's columns, or an empty list if the table or its key is absent.
    """
    cur.execute(
        "SELECT a.attname FROM pg_index i "
        "JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey) "
        "WHERE i.indrelid = to_regclass(%s) AND i.indisprimary "
        "ORDER BY array_position(i.indkey::int2[], a.attnum)",
        (f"public.{table}",),
    )
    return [r[0] for r in cur.fetchall()]


def verify_keys(cur: PgCursor) -> dict[str, bool]:
    """Return whether each table's primary key is the one declared here; `verify` checks existence only.

    Args:
        cur: An open cursor on the database.

    Returns:
        Each table name mapped to True if its key matches.
    """
    return {name: primary_key(cur, name) == expected_primary_key(ddl) for name, ddl in TABLES.items()}


def table_names() -> list[str]:
    """Return the twelve table names, in creation order.

    Returns:
        The keys of `TABLES`.
    """
    return list(TABLES)


def create_all(cur: PgCursor) -> list[str]:
    """Create every table and index if absent, then run the reconciliations; idempotent.

    It takes a cursor so the caller owns the transaction: a half-built schema is never committed.

    Args:
        cur: An open cursor inside the caller's transaction.

    Returns:
        The table names, in creation order.
    """
    for ddl in TABLES.values():
        cur.execute(ddl)
    for idx in INDEXES:
        cur.execute(idx)
    for stmt in COLUMN_RECONCILIATIONS + RECONCILIATIONS:
        cur.execute(stmt)
    return table_names()


def verify(cur: PgCursor) -> dict[str, bool]:
    """Return which of the twelve tables the database has, read back after `create_all`.

    Args:
        cur: An open cursor on the database.

    Returns:
        Each table name mapped to True if it exists.
    """
    out: dict[str, bool] = {}
    for name in table_names():
        cur.execute("SELECT to_regclass(%s)", (f"public.{name}",))
        out[name] = cur.fetchone()[0] is not None
    return out


def bootstrap(conn: PgConnection) -> dict[str, bool]:
    """Take a database to the full schema in one transaction, refusing one that has drifted.

    Args:
        conn: An open connection; it is committed on success and rolled back on any failure.

    Returns:
        Each table name mapped to True if it exists afterwards.

    Raises:
        SchemaDrift: If an existing table's columns or primary key disagree with this module.
        RuntimeError: If any table is still absent afterwards.
    """
    try:
        conn.autocommit = False
        with conn.cursor() as cur:
            # Missing columns go in first, or the drift check below would refuse the table for lacking them.
            cur.execute("SELECT to_regclass('public.risk_snapshot')")
            if cur.fetchone()[0] is not None:
                for stmt in COLUMN_RECONCILIATIONS:
                    cur.execute(stmt)
            drifted = drift(cur)
            if drifted:
                lines = [
                    f"  {name}: missing {d['missing']}, unexpected {d['unexpected']}"
                    + (f", primary key {d['primary_key']}" if d.get("primary_key") else "")
                    for name, d in sorted(drifted.items())
                ]
                raise SchemaDrift(
                    "the database disagrees with schema.py and bootstrap "
                    "will not paper over it:" + chr(10)
                    + chr(10).join(lines)
                    + chr(10) * 2
                    + "Reconcile the table, or back it up and drop it so "
                    "bootstrap can rebuild it. CREATE TABLE IF NOT EXISTS is "
                    "silent about a table that already exists in the wrong "
                    "shape, and a run that writes into the wrong shape is "
                    "worse than one that refuses to start."
                )
            create_all(cur)
            present = verify(cur)
            keys = verify_keys(cur)
            wrong_keys = [name for name, ok in keys.items() if present.get(name) and not ok]
            if wrong_keys:
                raise SchemaDrift(f"primary key differs from schema.py: {', '.join(wrong_keys)}")
        conn.commit()
    except Exception:
        conn.rollback()
        raise

    missing = [name for name, ok in present.items() if not ok]
    if missing:
        raise RuntimeError(f"bootstrap did not create: {', '.join(missing)}")
    return present

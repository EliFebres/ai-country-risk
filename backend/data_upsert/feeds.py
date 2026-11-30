"""The dashboard's short-lived feeds (prices, the calendar, alerts) and the roster seed in `country`.

Prices are overwritten every tick and alerts and the calendar every run; the durable record lives
in `store`. Every table is created by `schema.py` (`main.py bootstrap`), none here.
"""

from __future__ import annotations

import datetime
import hashlib
from typing import Any

import psycopg2.extras as extras

from backend.util import db, env
from backend.util.shapes import CalendarEvent

env.load()


def _to_ts_or_none(s: str | None) -> datetime.datetime | None:
    """Parse an ISO 8601 timestamp (a trailing Z allowed), or return None if it does not parse."""
    if not s:
        return None
    try:
        return datetime.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except Exception:
        return None


def _image_url_or_none(img: Any) -> str | None:
    """Return the image URL, or the first usable one when an alert carries a list of candidates."""
    if isinstance(img, str):
        return img.strip() or None
    if isinstance(img, (list, tuple)):
        for candidate in img:
            if isinstance(candidate, str) and candidate.strip():
                return candidate.strip()
    return None


# --- Identity ---------------------------------------------------------------

_COUNTRY_COLUMNS = (
    "iso2", "iso3", "name", "query_name", "tier", "region", "income_group",
    "monetary_regime", "monetary_sovereignty", "lat", "lng",
)


def upsert_countries(roster: list[dict[str, Any]]) -> int:
    """Seed `country` from the enriched roster the caller composes, refreshing every non-key column.

    A roster edit is meant to propagate, so nothing but the key survives a conflict.

    Args:
        roster: One dict per country with the `_COUNTRY_COLUMNS` keys; rows without iso2 or name are skipped.

    Returns:
        The number of rows written.
    """
    rows: list[tuple[Any, ...]] = [
        tuple(c.get(col) for col in _COUNTRY_COLUMNS)
        for c in roster
        if c.get("iso2") and c.get("name")
    ]
    if not rows:
        return 0

    assignments = ", ".join(
        f"{c} = EXCLUDED.{c}" for c in _COUNTRY_COLUMNS if c != "iso2"
    )
    with db.transaction() as conn:
        with conn.cursor() as cur:
            extras.execute_values(
                cur,
                f"""
                INSERT INTO country ({", ".join(_COUNTRY_COLUMNS)})
                VALUES %s
                ON CONFLICT (iso2) DO UPDATE SET {assignments}
                """,
                rows,
            )
        return len(rows)


def read_countries() -> dict[str, dict[str, Any]]:
    """Read the seeded roster back, so the run can check that what it wrote arrived.

    Returns:
        Each ISO2 code mapped to its row, keyed by the `_COUNTRY_COLUMNS` names.
    """
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(f"SELECT {', '.join(_COUNTRY_COLUMNS)} FROM country")
            return {r[0]: dict(zip(_COUNTRY_COLUMNS, r)) for r in cur.fetchall()}


def read_scored_on(run_date: datetime.date) -> set[str]:
    """Return the ISO2 codes with a `risk_snapshot` row on `run_date`.

    Args:
        run_date: The run date to look up.

    Returns:
        The set of ISO2 codes scored on that date.
    """
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT country_iso2 FROM risk_snapshot WHERE run_date = %s", (run_date,))
            return {r[0] for r in cur.fetchall()}


def read_last_complete_week(roster: list[str]) -> datetime.date | None:
    """Return the newest `run_date` on which every country in `roster` has a snapshot.

    Args:
        roster: The ISO2 codes that must all be scored.

    Returns:
        That run date, or None if there is none or `risk_snapshot` does not exist.
    """
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('public.risk_snapshot')")
            if cur.fetchone()[0] is None:
                return None
            cur.execute(
                "SELECT run_date FROM risk_snapshot WHERE country_iso2 = ANY(%s) "
                "GROUP BY run_date HAVING count(DISTINCT country_iso2) = %s "
                "ORDER BY run_date DESC LIMIT 1",
                (list(roster), len(set(roster))),
            )
            row = cur.fetchone()
            return row[0] if row else None


def read_latest_snapshot_date() -> datetime.date | None:
    """Return the newest `risk_snapshot.run_date`, which tells the supervisor whether ratings are stale.

    Returns:
        The newest run date, or None if there are no scores or no table.
    """
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('public.risk_snapshot')")
            if cur.fetchone()[0] is None:
                return None
            cur.execute("SELECT max(run_date) FROM risk_snapshot")
            return cur.fetchone()[0]


# --- Economic calendar ------------------------------------------------------


def _event_id(event_time: Any, country_code: str, event: str) -> str:
    """Return a stable id for one calendar event, so the same release keeps its id across runs."""
    raw = f"{event_time}|{country_code}|{event}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def upsert_economic_events(events: list[CalendarEvent]) -> None:
    """Upsert the rolling calendar window and delete events more than a day past.

    A null AI score never overwrites a stored one: only the next 14 days are ranked.

    Args:
        events: Calendar events as `fmp_calendar_fetch` builds them; malformed ones are skipped.
    """
    db.refuse_production_write("economic_calendar_event")
    if not events:
        return

    rows: list[tuple[Any, ...]] = []
    for e in events:
        if not isinstance(e, dict):
            continue
        event_time = e.get("event_time")
        code = (e.get("country_code") or "").strip()
        event = (e.get("event") or "").strip()
        importance = (e.get("importance") or "").strip()
        if not event_time or not code or not event or importance not in ("h", "m", "l"):
            continue
        try:
            ai_importance = (
                float(e["ai_importance"]) if e.get("ai_importance") is not None else None
            )
        except (TypeError, ValueError):
            ai_importance = None

        rows.append((
            _event_id(event_time, code, event), event_time, code,
            e.get("country_name"), event, importance, e.get("currency"),
            e.get("previous"), e.get("estimate"), e.get("actual"),
            ai_importance, e.get("ai_rationale"), e.get("ai_scored_at"),
        ))

    if not rows:
        return

    with db.transaction() as conn:
        with conn.cursor() as cur:
            extras.execute_values(
                cur,
                """
                INSERT INTO economic_calendar_event
                  (event_id, event_time, country_code, country_name, event,
                   importance, currency, previous, estimate, actual,
                   ai_importance, ai_rationale, ai_scored_at)
                VALUES %s
                ON CONFLICT (event_id) DO UPDATE SET
                  country_name  = EXCLUDED.country_name,
                  importance    = EXCLUDED.importance,
                  currency      = EXCLUDED.currency,
                  previous      = EXCLUDED.previous,
                  estimate      = EXCLUDED.estimate,
                  actual        = EXCLUDED.actual,
                  ai_importance = COALESCE(EXCLUDED.ai_importance, economic_calendar_event.ai_importance),
                  ai_rationale  = COALESCE(EXCLUDED.ai_rationale, economic_calendar_event.ai_rationale),
                  ai_scored_at  = COALESCE(EXCLUDED.ai_scored_at, economic_calendar_event.ai_scored_at)
                """,
                rows,
            )
            cur.execute(
                "DELETE FROM economic_calendar_event "
                "WHERE event_time < now() - interval '1 day'"
            )


# --- Prices -----------------------------------------------------------------
# `market_price` is keyed (symbol, ts) with a `role`: a live quote and the
# quarter-start and year-start reference closes are observations of one symbol.


def upsert_market_prices(rows: list[dict[str, Any]]) -> None:
    """Write this tick's quotes as `quote` observations stamped now.

    A market the loop did not poll has no row, so it gains no observation rather than being blanked.

    Args:
        rows: The tick's quotes from the prices loop; rows without a symbol, label or known asset class are skipped.
    """
    db.refuse_production_write("market_price")
    if not rows:
        return

    ts = datetime.datetime.now(datetime.timezone.utc)
    tuples: list[tuple[Any, ...]] = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        symbol = (r.get("symbol") or "").strip()
        label = (r.get("label") or "").strip()
        asset_class = (r.get("asset_class") or "").strip()
        if not symbol or not label or asset_class not in (
            "stocks", "bonds", "crypto", "commodities"
        ):
            continue
        tuples.append((
            symbol, ts, "quote", label, asset_class, r.get("source_symbol"),
            bool(r.get("is_yield")), r.get("px"), r.get("chg"), r.get("q"),
            r.get("ytd"), int(r.get("sort_order") or 0),
        ))

    if not tuples:
        return

    with db.transaction() as conn:
        with conn.cursor() as cur:
            extras.execute_values(
                cur,
                """
                INSERT INTO market_price
                  (symbol, ts, role, label, asset_class, source_symbol,
                   is_yield, px, chg, q, ytd, sort_order)
                VALUES %s
                ON CONFLICT (symbol, ts) DO UPDATE SET
                  px  = COALESCE(EXCLUDED.px,  market_price.px),
                  chg = COALESCE(EXCLUDED.chg, market_price.chg),
                  q   = COALESCE(EXCLUDED.q,   market_price.q),
                  ytd = COALESCE(EXCLUDED.ytd, market_price.ytd)
                """,
                tuples,
            )


def upsert_price_references(
    refs: dict[str, dict[str, Any]], refreshed_on: datetime.date
) -> None:
    """Store the quarter-start and year-start closes as dated observations.

    Args:
        refs: Each symbol mapped to its `ref_q`/`ref_q_date` and `ref_ytd`/`ref_ytd_date`; missing pairs are skipped.
        refreshed_on: The day the references were fetched, stored as `created_at`.
    """
    db.refuse_production_write("market_price")
    if not refs:
        return

    tuples: list[tuple[Any, ...]] = []
    for symbol, r in refs.items():
        if not isinstance(r, dict):
            continue
        for role, value_key, date_key in (
            ("reference-quarter", "ref_q", "ref_q_date"),
            ("reference-ytd", "ref_ytd", "ref_ytd_date"),
        ):
            value, when = r.get(value_key), r.get(date_key)
            if value is None or when is None:
                continue
            if isinstance(when, datetime.datetime):
                ts = when
            else:
                ts = datetime.datetime.combine(
                    when, datetime.time(0, 0), tzinfo=datetime.timezone.utc
                )
            tuples.append((symbol, ts, role, value, refreshed_on))

    if not tuples:
        return

    with db.transaction() as conn:
        with conn.cursor() as cur:
            extras.execute_values(
                cur,
                """
                INSERT INTO market_price (symbol, ts, role, px, created_at)
                VALUES %s
                ON CONFLICT (symbol, ts) DO UPDATE SET
                  role = EXCLUDED.role,
                  px = EXCLUDED.px,
                  created_at = EXCLUDED.created_at
                """,
                tuples,
            )


def read_price_references() -> dict[str, dict[str, Any]]:
    """Read the newest stored quarter-start and year-start reference closes.

    Returns:
        Each symbol mapped to `ref_q`, `ref_q_date`, `ref_ytd`, `ref_ytd_date` and `reference_refreshed_on`.
    """
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT DISTINCT ON (symbol, role) symbol, role, px, ts, created_at
                  FROM market_price
                 WHERE role <> 'quote'
                 ORDER BY symbol, role, ts DESC
                """
            )
            out: dict[str, dict[str, Any]] = {}
            for symbol, role, px, ts, created_at in cur.fetchall():
                slot = out.setdefault(symbol, {})
                if role == "reference-quarter":
                    slot["ref_q"] = px
                    slot["ref_q_date"] = ts.date() if ts else None
                else:
                    slot["ref_ytd"] = px
                    slot["ref_ytd_date"] = ts.date() if ts else None
                slot["reference_refreshed_on"] = created_at.date() if created_at else None
            return out


def read_reference_refreshed_on() -> datetime.date | None:
    """Return when the reference closes were last refreshed, so a restarted prices loop skips the day's work.

    Returns:
        The date, or None if there are none or no table.
    """
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('public.market_price')")
            if cur.fetchone()[0] is None:
                return None
            cur.execute(
                "SELECT max(created_at)::date FROM market_price WHERE role <> 'quote'"
            )
            return cur.fetchone()[0]


def read_yields_updated_at() -> datetime.datetime | None:
    """Return the time of the newest bond-yield quote.

    Returns:
        The timestamp, or None if there are none or no table.
    """
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('public.market_price')")
            if cur.fetchone()[0] is None:
                return None
            cur.execute(
                "SELECT max(ts) FROM market_price WHERE role = 'quote' AND is_yield"
            )
            return cur.fetchone()[0]


# --- Alerts -----------------------------------------------------------------


def count_news_alerts(run_date: datetime.date) -> int:
    """Return how many `news_alert` rows are stored for `run_date`.

    Args:
        run_date: The run date to look up.

    Returns:
        The number of alerts stored for that date.
    """
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM news_alert WHERE run_date = %s", (run_date,))
            return int(cur.fetchone()[0])


def upsert_news_alerts(alerts: list[dict[str, Any]], run_date: datetime.date) -> None:
    """Replace the alerts for `run_date` with this run's ranked set; earlier dates are kept.

    Every row for the date is deleted and re-inserted, so a re-run cannot leave a stale rank behind.

    Args:
        alerts: The ranked alerts from `alerts_ranker`; malformed ones are skipped.
        run_date: The run date the alerts belong to.
    """
    db.refuse_production_write("news_alert")
    if not alerts:
        return

    rows: list[tuple[Any, ...]] = []
    for a in alerts:
        if not isinstance(a, dict):
            continue
        url = (a.get("url") or "").strip()
        country = (a.get("country_iso2") or "").strip()
        topic = (a.get("topic") or "").strip()
        severity = (a.get("severity") or "").strip()
        if not url or not country or not topic or severity not in (
            "Critical", "Caution", "Watch"
        ):
            continue
        try:
            rank = int(a.get("global_rank"))
        except (TypeError, ValueError):
            continue
        try:
            importance = (
                float(a["importance"]) if a.get("importance") is not None else None
            )
        except (TypeError, ValueError):
            importance = None

        rows.append((
            country, run_date, rank, a.get("country_name"), url, a.get("title"),
            a.get("source"), _to_ts_or_none(a.get("published_at")),
            a.get("summary"), _image_url_or_none(a.get("image")), topic,
            severity, importance, a.get("rationale"),
        ))

    if not rows:
        return

    with db.transaction() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM news_alert WHERE run_date = %s", (run_date,))
            extras.execute_values(
                cur,
                """
                INSERT INTO news_alert
                  (country_iso2, run_date, rank, country_name, url, title,
                   source, published_at, summary, image_url, topic, severity,
                   importance, rationale)
                VALUES %s
                """,
                rows,
            )

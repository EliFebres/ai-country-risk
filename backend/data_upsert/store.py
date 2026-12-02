"""The durable record's SQL, all of it: articles, the model-output cache, macro series, snapshots,
outlooks, the watch list, the run ledger and diagnostics (the short-lived feeds are in `feeds`).

Two rules are enforced here: a snapshot or outlook without a manifest is refused, and stamps are immutable.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import socket
from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING, Any

import psycopg2.extras as extras

from backend.data_upsert import schema
from backend.util import db

if TYPE_CHECKING:
    from psycopg2.extensions import cursor as PgCursor

    from backend.util.shapes import IndicatorSeriesRow, OutlookRow, SnapshotRow, WatchItem

logger = logging.getLogger(__name__)

__all__ = [
    "ensure_schema",
    "read_artifacts",
    "write_artifacts",
    "upsert_articles",
    "read_articles",
    "read_articles_by_hash",
    "upsert_indicator_series",
    "read_indicator_series",
    "read_first_seen",
    "upsert_snapshot",
    "read_snapshot",
    "read_recent_snapshots",
    "read_snapshot_series",
    "read_roster_scores",
    "first_snapshot_on_or_after",
    "write_ledger",
    "read_ledger",
    "read_latest_ledger",
    "write_diagnostic",
    "read_diagnostics",
    "read_latest_artifact",
    "write_outlook",
    "read_outlook",
    "read_latest_outlook",
    "read_recent_outlooks",
    "read_all_outlooks",
    "upsert_watch_items",
    "read_watch_items",
    "resolve_watch_item",
    "update_watch_importance",
    "mark_watch_shown",
    "read_calendar_events",
    "read_calendar_rows_by_id",
    "dump_table_csv",
    "StampConflict",
]


def _json(value: Any) -> extras.Json:
    """Wrap a value as a JSONB parameter, encoding dates with `str` as psycopg2's default encoder cannot."""
    return extras.Json(value, dumps=lambda v: json.dumps(v, default=str))


class StampConflict(RuntimeError):
    """A write would have changed a field that records how a row was produced."""


def ensure_schema() -> dict[str, bool]:
    """Provision the twelve tables with `schema.bootstrap`, then confirm they exist.

    Inside the dry run's stand-in the tables already exist, built from `schema.TABLES`, and nothing is run.

    Returns:
        Each table name mapped to True if it exists.

    Raises:
        schema.SchemaDrift: If an existing table disagrees with schema.py.
        RuntimeError: If a table is still absent afterwards.
    """
    if db.in_shadow():
        return {name: True for name in schema.TABLES}
    with db.connection() as conn:
        return schema.bootstrap(conn)


def schema_drift() -> dict[str, Any]:
    """Run the drift check alone, read-only.

    Returns:
        `schema.drift`'s report: empty when every table matches schema.py.
    """
    # Not db.connection(): the drift check also rolls back before closing.
    conn = db.connect()
    try:
        with conn.cursor() as cur:
            return dict(schema.drift(cur))
    finally:
        conn.rollback()
        conn.close()


# --- The model-output cache -------------------------------------------------


def read_artifacts(
    hashes: Sequence[str],
    *,
    kind: str,
    version: str,
    mode: str = "named",
    country_iso2: str = "",
) -> dict[str, Any]:
    """Return the cached model output for `hashes`; a miss is an absent key, never a null value.

    "No answer" and "the model answered null" are different facts.

    Args:
        hashes: Content hashes to look up; empty ones and repeats are ignored.
        kind: The artifact kind, one of `schema.ARTIFACT_KINDS`.
        version: The prompt version the output was made under.
        mode: `named` or `masked`.
        country_iso2: The country for per-country kinds; '' otherwise.

    Returns:
        Each hash found mapped to its payload.
    """
    wanted = [h for h in dict.fromkeys(hashes) if h]
    if not wanted:
        return {}

    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT content_sha256, payload
                  FROM llm_artifact
                 WHERE kind = %s AND version = %s AND mode = %s
                   AND country_iso2 = %s AND content_sha256 = ANY(%s)
                """,
                (kind, version, mode, country_iso2, wanted),
            )
            return {r[0]: r[1] for r in cur.fetchall()}


def write_artifacts(
    rows: Iterable[tuple[str, Any]],
    *,
    kind: str,
    version: str,
    model: str,
    mode: str = "named",
    country_iso2: str = "",
) -> int:
    """Cache model output; the first answer for a key wins, so stored evidence never changes under a score.

    Args:
        rows: (content hash, payload) pairs; a pair with an empty hash is skipped.
        kind: The artifact kind, one of `schema.ARTIFACT_KINDS`.
        version: The prompt version the output was made under.
        model: The model that produced it.
        mode: `named` or `masked`.
        country_iso2: The country for per-country kinds; '' otherwise.

    Returns:
        The number of rows offered, whether or not they were new.
    """
    batch: list[tuple[Any, ...]] = [
        (h, kind, version, mode, country_iso2, model, _json(payload))
        for h, payload in rows
        if h
    ]
    if not batch:
        return 0

    with db.transaction() as conn:
        with conn.cursor() as cur:
            db.execute_values(
                cur,
                """
                INSERT INTO llm_artifact
                  (content_sha256, kind, version, mode, country_iso2, model, payload)
                VALUES %s
                ON CONFLICT (content_sha256, kind, version, mode, country_iso2)
                DO NOTHING
                """,
                batch,
            )
        return len(batch)


# --- The article corpus -----------------------------------------------------

_ARTICLE_COLUMNS = (
    "url", "content_sha256", "wrapper_url", "source_system", "publisher",
    "published_at", "page_published_at", "title", "abstract", "body",
    "body_chars_original", "body_clipped", "harvested_at", "created_at",
)
_ARTICLE_WRITTEN = _ARTICLE_COLUMNS[:-2]


def upsert_articles(rows: Iterable[dict[str, Any]]) -> int:
    """Store articles keyed by resolved URL and the hash of the body read, never overwriting a body.

    A changed body is a new row, so the text an earlier manifest points at survives; a repeat
    refreshes only the metadata the new row knows.

    Args:
        rows: Article rows keyed by `_ARTICLE_COLUMNS`; a row without a url is skipped.

    Returns:
        The number of distinct (url, hash) rows offered.
    """
    batch: list[tuple[Any, ...]] = []
    seen: set[tuple[str, str]] = set()
    for r in rows:
        if not r.get("url"):
            continue
        r = {**r, "content_sha256": r.get("content_sha256") or ""}
        key = (r["url"], r["content_sha256"])
        if key in seen:
            continue  # one statement cannot touch the same row twice
        seen.add(key)
        batch.append(tuple(r.get(c) for c in _ARTICLE_WRITTEN))
    if not batch:
        return 0

    with db.transaction() as conn:
        with conn.cursor() as cur:
            db.execute_values(
                cur,
                f"""
                INSERT INTO article ({", ".join(_ARTICLE_WRITTEN)})
                VALUES %s
                ON CONFLICT (url, content_sha256) DO UPDATE SET
                    title             = COALESCE(EXCLUDED.title, article.title),
                    abstract          = COALESCE(EXCLUDED.abstract, article.abstract),
                    publisher         = COALESCE(EXCLUDED.publisher, article.publisher),
                    page_published_at = COALESCE(EXCLUDED.page_published_at, article.page_published_at)
                """,
                batch,
            )
        return len(batch)


def _select_articles(where: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
    """Return the article rows matching `where`, as dicts keyed by `_ARTICLE_COLUMNS`."""
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT {', '.join(_ARTICLE_COLUMNS)} FROM article WHERE {where}",
                params,
            )
            return [dict(zip(_ARTICLE_COLUMNS, r)) for r in cur.fetchall()]


def read_articles(urls: Iterable[str]) -> dict[str, dict[str, Any]]:
    """Return the latest stored version of each URL, preferring one with a body.

    Args:
        urls: Resolved URLs, from a manifest or a census; empty ones are ignored.

    Returns:
        Each URL found mapped to its article row.
    """
    urls = sorted({u for u in urls if u})
    if not urls:
        return {}
    out: dict[str, dict[str, Any]] = {}
    for row in _select_articles("url = ANY(%s)", (urls,)):
        have = out.get(row["url"])
        rank = (row["body"] is not None, row["created_at"])
        if have is None or rank > (have["body"] is not None, have["created_at"]):
            out[row["url"]] = row
    return out


def read_articles_by_hash(hashes: Iterable[str]) -> dict[str, dict[str, Any]]:
    """Return stored articles by the hash of the text read, as reconstruction looks a manifest's bodies up.

    Args:
        hashes: Content hashes; empty ones are ignored.

    Returns:
        Each hash found mapped to its article row.
    """
    hashes = sorted({h for h in hashes if h})
    if not hashes:
        return {}
    return {
        row["content_sha256"]: row
        for row in _select_articles("content_sha256 = ANY(%s)", (hashes,))
    }


# --- The macro record -------------------------------------------------------


def upsert_indicator_series(rows: Iterable[IndicatorSeriesRow]) -> int:
    """Store macro observations; `as_of` is in the key, so a revision is a new row, never an overwrite.

    Args:
        rows: Observations with country_iso2, indicator_code, period, as_of, as_of_scheme, value,
            source and ledger (unit and freq optional); one without a value or code is skipped.

    Returns:
        The number of rows offered, whether or not they were new.
    """
    batch: list[tuple[Any, ...]] = []
    for r in rows:
        if r.get("value") is None or not r.get("indicator_code"):
            continue
        batch.append((
            r["country_iso2"], r["indicator_code"], int(r["period"]), r["as_of"],
            r["as_of_scheme"], float(r["value"]), r.get("unit"), r["source"],
            r["ledger"], r.get("freq", "A"),
        ))
    if not batch:
        return 0

    with db.transaction() as conn:
        with conn.cursor() as cur:
            db.execute_values(
                cur,
                """
                INSERT INTO indicator_series
                  (country_iso2, indicator_code, period, as_of, as_of_scheme,
                   value, unit, source, ledger, freq)
                VALUES %s
                ON CONFLICT (country_iso2, indicator_code, period, as_of)
                DO NOTHING
                """,
                batch,
            )
        return len(batch)


def read_indicator_series(country_iso2: str, code: str | None = None) -> list[dict[str, Any]]:
    """Return a country's stored observations by indicator code, newest period and vintage first.

    Args:
        country_iso2: The country's ISO2 code.
        code: One indicator code, or None for all of them.

    Returns:
        The observation rows.
    """
    cols = ("country_iso2", "indicator_code", "period", "as_of", "as_of_scheme",
            "value", "unit", "source", "ledger", "freq", "created_at")
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT {", ".join(cols)} FROM indicator_series
                 WHERE country_iso2 = %s AND (%s::text IS NULL OR indicator_code = %s)
                 ORDER BY indicator_code, period DESC, as_of DESC
                """,
                (country_iso2, code, code),
            )
            return [dict(zip(cols, r)) for r in cur.fetchall()]


def read_first_seen(country_iso2: str) -> dict[tuple[Any, ...], dt.date]:
    """Return the first day each stored value was held, which caps a later publication-lag estimate.

    Keyed on the value, so a revision is first seen when it arrived.

    Args:
        country_iso2: The country's ISO2 code.

    Returns:
        Each `scorer_payload.seen_key(code, period, value)` mapped to its first UTC date.
    """
    from backend.llm.scorer_payload import seen_key

    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT indicator_code, period, value, (MIN(created_at) AT TIME ZONE 'UTC')::date
                  FROM indicator_series WHERE country_iso2 = %s
                 GROUP BY indicator_code, period, value
                """,
                (country_iso2,),
            )
            return {seen_key(c, p, v): d for c, p, v, d in cur.fetchall()}


# --- The product ------------------------------------------------------------

_SNAPSHOT_COLUMNS = (
    "country_iso2", "run_date", "score_12m", "score_3m", "friction_score",
    "order_score", "information_score", "edge_score", "condition_flags",
    "bullet_summary", "subscore_evidence", "article_scores", "top_articles",
    "evidence_coverage", "coverage_components", "payload_fingerprint",
    "prompt_version", "scoring_model", "digest_model", "gate_model", "seed",
    "git_sha", "payload_tokens", "scorer_input_sha256", "scoring_params",
    "restricted_badge", "manifest", "data_version",
)

_JSON_COLUMNS = {
    "condition_flags", "subscore_evidence", "article_scores", "top_articles",
    "coverage_components", "restricted_badge", "manifest",
}


def _check_stamps_on(
    cur: PgCursor, *, table: str, key: dict[str, Any], fields: Sequence[str], incoming: dict[str, Any],
) -> None:
    """Refuse a write that would change how an existing row of `table` was produced.

    `key` is the row's primary key as column -> value and `fields` the stamped columns; a stored
    None may be filled in, a stored value may not be altered.

    Raises:
        StampConflict: Naming the field and both values.
    """
    where = " AND ".join(f"{c} = %s" for c in key)
    cur.execute(
        f"SELECT {', '.join(fields)} FROM {table} WHERE {where}",
        tuple(key.values()),
    )
    row = cur.fetchone()
    if not row:
        return

    label = " ".join(str(v) for v in key.values())
    for field, existing in zip(fields, row):
        if existing is None:
            continue  # a stamp may be filled in later; it may not be altered
        new = incoming.get(field)
        if new is not None and new != existing:
            logger.error(
                "stamp conflict on %s %s: %s is %r, refusing to overwrite with %r",
                table, label, field, existing, new,
            )
            raise StampConflict(
                f"{label}: {field} is already {existing!r} and "
                f"the write would set it to {new!r}. Stamps record how a row was "
                f"produced and are not rewritable; a new run writes a new row."
            )


def _assignments(table: str, columns: Sequence[str], stamped: Sequence[str]) -> str:
    """Return the `DO UPDATE SET` list for an upsert keyed on (country_iso2, run_date).

    A stamped column keeps its stored value when the write leaves it empty, since
    `_check_stamps_on` lets a None through; every other column takes the new value.
    """
    return ", ".join(
        f"{c} = COALESCE({table}.{c}, EXCLUDED.{c})" if c in stamped else f"{c} = EXCLUDED.{c}"
        for c in columns if c not in ("country_iso2", "run_date")
    )


def _check_stamps(cur: PgCursor, country_iso2: str, run_date: Any, incoming: dict[str, Any]) -> None:
    """Run the snapshot's stamp check (see `_check_stamps_on`)."""
    _check_stamps_on(
        cur, table="risk_snapshot",
        key={"country_iso2": country_iso2, "run_date": run_date},
        fields=schema.STAMPED_FIELDS, incoming=incoming,
    )


def upsert_snapshot(row: SnapshotRow) -> None:
    """Write one country's score for one run.

    The manifest is what makes a score comparable with another, so a row without one is refused.

    Args:
        row: The snapshot, as `pipeline._write_snapshot` builds it.

    Raises:
        ValueError: If the manifest, the key or either headline score is missing.
        StampConflict: If the write would alter an existing row's provenance.
    """
    db.refuse_production_write("risk_snapshot")
    if not row.get("manifest"):
        raise ValueError(
            f"{row.get('country_iso2')}: refusing to write a snapshot with no "
            f"manifest. The manifest is what makes the score comparable with "
            f"another score."
        )
    for required in ("country_iso2", "run_date", "score_12m", "score_3m"):
        if row.get(required) is None:
            raise ValueError(f"snapshot is missing {required}")

    values = []
    for col in _SNAPSHOT_COLUMNS:
        v = row.get(col)
        values.append(_json(v) if col in _JSON_COLUMNS and v is not None else v)

    assignments = _assignments("risk_snapshot", _SNAPSHOT_COLUMNS, schema.STAMPED_FIELDS)

    with db.transaction() as conn:
        with conn.cursor() as cur:
            _check_stamps(cur, row["country_iso2"], row["run_date"], row)
            cur.execute(
                f"""
                INSERT INTO risk_snapshot ({", ".join(_SNAPSHOT_COLUMNS)})
                VALUES ({", ".join(["%s"] * len(_SNAPSHOT_COLUMNS))})
                ON CONFLICT (country_iso2, run_date) DO UPDATE SET {assignments}
                """,
                values,
            )


def read_snapshot(country_iso2: str, run_date: Any) -> dict[str, Any] | None:
    """Read one snapshot back, whole: the consumer side of `upsert_snapshot`.

    Args:
        country_iso2: The country's ISO2 code.
        run_date: The run date.

    Returns:
        The row keyed by `_SNAPSHOT_COLUMNS`, or None if there is none.
    """
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT {", ".join(_SNAPSHOT_COLUMNS)} FROM risk_snapshot
                 WHERE country_iso2 = %s AND run_date = %s
                """,
                (country_iso2, run_date),
            )
            r = cur.fetchone()
            return dict(zip(_SNAPSHOT_COLUMNS, r)) if r else None


def read_recent_snapshots(
    country_iso2: str, *, before: Any = None, limit: int = 4
) -> list[dict[str, Any]]:
    """Return a country's own recent runs, newest first: the quality report's baseline.

    A country's own history tells a source break from a country that always resolves little.

    Args:
        country_iso2: The country's ISO2 code.
        before: Only runs strictly before this date; None for all.
        limit: The most rows to return.

    Returns:
        Rows with run_date, evidence_coverage, manifest, scoring_model, scoring_params, prompt_version
        and data_version.
    """
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT run_date, evidence_coverage, manifest, scoring_model, scoring_params, prompt_version,
                       data_version
                  FROM risk_snapshot
                 WHERE country_iso2 = %s
                   AND (%s::date IS NULL OR run_date < %s::date)
                 ORDER BY run_date DESC LIMIT %s
                """,
                (country_iso2, before, before, limit),
            )
            return [
                {"run_date": r[0], "evidence_coverage": r[1], "manifest": r[2],
                 "scoring_model": r[3], "scoring_params": r[4], "prompt_version": r[5], "data_version": r[6]}
                for r in cur.fetchall()
            ]


_SERIES_COLUMNS = (
    "country_iso2", "run_date", "score_12m", "score_3m", "friction_score",
    "order_score", "information_score", "edge_score", "evidence_coverage",
)


def read_snapshot_series(
    country_iso2: str, *, since: Any = None, until: Any = None
) -> list[dict[str, Any]]:
    """Return a country's scores over a window, oldest first, without the manifests (the outlook's trend).

    Args:
        country_iso2: The country's ISO2 code.
        since: The first run date included; None for no lower bound.
        until: The last run date included, so a backfill sees nothing after its as-of date.

    Returns:
        Rows keyed by `_SERIES_COLUMNS`.
    """
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT {", ".join(_SERIES_COLUMNS)} FROM risk_snapshot
                 WHERE country_iso2 = %s
                   AND (%s::date IS NULL OR run_date >= %s::date)
                   AND (%s::date IS NULL OR run_date <= %s::date)
                 ORDER BY run_date
                """,
                (country_iso2, since, since, until, until),
            )
            return [dict(zip(_SERIES_COLUMNS, r)) for r in cur.fetchall()]


def read_roster_scores(*, until: Any = None) -> list[dict[str, Any]]:
    """Return every country's scores up to `until`, for the base rates.

    Args:
        until: The last run date included; None for all.

    Returns:
        Rows keyed by `_SERIES_COLUMNS`, by country then run date.
    """
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT {", ".join(_SERIES_COLUMNS)} FROM risk_snapshot
                 WHERE (%s::date IS NULL OR run_date <= %s::date)
                 ORDER BY country_iso2, run_date
                """,
                (until, until),
            )
            return [dict(zip(_SERIES_COLUMNS, r)) for r in cur.fetchall()]


#: What scored a row, read beside the series where an instrument change matters.
_STAMP_COLUMNS = ("scoring_model", "scoring_params", "prompt_version", "data_version")


def first_snapshot_on_or_after(country_iso2: str, target: Any) -> dict[str, Any] | None:
    """Return the first snapshot on or after `target`, the realization a forecast is graded against.

    It carries the scorer's stamps, so a grade can tell a realization scored by another instrument.

    Args:
        country_iso2: The country's ISO2 code.
        target: The maturity date.

    Returns:
        The row keyed by `_SERIES_COLUMNS` and `_STAMP_COLUMNS`, or None if there is none yet.
    """
    cols = _SERIES_COLUMNS + _STAMP_COLUMNS
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT {", ".join(cols)} FROM risk_snapshot
                 WHERE country_iso2 = %s AND run_date >= %s
                 ORDER BY run_date LIMIT 1
                """,
                (country_iso2, target),
            )
            r = cur.fetchone()
            return dict(zip(cols, r)) if r else None


# --- The forecast -----------------------------------------------------------

_OUTLOOK_COLUMNS = (
    "country_iso2", "run_date", "horizon_4w", "horizon_12w", "ledger_direction",
    "drivers", "base_case", "upside_risk", "downside_risk", "headed_text",
    "confidence", "key_uncertainties", "changes_since_last",
    "outlook_prompt_version", "outlook_model", "git_sha", "payload_fingerprint",
    "lessons_version", "inputs_fingerprint", "payload_tokens", "manifest",
)

_OUTLOOK_JSON = {
    "horizon_4w", "horizon_12w", "ledger_direction", "drivers",
    "key_uncertainties", "manifest",
}


def write_outlook(row: OutlookRow) -> None:
    """Write one country's forecast for one run date; a forecast without a manifest cannot be graded.

    Args:
        row: The outlook, as `outlook/run._build_row` builds it.

    Raises:
        ValueError: If the manifest, the key or a scoreable part is missing.
        StampConflict: If the write would alter an existing row's provenance.
    """
    db.refuse_production_write("country_outlook")
    if not row.get("manifest"):
        raise ValueError(
            f"{row.get('country_iso2')}: refusing to write an outlook with no "
            f"manifest. A forecast with no record of what it was made from "
            f"cannot be graded."
        )
    for required in ("country_iso2", "run_date", "horizon_4w", "horizon_12w",
                     "ledger_direction", "drivers"):
        if row.get(required) is None:
            raise ValueError(f"outlook is missing {required}")

    values = []
    for col in _OUTLOOK_COLUMNS:
        v = row.get(col)
        values.append(_json(v) if col in _OUTLOOK_JSON and v is not None else v)
    assignments = _assignments("country_outlook", _OUTLOOK_COLUMNS, schema.OUTLOOK_STAMPED_FIELDS)

    with db.transaction() as conn:
        with conn.cursor() as cur:
            _check_stamps_on(
                cur, table="country_outlook",
                key={"country_iso2": row["country_iso2"], "run_date": row["run_date"]},
                fields=schema.OUTLOOK_STAMPED_FIELDS, incoming=row,
            )
            cur.execute(
                f"""
                INSERT INTO country_outlook ({", ".join(_OUTLOOK_COLUMNS)})
                VALUES ({", ".join(["%s"] * len(_OUTLOOK_COLUMNS))})
                ON CONFLICT (country_iso2, run_date) DO UPDATE SET {assignments}
                """,
                values,
            )


def _select_outlooks(where: str, params: tuple[Any, ...], order: str = "run_date DESC",
                     limit: int | None = None) -> list[dict[str, Any]]:
    """Return the outlook rows matching `where`, as dicts keyed by `_OUTLOOK_COLUMNS`."""
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT {', '.join(_OUTLOOK_COLUMNS)} FROM country_outlook "
                f"WHERE {where} ORDER BY {order}"
                + (f" LIMIT {int(limit)}" if limit else ""),
                params,
            )
            return [dict(zip(_OUTLOOK_COLUMNS, r)) for r in cur.fetchall()]


def read_outlook(country_iso2: str, run_date: Any) -> dict[str, Any] | None:
    """Read one forecast back, whole.

    Args:
        country_iso2: The country's ISO2 code.
        run_date: The run date the forecast was made on.

    Returns:
        The row keyed by `_OUTLOOK_COLUMNS`, or None if there is none.
    """
    rows = _select_outlooks("country_iso2 = %s AND run_date = %s", (country_iso2, run_date))
    return rows[0] if rows else None


def read_latest_outlook(country_iso2: str, *, before: Any = None) -> dict[str, Any] | None:
    """Return a country's newest forecast strictly before `before`.

    Args:
        country_iso2: The country's ISO2 code.
        before: The exclusive upper bound on run date; None for the newest at all.

    Returns:
        The row keyed by `_OUTLOOK_COLUMNS`, or None if there is none.
    """
    rows = _select_outlooks(
        "country_iso2 = %s AND (%s::date IS NULL OR run_date < %s::date)",
        (country_iso2, before, before), limit=1,
    )
    return rows[0] if rows else None


def read_recent_outlooks(country_iso2: str, *, before: Any = None, limit: int = 4) -> list[dict[str, Any]]:
    """Return a country's recent forecasts, newest first.

    Args:
        country_iso2: The country's ISO2 code.
        before: The exclusive upper bound on run date; None for no bound.
        limit: The most rows to return; 0 for all.

    Returns:
        Rows keyed by `_OUTLOOK_COLUMNS`.
    """
    return _select_outlooks(
        "country_iso2 = %s AND (%s::date IS NULL OR run_date < %s::date)",
        (country_iso2, before, before), limit=limit,
    )


def read_all_outlooks(*, until: Any = None) -> list[dict[str, Any]]:
    """Return every forecast made on or before `until`, oldest first: the forecast ledger's input.

    Args:
        until: The last run date included; None for all.

    Returns:
        Rows keyed by `_OUTLOOK_COLUMNS`, by run date then country.
    """
    return _select_outlooks(
        "(%s::date IS NULL OR run_date <= %s::date)", (until, until),
        order="run_date, country_iso2",
    )


# --- The watch list ---------------------------------------------------------

_WATCH_COLUMNS = (
    "country_iso2", "item_id", "kind", "title", "title_masked", "due_date", "window_end",
    "question", "expected_direction", "importance", "source",
    "first_seen_run_date", "last_seen_run_date", "seen_count", "ever_shown",
    "status", "resolved_run_date", "resolution_note", "resolution_evidence",
    "superseded_by", "shown_rank",
)
_WATCH_INSERTED = (
    "country_iso2", "item_id", "kind", "title", "title_masked", "due_date", "window_end",
    "question", "expected_direction", "importance", "source",
    "first_seen_run_date", "last_seen_run_date",
)


def upsert_watch_items(rows: Iterable[WatchItem]) -> dict[str, int]:
    """Insert new watch items and re-see existing ones; a closed item is never reopened.

    On a hit `last_seen_run_date` and `seen_count` move, an open item also takes the new importance,
    source and published title, and `title_masked` and a missing `question` are filled.

    Args:
        rows: Watch items as `watch._row` builds them; a repeated (country, item_id) is skipped.

    Returns:
        `{"inserted": n, "reseen": n}`.
    """
    db.refuse_production_write("watch_item")
    batch: list[tuple[Any, ...]] = []
    seen: set[tuple[str, str]] = set()
    for r in rows:
        key = (r["country_iso2"], r["item_id"])
        if key in seen:
            continue
        seen.add(key)
        batch.append(tuple(
            _json(r.get(c)) if c == "source" and r.get(c) is not None else r.get(c)
            for c in _WATCH_INSERTED
        ))
    if not batch:
        return {"inserted": 0, "reseen": 0}

    # Not db.transaction(): the work after the commit stays inside its try.
    conn = db.connect()
    try:
        conn.autocommit = False
        with conn.cursor() as cur:
            got = db.execute_values(
                cur,
                f"""
                INSERT INTO watch_item ({", ".join(_WATCH_INSERTED)})
                VALUES %s
                ON CONFLICT (country_iso2, item_id) DO UPDATE SET
                    last_seen_run_date = GREATEST(watch_item.last_seen_run_date, EXCLUDED.last_seen_run_date),
                    -- A week re-run is the same sighting, not a second one.
                    seen_count         = CASE WHEN watch_item.last_seen_run_date < EXCLUDED.last_seen_run_date
                                              THEN watch_item.seen_count + 1 ELSE watch_item.seen_count END,
                    importance         = CASE WHEN watch_item.status = 'open'
                                              THEN EXCLUDED.importance ELSE watch_item.importance END,
                    source             = CASE WHEN watch_item.status = 'open'
                                              THEN EXCLUDED.source ELSE watch_item.source END,
                    -- Step 7a: the published title follows the latest
                    -- sighting's cited article, and a calendar item seen
                    -- before the question map existed takes its code.
                    title              = CASE WHEN watch_item.status = 'open'
                                              THEN EXCLUDED.title ELSE watch_item.title END,
                    title_masked       = COALESCE(EXCLUDED.title_masked, watch_item.title_masked),
                    question           = COALESCE(watch_item.question, EXCLUDED.question)
                RETURNING (xmax = 0) AS inserted
                """,
                batch, fetch=True,
            )
        conn.commit()
        inserted = sum(1 for (flag,) in got if flag)
        return {"inserted": inserted, "reseen": len(got) - inserted}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def read_watch_items(
    country_iso2: str, *, status: str | None = None, first_seen_until: Any = None,
) -> list[dict[str, Any]]:
    """Return a country's watch items, most important first.

    Args:
        country_iso2: The country's ISO2 code.
        status: Only items in this status; None for all.
        first_seen_until: Only items first seen on or before this date, so a backfill sees what existed then.

    Returns:
        Rows keyed by `_WATCH_COLUMNS`.
    """
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT {", ".join(_WATCH_COLUMNS)} FROM watch_item
                 WHERE country_iso2 = %s
                   AND (%s::text IS NULL OR status = %s)
                   AND (%s::date IS NULL OR first_seen_run_date <= %s::date)
                 ORDER BY importance DESC NULLS LAST, due_date NULLS LAST, title
                """,
                (country_iso2, status, status, first_seen_until, first_seen_until),
            )
            return [dict(zip(_WATCH_COLUMNS, r)) for r in cur.fetchall()]


def resolve_watch_item(
    country_iso2: str, item_id: str, *, status: str, resolved_run_date: Any,
    note: str | None = None, evidence: Any = None, superseded_by: str | None = None,
) -> bool:
    """Close an open watch item; a second verdict on a closed item is ignored, as terminal states are final.

    Args:
        country_iso2: The country's ISO2 code.
        item_id: The item's id.
        status: A terminal status from `schema.WATCH_STATUSES`.
        resolved_run_date: The run date of the verdict.
        note: The resolver's note.
        evidence: What the verdict rests on, stored as JSONB.
        superseded_by: The item that replaces this one, for `superseded`.

    Returns:
        True if an open row was closed.

    Raises:
        ValueError: If `status` is not a terminal watch status.
    """
    db.refuse_production_write("watch_item")
    if status not in schema.WATCH_STATUSES or status == "open":
        raise ValueError(f"not a terminal watch status: {status!r}")
    # Not db.transaction(): the work after the commit stays inside its try.
    conn = db.connect()
    try:
        conn.autocommit = False
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE watch_item
                   SET status = %s, resolved_run_date = %s, resolution_note = %s,
                       resolution_evidence = %s, superseded_by = %s
                 WHERE country_iso2 = %s AND item_id = %s AND status = 'open'
                """,
                (status, resolved_run_date, note,
                 _json(evidence) if evidence is not None else None,
                 superseded_by, country_iso2, item_id),
            )
            changed = cur.rowcount
        conn.commit()
        return changed > 0
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def update_watch_importance(country_iso2: str, scores: dict[str, float]) -> None:
    """Store this week's computed importance for a country's open items.

    Args:
        country_iso2: The country's ISO2 code.
        scores: Each item id mapped to its importance; closed items are left alone.
    """
    db.refuse_production_write("watch_item")
    if not scores:
        return
    with db.transaction() as conn:
        with conn.cursor() as cur:
            # One statement per item: a country has a few dozen open items at
            # most, and execute_values cannot bind the country beside the list.
            for item_id, importance in scores.items():
                cur.execute(
                    "UPDATE watch_item SET importance = %s WHERE country_iso2 = %s "
                    "AND item_id = %s AND status = 'open'",
                    (float(importance), country_iso2, item_id),
                )


def mark_watch_shown(country_iso2: str, item_ids: Sequence[str]) -> None:
    """Record the displayed top five in order: each item's `shown_rank` and `ever_shown`.

    Every other item of the country loses its rank, so the ranks are always this week's.

    Args:
        country_iso2: The country's ISO2 code.
        item_ids: The items shown, first ranked first; empty ids are ignored.
    """
    db.refuse_production_write("watch_item")
    ids = [i for i in item_ids if i]
    with db.transaction() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE watch_item SET shown_rank = NULL "
                "WHERE country_iso2 = %s AND shown_rank IS NOT NULL",
                (country_iso2,),
            )
            for rank, item_id in enumerate(ids, start=1):
                cur.execute(
                    "UPDATE watch_item SET ever_shown = TRUE, shown_rank = %s "
                    "WHERE country_iso2 = %s AND item_id = %s",
                    (rank, country_iso2, item_id),
                )


_CALENDAR_COLUMNS = (
    "event_id", "event_time", "country_code", "event", "importance",
    "currency", "previous", "estimate", "actual", "ai_importance", "created_at",
)


def read_calendar_events(
    country_code: str, *, start: Any, end: Any,
    importance: Sequence[str] = ("h", "m"), created_before: Any = None,
) -> list[dict[str, Any]]:
    """Return a country's calendar rows inside a window, soonest first.

    Args:
        country_code: The country's ISO2 code, as the calendar stores it.
        start: The first day of the window.
        end: The last day of the window, inclusive.
        importance: The importance codes to include (`h`, `m`, `l`).
        created_before: Only rows first held on or before this date, the most a backfill can know;
            None for all.

    Returns:
        Rows keyed by `_CALENDAR_COLUMNS`.
    """
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT {", ".join(_CALENDAR_COLUMNS)} FROM economic_calendar_event
                 WHERE country_code = %s
                   AND event_time >= %s::date AND event_time < (%s::date + 1)
                   AND importance = ANY(%s)
                   AND (%s::date IS NULL OR created_at < (%s::date + 1))
                 ORDER BY event_time
                """,
                (country_code, start, end, list(importance), created_before, created_before),
            )
            return [dict(zip(_CALENDAR_COLUMNS, r)) for r in cur.fetchall()]


def read_calendar_rows_by_id(event_ids: Sequence[str]) -> dict[str, dict[str, Any]]:
    """Return calendar rows by event id, for confirming a watch item's release happened.

    Args:
        event_ids: The event ids; empty ones are ignored.

    Returns:
        Each id found mapped to its row; a pruned row is absent.
    """
    ids = [e for e in event_ids if e]
    if not ids:
        return {}
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT {', '.join(_CALENDAR_COLUMNS)} FROM economic_calendar_event "
                f"WHERE event_id = ANY(%s)",
                (ids,),
            )
            return {r[0]: dict(zip(_CALENDAR_COLUMNS, r)) for r in cur.fetchall()}


def dump_table_csv(table: str, path: str | os.PathLike[str]) -> int:
    """COPY one table to a CSV file with a header, for `backup`.

    Args:
        table: A table in `schema.TABLES`; it is interpolated into the SQL, hence the check.
        path: The file to write.

    Returns:
        The table's row count.

    Raises:
        ValueError: If `table` is not in schema.py.
    """
    if table not in schema.TABLES:
        raise ValueError(f"{table!r} is not a table in schema.py")
    with db.connection() as conn:
        with conn.cursor() as cur, open(path, "w", encoding="utf-8", newline="") as fh:
            cur.copy_expert(f"COPY {table} TO STDOUT WITH CSV HEADER", fh)
        with conn.cursor() as cur:
            cur.execute(f"SELECT count(*) FROM {table}")
            return int(cur.fetchone()[0])


# --- What ran, where, and what it cost --------------------------------------


def write_ledger(
    *,
    job_type: str,
    run_date: Any,
    status: str,
    country_iso2: str = "",
    started_at: dt.datetime | None = None,
    finished_at: dt.datetime | None = None,
    git_sha: str | None = None,
    input_tokens: int = 0,
    output_tokens: int = 0,
    spend_usd: float = 0.0,
    detail: dict[str, Any] | None = None,
    error: str | None = None,
) -> dt.datetime:
    """Record one attempt at a unit of work, with the machine and database it ran against.

    `started_at` is in the key: a caller that opens a row and closes it later passes the
    returned timestamp back, and a retry gets its own row.

    Args:
        job_type: The job, such as `etl` or `outlook`.
        run_date: The run date.
        status: The attempt's status.
        country_iso2: The country; '' for work that is not per-country.
        started_at: The attempt's start; now when None.
        finished_at: The attempt's end, or None while it runs.
        git_sha: The commit that ran.
        input_tokens: Model input tokens spent.
        output_tokens: Model output tokens spent.
        spend_usd: Model spend in US dollars.
        detail: Anything else worth keeping, stored as JSONB.
        error: The error, if the attempt failed.

    Returns:
        The attempt's `started_at`.
    """
    db.refuse_production_write("run_ledger")
    started_at = started_at or dt.datetime.now(dt.timezone.utc)
    db_host, db_name = db.where()
    with db.transaction() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO run_ledger
                  (job_type, country_iso2, run_date, started_at, finished_at,
                   status, host, db_host, db_name, git_sha, input_tokens,
                   output_tokens, spend_usd, detail, error)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (job_type, country_iso2, run_date, started_at) DO UPDATE SET
                    finished_at   = EXCLUDED.finished_at,
                    status        = EXCLUDED.status,
                    input_tokens  = EXCLUDED.input_tokens,
                    output_tokens = EXCLUDED.output_tokens,
                    spend_usd     = EXCLUDED.spend_usd,
                    detail        = EXCLUDED.detail,
                    error         = EXCLUDED.error
                """,
                (job_type, country_iso2, run_date, started_at, finished_at,
                 status, socket.gethostname(), db_host, db_name, git_sha,
                 input_tokens, output_tokens, spend_usd,
                 _json(detail or {}), error),
            )
    return started_at


def read_ledger(run_date: Any, *, every_attempt: bool = False) -> list[dict[str, Any]]:
    """Return the units of work recorded for one run date.

    Args:
        run_date: The run date.
        every_attempt: Every attempt in start order, instead of the latest per (job, country).

    Returns:
        The run_ledger rows, as dicts.
    """
    cols = ("job_type", "country_iso2", "run_date", "started_at", "finished_at",
            "status", "host", "db_host", "db_name", "git_sha", "input_tokens",
            "output_tokens", "spend_usd", "detail", "error")
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                (f"SELECT {', '.join(cols)} FROM run_ledger WHERE run_date = %s "
                 f"ORDER BY job_type, country_iso2, started_at")
                if every_attempt else
                (f"SELECT DISTINCT ON (job_type, country_iso2) {', '.join(cols)} FROM run_ledger "
                 f"WHERE run_date = %s ORDER BY job_type, country_iso2, started_at DESC"),
                (run_date,),
            )
            return [dict(zip(cols, r)) for r in cur.fetchall()]


def read_latest_ledger(job_type: str, *, country_iso2: str = "") -> dict[str, Any] | None:
    """Return the most recent ledger row of one job type.

    Args:
        job_type: The job, such as `etl`.
        country_iso2: The country; '' for work that is not per-country.

    Returns:
        The row, or None if the job never ran.
    """
    cols = ("job_type", "country_iso2", "run_date", "started_at", "finished_at",
            "status", "git_sha", "spend_usd", "detail", "error")
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT {', '.join(cols)} FROM run_ledger "
                f"WHERE job_type = %s AND country_iso2 = %s "
                f"ORDER BY run_date DESC, started_at DESC LIMIT 1",
                (job_type, country_iso2),
            )
            r = cur.fetchone()
            return dict(zip(cols, r)) if r else None


def read_diagnostics(
    *, kind: str, variant: str | None = None, country_iso2: str | None = None,
    run_date: Any = None, model: str | None = None,
) -> list[dict[str, Any]]:
    """Return the diagnostics of one kind, oldest first; each other filter applies only when given.

    Args:
        kind: The diagnostic kind, such as `scorer-calls` or `outlook-eval`.
        variant: Only this variant.
        country_iso2: Only this country.
        run_date: Only this run date.
        model: Only this model.

    Returns:
        Rows with country_iso2, run_date, kind, model, variant, payload and created_at.
    """
    cols = ("country_iso2", "run_date", "kind", "model", "variant", "payload", "created_at")
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT {", ".join(cols)} FROM snapshot_diagnostic
                 WHERE kind = %s
                   AND (%s::text IS NULL OR variant = %s)
                   AND (%s::text IS NULL OR country_iso2 = %s)
                   AND (%s::date IS NULL OR run_date = %s::date)
                   AND (%s::text IS NULL OR model = %s)
                 ORDER BY run_date, country_iso2, variant
                """,
                (kind, variant, variant, country_iso2, country_iso2, run_date, run_date, model, model),
            )
            return [dict(zip(cols, r)) for r in cur.fetchall()]


def read_latest_artifact(
    *, kind: str, mode: str = "named", country_iso2: str = "", created_before: Any = None,
) -> dict[str, Any] | None:
    """Return the newest artifact of a kind, which is how the calibration memo is found by recency.

    Args:
        kind: The artifact kind, such as `lessons`.
        mode: `named` or `masked`.
        country_iso2: The country for per-country kinds; '' otherwise.
        created_before: Only artifacts created on or before this date, so a backfill sees its own memo.

    Returns:
        content_sha256, version, model, payload and created_at, or None if there is none.
    """
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT content_sha256, version, model, payload, created_at
                  FROM llm_artifact
                 WHERE kind = %s AND mode = %s AND country_iso2 = %s
                   AND (%s::date IS NULL OR created_at < (%s::date + 1))
                 ORDER BY created_at DESC LIMIT 1
                """,
                (kind, mode, country_iso2, created_before, created_before),
            )
            r = cur.fetchone()
            if not r:
                return None
            return {"content_sha256": r[0], "version": r[1], "model": r[2],
                    "payload": r[3], "created_at": r[4]}


def write_diagnostic(
    *, country_iso2: str, run_date: Any, kind: str, model: str,
    payload: dict[str, Any], variant: str = "",
) -> None:
    """Record a measurement of the instrument rather than the country, replacing one with the same key.

    Args:
        country_iso2: The country measured.
        run_date: The run date.
        kind: The diagnostic kind, such as `scorer-calls` or `outlook-eval`.
        model: The model measured.
        payload: The measurement, stored as JSONB.
        variant: The variant within the kind; '' for none.
    """
    db.refuse_diagnostic(kind)
    with db.transaction() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO snapshot_diagnostic
                  (country_iso2, run_date, kind, model, variant, payload)
                VALUES (%s,%s,%s,%s,%s,%s)
                ON CONFLICT (country_iso2, run_date, kind, model, variant)
                DO UPDATE SET payload = EXCLUDED.payload
                """,
                (country_iso2, run_date, kind, model, variant, _json(payload)),
            )

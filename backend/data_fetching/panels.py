"""The panel stage: every roster country's World Bank panel on disk, and the `indicator_series` rows.

The weekly run calls `ensure_missing_country_panels` once, before the country loop: it rebuilds a
panel that is missing, lacks a registry column, or was fetched more than `PANEL_MAX_AGE_DAYS` ago.
`series_rows` is stored per country as its payload is assembled, and `imf_series_rows` by the IMF refresh.
"""

from __future__ import annotations

import datetime as dt
import logging
import pathlib
from collections.abc import Mapping
from typing import Any

from backend.data_fetching import panel_writer, world_bank
from backend.util import indicators as indicators_mod, roster as roster_mod, vintage
from backend.util.shapes import Economics, IndicatorSeriesRow

logger = logging.getLogger(__name__)

#: A panel fetched longer ago than this is rebuilt, so new WDI, WGI and SPI releases arrive.
PANEL_MAX_AGE_DAYS = 90


def rebuild_reason(root: pathlib.Path, iso2: str, today: dt.date) -> str | None:
    """Return why the country's panel must be rebuilt, or None when it is complete and fresh.

    A missing registry column rebuilds, so an indicator added to `INDICATOR_REGISTRY` is fetched;
    a panel with no recorded fetch date counts as due.

    Args:
        root: The panel directory.
        iso2: The country's ISO-2 code.
        today: The run date the panel's age is measured against.

    Returns:
        A short reason (missing, missing columns, no recorded fetch date, too old), or None.
    """
    part_dir = root / f"country_code={iso2}"
    if not part_dir.is_dir() or not list(part_dir.glob("*.parquet")):
        return "missing"
    try:
        import duckdb

        glob = (part_dir / "*.parquet").as_posix()
        have = {
            r[0]
            for r in duckdb.sql(
                f"SELECT column_name FROM (DESCRIBE SELECT * FROM read_parquet('{glob}'))"
            ).fetchall()
        }
    except Exception as e:
        return f"unreadable ({e.__class__.__name__})"
    missing = set(indicators_mod.ALL_INDICATORS) - have
    if missing:
        return f"missing {sorted(missing)}"
    fetched = panel_writer.read_fetched(root, iso2)
    if fetched is None:
        return "no recorded fetch date"
    age = (today - fetched).days
    if age > PANEL_MAX_AGE_DAYS:
        return f"fetched {fetched.isoformat()}, {age} days ago (over {PANEL_MAX_AGE_DAYS})"
    return None


def ensure_missing_country_panels(root: pathlib.Path,
                                  indicators: Mapping[str, str],
                                  start: int | None = None,
                                  end: int | None = None,
                                  roster: list[dict[str, Any]] | None = None,
                                  today: dt.date | None = None) -> dict[str, str]:
    """Build and write the panel of every roster country whose panel is missing, incomplete or old.

    A country whose build fails is logged and keeps its old panel; the others still run.

    Args:
        root: The panel directory (``paths.PANEL_DIR``); created if missing.
        indicators: Panel column name -> World Bank indicator code.
        start: The first year to fetch, inclusive, or None.
        end: The last year to fetch, inclusive, or None.
        roster: The countries to check, or None for ``roster.COUNTRY_ROSTER``.
        today: The run date, for the panels' age and the fetch date recorded; None is today (UTC).

    Returns:
        ``{iso2: reason}`` for every country whose panel was due, rebuilt or not.
    """
    root.mkdir(parents=True, exist_ok=True)
    today = today or dt.datetime.now(dt.timezone.utc).date()

    roster = roster or roster_mod.COUNTRY_ROSTER
    iso3_by_iso2 = roster_mod.ISO3_BY_ISO2

    due: dict[str, str] = {}
    for country in roster:
        iso2 = str(country["iso2"]).strip()
        if not iso2:
            continue
        reason = rebuild_reason(root, iso2, today)
        if reason is not None:
            due[iso2] = reason

    if not due:
        logger.info(f"All {len(roster)} countries already have parquet partitions in {root}.")
        return due

    logger.info(f"Rebuilding {len(due)} panels → {sorted(due)}")
    for iso2, reason in due.items():
        logger.info(f"[{iso2}] panel: {reason} — rebuilding.")
    for iso2 in due:
        try:
            panel = world_bank.build_country_panel(
                iso2,
                indicators,
                start=start,
                end=end,
                tidy_fetch=True,
            )

            # Merge non-WB indicators (e.g. Political Corruption Index from OWID)
            panel = panel_writer.merge_extra_indicators(panel, iso2, iso3_by_iso2)

            if panel is None or panel.empty:
                logger.info(f"[{iso2}] No rows for selected indicators — skipping write.")
                continue

            panel_writer.ingest_panel_wide(panel, iso2, root, fetched=today)
            logger.info(f"[{iso2}] Wrote panel with {panel.shape[0]} years × {panel.shape[1]} indicators.")
        except Exception as e:
            logger.error(f"[{iso2}] ERROR while backfilling panel: {e}")
    return due


def series_rows(iso2: str, econ: Economics) -> list[IndicatorSeriesRow]:
    """Every resolved indicator's full history, as `indicator_series` rows.

    The whole window, not only the latest value: a level says little on its own,
    and storing only the newest point would lose the trajectory.

    Args:
        iso2: The country's ISO-2 code.
        econ: The country's economics block (`scorer_payload.build_economics_block`).

    Returns:
        One row per (indicator, year) that holds a value, in ledger then indicator order.
    """
    rows: list[IndicatorSeriesRow] = []
    for ledger in econ["ledgers"].values():
        for ind in ledger["indicators"]:
            # The history is annual; an entry scored on the IMF's monthly value keeps its annual vintage here.
            if ind.get("freq") == "M" and "annual" not in ind:
                continue
            dated = ind.get("annual") or ind
            for point in ind.get("history") or []:
                if point.get("value") in (None, "unknown"):
                    continue
                rows.append({
                    "country_iso2": iso2,
                    "indicator_code": ind["code"],
                    "period": point["year"],
                    "as_of": dated["as_of"],
                    "as_of_scheme": dated["as_of_scheme"],
                    "value": point["value"],
                    "unit": ind.get("unit"),
                    "source": dated["source"],
                    "ledger": ind.get("ledger") or _ledger_of(ind["code"]),
                    "freq": "A",
                })
    return rows


def _ledger_of(code: str) -> str:
    """The registry's ledger for an indicator code, or an empty string."""
    return (indicators_mod.INDICATOR_REGISTRY.get(code) or {}).get("ledger", "")


def imf_series_rows(iso2: str, recent: dict[str, dict[str, Any]] | None) -> list[IndicatorSeriesRow]:
    """The IMF's sub-annual observations for one country, as `indicator_series` rows.

    Args:
        iso2: The country's ISO-2 code.
        recent: ``imf_macro_fetch.fetch_recent_indicators``'s result, keyed by display label.

    Returns:
        One row per label the registry knows that has a value and a period.
    """
    rows: list[IndicatorSeriesRow] = []
    for name, d in (recent or {}).items():
        if not isinstance(d, dict) or d.get("value") is None or not d.get("period"):
            continue
        code = indicators_mod.CODE_BY_LABEL.get(name)
        if not code:
            continue
        spec = indicators_mod.INDICATOR_REGISTRY.get(code) or {}
        rows.append({
            "country_iso2": iso2,
            "indicator_code": code,
            "period": d["period"].year,
            "as_of": d["period"],
            "as_of_scheme": vintage.SOURCE_PUBLISHED,
            "value": d["value"],
            "unit": d.get("unit") or spec.get("unit"),
            "source": d.get("source") or spec.get("source", "IMF"),
            "ledger": spec.get("ledger", ""),
            "freq": d.get("freq", "M"),
        })
    return rows

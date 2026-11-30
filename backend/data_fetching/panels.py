"""The panel stage: every roster country's World Bank panel on disk, and the `indicator_series` rows.

The weekly run calls `ensure_missing_country_panels` once, before the country loop; `series_rows`
is stored per country as its payload is assembled, and `imf_series_rows` by the IMF refresh.
"""

from __future__ import annotations

import logging
import pathlib
from collections.abc import Mapping
from typing import Any

from backend.data_fetching import panel_writer, world_bank
from backend.util import indicators as indicators_mod, roster as roster_mod, vintage
from backend.util.shapes import Economics, IndicatorSeriesRow

logger = logging.getLogger(__name__)


def _has_country_partition(root: pathlib.Path, iso2: str) -> bool:
    """True if the country's partition holds a parquet file with every registry column.

    The column check makes an indicator added to `INDICATOR_REGISTRY` rebuild the
    partition; without it the new column would never be fetched.
    """
    part_dir = root / f"country_code={iso2}"
    if not part_dir.is_dir():
        return False
    try:
        files = list(part_dir.glob("*.parquet"))
        if not files:
            return False
        import duckdb

        glob = (part_dir / "*.parquet").as_posix()
        have = {
            r[0]
            for r in duckdb.sql(
                f"SELECT column_name FROM (DESCRIBE SELECT * FROM read_parquet('{glob}'))"
            ).fetchall()
        }
        want = set(indicators_mod.ALL_INDICATORS)
        missing = want - have
        if missing:
            logger.info(f"[{iso2}] panel is missing {sorted(missing)} — rebuilding.")
            return False
        return True
    except Exception:
        return False


def ensure_missing_country_panels(root: pathlib.Path,
                                  indicators: Mapping[str, str],
                                  start: int | None = None,
                                  end: int | None = None,
                                  roster: list[dict[str, Any]] | None = None) -> None:
    """Build and write the panel of every roster country whose partition is missing or incomplete.

    A country whose build fails is logged and skipped; the others still run.

    Args:
        root: The panel directory (``paths.PANEL_DIR``); created if missing.
        indicators: Panel column name -> World Bank indicator code.
        start: The first year to fetch, inclusive, or None.
        end: The last year to fetch, inclusive, or None.
        roster: The countries to check, or None for ``roster.COUNTRY_ROSTER``.
    """
    root.mkdir(parents=True, exist_ok=True)

    roster = roster or roster_mod.COUNTRY_ROSTER
    iso3_by_iso2 = roster_mod.ISO3_BY_ISO2

    missing = []
    for country in roster:
        iso2 = str(country["iso2"]).strip()
        if not iso2:
            continue
        if not _has_country_partition(root, iso2):
            missing.append(iso2)

    if not missing:
        logger.info(f"All {len(roster)} countries already have parquet partitions in {root}.")
        return

    logger.info(f"Backfilling {len(missing)} missing panels → {missing}")
    for iso2 in missing:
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

            panel_writer.ingest_panel_wide(panel, iso2, root)
            logger.info(f"[{iso2}] Wrote panel with {panel.shape[0]} years × {panel.shape[1]} indicators.")
        except Exception as e:
            logger.error(f"[{iso2}] ERROR while backfilling panel: {e}")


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
            for point in ind.get("history") or []:
                if point.get("value") in (None, "unknown"):
                    continue
                rows.append({
                    "country_iso2": iso2,
                    "indicator_code": ind["code"],
                    "period": point["year"],
                    "as_of": ind["as_of"],
                    "as_of_scheme": ind["as_of_scheme"],
                    "value": point["value"],
                    "unit": ind.get("unit"),
                    "source": ind["source"],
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

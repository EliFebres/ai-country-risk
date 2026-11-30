"""Read a country's World Bank panel back from Parquet, for the economics block of its payload.

`news_fetching.gather` reads `panel_values` for each country the weekly run scores.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

import duckdb
import pandas as pd

from backend.util import indicators as indicators_mod
from backend.util import paths

# The writer (`panels.py`) takes the same constant, so the two cannot disagree on where the panel lives.
DATA_DIR    = paths.PANEL_DIR


def query_macro_panel(country_iso_code: str) -> pd.DataFrame:
    """Load a country's panel rows from 2000 on, ordered by year.

    Args:
        country_iso_code: The partition's code, 2 or 3 uppercase letters.

    Returns:
        The panel as a DataFrame, one row per year, with a ``year`` column.

    Raises:
        ValueError: If the code is not 2 or 3 uppercase letters.
        FileNotFoundError: If the country has no parquet file under ``DATA_DIR``.
    """
    if not (isinstance(country_iso_code, str) and country_iso_code):
        raise ValueError(f"country_iso_code must be a non-empty str, got {country_iso_code!r}")
    if not re.fullmatch(r"[A-Z]{2,3}", country_iso_code):
        raise ValueError(f"country_iso_code must be a 2- or 3-letter uppercase ISO code, got {country_iso_code!r}")

    part_dir = DATA_DIR / f"country_code={country_iso_code}"
    parquet_files = sorted(part_dir.glob("*.parquet"))

    if not parquet_files:
        raise FileNotFoundError(
            f"No parquet files found for {country_iso_code} at {part_dir}/*.parquet\n"
            f"HINTS:\n"
            f"  • Ensure writes go to {DATA_DIR}\n"
            f"  • Run backfill or confirm the country is in the roster (util/roster.py)\n"
            f"  • Check permissions / paths in your runtime environment"
        )

    # Glob form, so DuckDB reads the whole partition if it holds several files.
    parquet_glob = (part_dir / "*.parquet").as_posix()

    sql = f"""
        SELECT *
        FROM read_parquet('{parquet_glob}')
        WHERE year >= 2000
        ORDER BY year
    """
    return duckdb.sql(sql).df()


def _indicator_entry(
    df: pd.DataFrame,
    raw_col: str,
    latest_row: pd.Series,
    lookback: int,
    deltas: tuple[int, ...],
) -> dict[str, Any]:
    """One indicator's latest value, percentage changes and recent series."""
    # last `lookback` values
    series = (
        df.set_index("year")[raw_col]
          .dropna()
          .tail(lookback)
          .round(2)
          .to_dict()
    )

    delta_vals = {}
    for h in deltas:
        pct = (
            df.set_index("year")[raw_col]
              .pct_change(h, fill_method=None)
              .round(3)
              .tail(1)
              .iloc[0]
        )
        delta_vals[f"Δ{h}y"] = None if pd.isna(pct) else float(pct)

    return {
        "latest": None if pd.isna(latest_row[raw_col]) else round(float(latest_row[raw_col]), 2),
        **delta_vals,
        "series": series,
    }


def prepare_llm_payload_pretty(
    country_iso: str,
    indicators: dict[str, str],
    *,
    since: int = 2015,
    lookback: int = 10,
    deltas: tuple[int, ...] = (1, 5),
) -> dict[str, Any]:
    """Summarise a country's panel by display name: latest value, changes and recent series.

    Args:
        country_iso: The partition's code, 2 or 3 uppercase letters.
        indicators: Panel column -> source code; the keys are the columns read.
        since: The first year kept.
        lookback: How many of the latest values each series keeps.
        deltas: The horizons, in years, of the percentage changes.

    Returns:
        ``{"country", "latest_year", "indicators", "_meta"}``, indicators keyed by display name.

    Raises:
        ValueError: If an argument is out of range or the wrong type.
        FileNotFoundError: If the country has no panel.
    """
    if not (isinstance(country_iso, str) and re.fullmatch(r"[A-Z]{2,3}", country_iso)):
        raise ValueError(f"country_iso must be a 2- or 3-letter uppercase ISO code, got {country_iso!r}")
    if not (isinstance(indicators, dict) and indicators):
        raise ValueError("indicators must be a non-empty dict")
    if not all(isinstance(k, str) and k for k in indicators.keys()):
        raise ValueError(f"indicator keys must be non-empty str, got {list(indicators.keys())!r}")
    if not (isinstance(since, int) and 1900 <= since <= datetime.now().year):
        raise ValueError(f"since must be a year from 1900 to this year, got {since!r}")
    if not (isinstance(lookback, int) and lookback > 0):
        raise ValueError(f"lookback must be a positive int, got {lookback!r}")
    if not all(isinstance(h, int) and h > 0 for h in deltas):
        raise ValueError(f"deltas must contain positive ints, got {deltas!r}")

    df = query_macro_panel(country_iso)
    df = df[df.year >= since]

    latest_row  = df.tail(1).squeeze()
    latest_year = int(latest_row["year"])

    ind_payload: dict[str, dict[str, Any]] = {}
    for raw_col in indicators.keys():
        pretty_name = indicators_mod.NICE_NAME.get(raw_col, raw_col)
        ind_payload[pretty_name] = _indicator_entry(df, raw_col, latest_row, lookback, deltas)

    return {
        "country": country_iso,
        "latest_year": latest_year,
        "indicators": ind_payload,
        "_meta": {
            "units": indicators_mod.UNITS,
            "source": "World Bank",
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
            "series_lookback": lookback,
        },
    }


def panel_values(
    country_iso: str,
    *,
    since: int = 2000,
    lookback: int = 10,
) -> dict[str, dict[str, Any]]:
    """A country's panel keyed by its own column names, with the year of each value.

    The economics block joins on the registry, not on display labels, and dates
    each observation from its year (`vintage`).

    Args:
        country_iso: The partition's code, 2 or 3 uppercase letters.
        since: The first year kept.
        lookback: How many of the latest values each series keeps.

    Returns:
        ``{panel_col: {"latest", "latest_year", "series"}}`` for the columns that hold
        a value; a column with none is absent, not null.

    Raises:
        ValueError: If the code is not 2 or 3 uppercase letters.
        FileNotFoundError: If the country has no panel.
    """
    df = query_macro_panel(country_iso)
    df = df[df.year >= since]

    out: dict[str, dict[str, Any]] = {}
    for col in df.columns:
        # Numeric columns only: the partition key (`country_code`) is a column but not an observation.
        if col == "year" or not pd.api.types.is_numeric_dtype(df[col]):
            continue
        s = df.set_index("year")[col].dropna()
        if s.empty:
            continue
        s = s.tail(lookback).round(4)
        latest_year = int(s.index.max())
        out[col] = {
            "latest": float(s.loc[latest_year]),
            "latest_year": latest_year,
            "series": {int(y): float(v) for y, v in s.items()},
        }
    return out

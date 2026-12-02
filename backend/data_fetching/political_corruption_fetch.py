"""Fetch V-Dem's Political Corruption Index (0 to 1, higher is more corrupt) from Our World in Data.

The World Bank does not serve it; `panel_writer.merge_extra_indicators` adds it to each country's panel.
One download per process serves every country; any failure degrades to an empty series.
"""

from __future__ import annotations

import io
import logging
from collections.abc import Mapping
from functools import lru_cache

import pandas as pd
import requests

logger = logging.getLogger(__name__)

# Stable OWID grapher CSV (republishes V-Dem). One file, all countries/years.
OWID_CSV_URL = "https://ourworldindata.org/grapher/political-corruption-index.csv"

# Polite identification; OWID recommends sending a User-Agent.
_HEADERS = {"User-Agent": "AI-Country-Risk-Dashboard/1.0 (+political-corruption-index)"}
_TIMEOUT = 30  # seconds


@lru_cache(maxsize=1)
def _download_owid_df() -> pd.DataFrame:
    """Download the OWID CSV once per process; an empty frame on any failure."""
    try:
        resp = requests.get(OWID_CSV_URL, headers=_HEADERS, timeout=_TIMEOUT)
        resp.raise_for_status()
        df = pd.read_csv(io.StringIO(resp.text))
        logger.info("Fetched OWID Political Corruption Index CSV: %d rows.", len(df))
        return df
    except Exception as e:  # noqa: BLE001 - graceful degradation by design
        logger.warning("Could not fetch OWID Political Corruption Index CSV: %s", e)
        return pd.DataFrame()


def _value_column(df: pd.DataFrame) -> str | None:
    """Identify the corruption-value column (robust to minor OWID header changes)."""
    meta_cols = {"Entity", "Code", "Year"}
    candidates = [c for c in df.columns if c not in meta_cols and "region" not in c.lower()]
    for c in candidates:
        if "corruption" in c.lower():
            return c
    return candidates[0] if candidates else None


@lru_cache(maxsize=1)
def load_corruption_by_iso3() -> dict[str, pd.Series]:
    """Every country's Political Corruption Index series, keyed by ISO-3.

    Returns:
        ``{iso3: float Series indexed by int year}``; empty if the CSV could not be
        fetched or lacks the expected columns.
    """
    df = _download_owid_df()
    if df.empty or not {"Code", "Year"}.issubset(df.columns):
        return {}

    value_col = _value_column(df)
    if value_col is None:
        logger.warning("OWID CSV has no recognizable value column; columns=%s", list(df.columns))
        return {}

    out: dict[str, pd.Series] = {}
    work = df[["Code", "Year", value_col]].dropna(subset=["Code"])
    for iso3, grp in work.groupby("Code"):
        series = (
            grp.set_index("Year")[value_col]
               .dropna()
               .astype("float64")
        )
        # Plain int years, so the series aligns with the World Bank panel's index.
        series.index = series.index.astype(int)
        series = series[~series.index.duplicated(keep="last")].sort_index()
        out[str(iso3)] = series
    return out


def corruption_series_for_iso2(
    iso2: str,
    iso3_by_iso2: Mapping[str, str],
    *,
    max_year: int | None = None,
) -> pd.Series:
    """One country's Political Corruption Index series.

    Args:
        iso2: The country's ISO-2 code.
        iso3_by_iso2: ISO-2 -> ISO-3 (e.g. ``roster.ISO3_BY_ISO2``); OWID is keyed by ISO-3.
        max_year: Drop years after this one, or None. The panel writer passes the
            panel's latest year, so this column never advances it.

    Returns:
        A float64 Series indexed by int year; empty if the country is absent from
        OWID or the CSV could not be fetched.
    """
    iso3 = iso3_by_iso2.get(iso2)
    if not iso3:
        return pd.Series(dtype="float64")

    series = load_corruption_by_iso3().get(iso3)
    if series is None or series.empty:
        return pd.Series(dtype="float64")

    if max_year is not None:
        series = series[series.index <= int(max_year)]

    return series.astype("float64")

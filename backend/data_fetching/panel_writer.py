"""Write a country's wide World Bank panel to Parquet, with the non-World-Bank columns merged in.

Called by the panel stage (`panels.ensure_missing_country_panels`) for each panel it rebuilds.
"""

from __future__ import annotations

import pathlib
from collections.abc import Mapping

import duckdb
import pandas as pd

import backend.data_fetching.political_corruption_fetch as political_corruption_fetch


def ingest_panel_wide(panel: pd.DataFrame, country_code: str, root: pathlib.Path) -> None:
    """Write a wide panel (rows are years, columns indicators) as Parquet partitioned by country.

    The index becomes a ``year`` column and ``country_code`` the partition key;
    an in-memory DuckDB connection `COPY`s the frame under ``root``.

    Args:
        panel: A non-empty wide DataFrame indexed by year.
        country_code: The country's ISO-2 code: a column and the partition key.
        root: The output directory, created if missing.

    Raises:
        ValueError: If ``panel`` is not a non-empty DataFrame or ``country_code`` is empty.
        TypeError: If ``root`` is not a ``pathlib.Path``.
    """
    if not (isinstance(panel, pd.DataFrame) and not panel.empty):
        raise ValueError(f"panel must be a non-empty DataFrame, got {type(panel).__name__}")
    if not (isinstance(country_code, str) and country_code.strip()):
        raise ValueError(f"country_code must be a non-empty str, got {country_code!r}")
    if not isinstance(root, pathlib.Path):
        raise TypeError(f"root must be a pathlib.Path, got {type(root).__name__}")

    df: pd.DataFrame = (
        panel.reset_index(names="year")          # index → 'year'
             .assign(country_code=country_code)  # partition column
    )

    root = root.resolve()
    root.mkdir(parents=True, exist_ok=True)

    con = None
    try:
        con = duckdb.connect(":memory:")
        con.register("df", df)

        target = str(root).replace("'", "''")  # escape single quotes for SQL literal
        con.execute(
            f"""
            COPY df
            TO '{target}'
            (FORMAT PARQUET,
             PARTITION_BY ('country_code'),
             OVERWRITE_OR_IGNORE 1);
            """
        )
    finally:
        if con is not None:
            con.close()


def merge_extra_indicators(
    panel: pd.DataFrame,
    iso2: str,
    iso3_by_iso2: Mapping[str, str],
) -> pd.DataFrame:
    """Add the OWID/V-Dem Political Corruption Index to a country's panel as ``POL_CORRUPTION``.

    The series is clamped to the panel's latest year: a later corruption year would
    advance ``latest_year`` downstream and null every other indicator's latest value.

    Args:
        panel: The wide, year-indexed World Bank panel (may be empty).
        iso2: The country's ISO-2 code.
        iso3_by_iso2: ISO-2 -> ISO-3 (OWID is keyed by ISO-3).

    Returns:
        The panel with a ``POL_CORRUPTION`` column (all NA when OWID has no series);
        empty only if both the panel and the corruption series are empty.
    """
    has_panel = isinstance(panel, pd.DataFrame) and not panel.empty
    max_year = int(panel.index.max()) if has_panel else None

    series = political_corruption_fetch.corruption_series_for_iso2(
        iso2, iso3_by_iso2, max_year=max_year
    ).rename("POL_CORRUPTION")

    if not series.empty:
        if has_panel:
            return panel.join(series, how="outer").sort_index()
        return series.to_frame().sort_index()

    # No corruption data for this country: keep schema stable when we have a panel.
    if has_panel:
        panel = panel.copy()
        panel["POL_CORRUPTION"] = pd.NA
    return panel

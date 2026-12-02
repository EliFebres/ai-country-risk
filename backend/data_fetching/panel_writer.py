"""Write a country's wide World Bank panel to Parquet, with the non-World-Bank columns merged in.

Called by the panel stage (`panels.ensure_missing_country_panels`) for each panel it rebuilds. Each
partition carries a `fetched.json` beside its parquet: the day it was fetched and each column's latest year.
"""

from __future__ import annotations

import datetime as dt
import json
import pathlib
import shutil
from collections.abc import Mapping

import duckdb
import pandas as pd

import backend.data_fetching.political_corruption_fetch as political_corruption_fetch

#: The sidecar in each partition that records when the panel was fetched.
FETCHED_FILE = "fetched.json"


def read_fetched(root: pathlib.Path, country_code: str) -> dt.date | None:
    """Return the day the country's panel was fetched, or None when no readable record exists.

    Args:
        root: The panel directory.
        country_code: The partition's code.

    Returns:
        The recorded fetch date, or None.
    """
    path = root / f"country_code={country_code}" / FETCHED_FILE
    try:
        return dt.date.fromisoformat(json.loads(path.read_text(encoding="utf-8"))["fetched_at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def ingest_panel_wide(panel: pd.DataFrame, country_code: str, root: pathlib.Path,
                      fetched: dt.date | None = None) -> None:
    """Write a wide panel (rows are years, columns indicators) as Parquet partitioned by country.

    The index becomes a ``year`` column and ``country_code`` the partition key; an in-memory
    DuckDB connection `COPY`s the frame into a staging directory, which replaces the country's
    partition only once written, so a failed write keeps the old panel.

    Args:
        panel: A non-empty wide DataFrame indexed by year.
        country_code: The country's ISO-2 code: a column and the partition key.
        root: The output directory, created if missing.
        fetched: The fetch date recorded in the partition's `fetched.json`; None is today (UTC).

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
    staging = root / f".staging-{country_code}"
    shutil.rmtree(staging, ignore_errors=True)

    con = None
    try:
        con = duckdb.connect(":memory:")
        con.register("df", df)

        target = str(staging).replace("'", "''")  # escape single quotes for SQL literal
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

    latest = {str(c): int(panel[c].dropna().index.max()) for c in panel.columns if not panel[c].dropna().empty}
    new_part = staging / f"country_code={country_code}"
    (new_part / FETCHED_FILE).write_text(json.dumps({
        "fetched_at": (fetched or dt.datetime.now(dt.timezone.utc).date()).isoformat(),
        "latest_period": dict(sorted(latest.items())),
    }, indent=1), encoding="utf-8")
    part = root / f"country_code={country_code}"
    old = root / f".old-{country_code}"
    shutil.rmtree(old, ignore_errors=True)
    if part.exists():
        part.rename(old)
    new_part.rename(part)
    shutil.rmtree(old, ignore_errors=True)
    shutil.rmtree(staging, ignore_errors=True)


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

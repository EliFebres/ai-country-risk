"""Read the hand-acquired series no API serves (RSF press freedom, OECD PISA) from `curated.csv`.

`news_fetching.gather` loads one country's rows into its economics block; `curated_build` writes the file.
Every row carries its citation; `freq` and `source` come from the registry, never from the file.
"""

from __future__ import annotations

import csv
import datetime as dt
from typing import Any, NoReturn

from backend.util import indicators, paths

__all__ = ["CURATED_CSV", "CuratedFileError", "load_curated", "load_for_country", "edition_warnings"]


CURATED_CSV = paths.DATA_DIR / "curated.csv"

REQUIRED_COLUMNS = (
    "country_iso2",
    "indicator_code",
    "period",
    "value",
    "as_of",
    "source_url",
    "source_table",
    "retrieved_at",
)


class CuratedFileError(ValueError):
    """The curated file exists but a row in it cannot be trusted."""


def _fail(line_no: int, message: str) -> NoReturn:
    """Raise `CuratedFileError` naming the file and line."""
    raise CuratedFileError(f"{CURATED_CSV.name} line {line_no}: {message}")


def _parse_row(line_no: int, row: dict[str, Any]) -> tuple[str, str, int, float, dt.date]:
    """A row's (iso2, code, period, value, as_of), raising on anything malformed or uncited."""
    iso2 = (row["country_iso2"] or "").strip().upper()
    code = (row["indicator_code"] or "").strip()

    if not iso2:
        _fail(line_no, "no country_iso2")
    if code not in indicators.INDICATOR_REGISTRY:
        _fail(line_no, f"{code!r} is not in INDICATOR_REGISTRY")
    if code not in indicators.CURATED_CODES:
        _fail(
            line_no,
            f"{code!r} is fetched from {indicators.INDICATOR_REGISTRY[code]['source']}, "
            f"not curated — a curated row would shadow the real source",
        )

    try:
        period = int(str(row["period"]).strip())
    except (TypeError, ValueError):
        _fail(line_no, f"period {row['period']!r} is not a year")
    try:
        value = float(str(row["value"]).strip())
    except (TypeError, ValueError):
        _fail(line_no, f"value {row['value']!r} is not a number")
    try:
        as_of = dt.date.fromisoformat(str(row["as_of"]).strip())
    except (TypeError, ValueError):
        _fail(line_no, f"as_of {row['as_of']!r} is not an ISO date")

    if not (row["source_url"] or "").strip():
        _fail(line_no, "no source_url — a curated number without a citation "
                       "is a number nobody can check")
    return iso2, code, period, value, as_of


def load_curated(path: Any | None = None) -> dict[str, dict[str, dict[str, Any]]]:
    """Load every curated row, keyed by country then indicator code.

    A malformed row raises rather than being skipped: a skipped row leaves a file
    that loads cleanly and holds less than its author put in it.

    Args:
        path: The CSV to read, or None for ``CURATED_CSV``.

    Returns:
        ``{iso2: {code: {"value", "period", "as_of", "series", "source_url",
        "source_table", "retrieved_at"}}}``, the freshest period's value with every
        period in ``series``. Empty if the file is absent or holds only a header.

    Raises:
        CuratedFileError: On a missing column, a malformed row, an unknown indicator
            code, or a code the registry does not mark as curated.
    """
    path = path or CURATED_CSV
    try:
        handle = open(path, "r", encoding="utf-8", newline="")
    except FileNotFoundError:
        # A country with no curated rows still scores; the census names what is missing.
        return {}

    out: dict[str, dict[str, dict[str, Any]]] = {}
    with handle:
        reader = csv.DictReader(handle)
        missing = [c for c in REQUIRED_COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise CuratedFileError(
                f"{path} is missing column(s): {', '.join(missing)}"
            )

        for line_no, row in enumerate(reader, start=2):
            if not any((v or "").strip() for v in row.values()):
                continue

            iso2, code, period, value, as_of = _parse_row(line_no, row)

            slot = out.setdefault(iso2, {})
            existing = slot.get(code)
            series = existing["series"] if existing else {}
            series[period] = value

            # The freshest period wins, so a file that grows a new year does not
            # need its older rows removed.
            if existing is None or period >= existing["period"]:
                slot[code] = {
                    "value": value,
                    "period": period,
                    "as_of": as_of.isoformat(),
                    "series": series,
                    "source_url": (row["source_url"] or "").strip(),
                    "source_table": (row["source_table"] or "").strip(),
                    "retrieved_at": (row["retrieved_at"] or "").strip(),
                }
            else:
                existing["series"] = series

    return out


def edition_warnings(today: dt.date, curated: dict[str, dict[str, dict[str, Any]]] | None = None) -> list[str]:
    """Return one line per hand-built series whose stored edition is behind the registry's or whose next is due.

    Args:
        today: The run date.
        curated: `load_curated`'s result; None reads the file.

    Returns:
        The warning lines, empty when every series is current.
    """
    curated = load_curated() if curated is None else curated
    out: list[str] = []
    for code, ed in indicators.CURATED_EDITIONS.items():
        periods = [rows[code]["period"] for rows in curated.values() if code in rows]
        stored = max(periods) + ed["period_offset"] if periods else None
        due = dt.date.fromisoformat(ed["next_due"]) if ed.get("next_due") else None
        if stored is None or stored < ed["expected"]:
            out.append(f"[editions] {code}: the stored edition is {stored}, the latest published is "
                       f"{ed['expected']}: rebuild it (operations.md, refreshing the hand-built inputs)")
        elif due is not None and today >= due:
            out.append(f"[editions] {code}: edition {ed['next']} was due {due.isoformat()}, the stored edition is "
                       f"{stored}: rebuild it and raise CURATED_EDITIONS")
    return out


def load_for_country(iso2: str, path: Any | None = None) -> dict[str, dict[str, Any]]:
    """One country's curated rows, in the shape the economics block reads.

    Args:
        iso2: The country's ISO-2 code, any case.
        path: The CSV to read, or None for ``CURATED_CSV``.

    Returns:
        ``{code: row}`` as in `load_curated`; empty if the country has none.

    Raises:
        CuratedFileError: If the file holds a malformed row.
    """
    return load_curated(path).get((iso2 or "").upper(), {})

"""Acquire RSF's press-freedom scores and the OECD's PISA means, with citations, into `curated.csv`.

Run by hand when a new index lands (RSF each May, PISA each round); the file is committed as data.
Each source is checked against its own printed figures, and any failed check stops the write. The
OECD refuses scripted downloads, so its statlink spreadsheet is saved from a browser and passed in:

    python -m backend.data_fetching.curated_build [--pisa-xlsx <path to the statlink .xlsx>]
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import pathlib
import sys
import urllib.request
from typing import Any

from backend.util import roster as roster_mod, paths

__all__ = ["build", "fetch_rsf", "fetch_pisa"]


UA = {"User-Agent": "Mozilla/5.0 (compatible; ai-country-risk/2.0)"}

OUT_PATH = paths.DATA_DIR / "curated.csv"

COLUMNS = (
    "country_iso2",
    "indicator_code",
    "period",
    "value",
    "as_of",
    "source_url",
    "source_table",
    "retrieved_at",
)


# --- RSF --------------------------------------------------------------------

RSF_CSV_URL = "https://rsf.org/sites/default/files/import_classement/{year}.csv"
RSF_INDEX_URL = "https://rsf.org/en/index"

# From 2022, the first edition under RSF's current methodology: an earlier score is a different instrument.
RSF_YEARS = (2022, 2023, 2024, 2025, 2026)

# The index published in May of year N assesses calendar year N-1.
RSF_PERIOD_OFFSET = -1

# RSF publishes on World Press Freedom Day.
RSF_PUBLICATION = (5, 3)

RSF_SPOT_CHECKS = {
    # Checked against the RSF index page and Wikipedia's World Press Freedom
    # Index table (retrieved 2026-09-22), where all six compared agreed exactly.
    2026: {"NOR": 92.72, "PRT": 83.71, "DEU": 82.17, "USA": 62.61},
}


def _get(url: str) -> bytes:
    """The body of one GET, with the builder's User-Agent."""
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def fetch_rsf(years: tuple[int, ...] = RSF_YEARS) -> dict[str, dict[int, float]]:
    """Read every roster country's RSF score from each index year's CSV.

    Args:
        years: The index years to read.

    Returns:
        ``{iso3: {period_year: score}}`` for every roster country (empty where RSF has none),
        the period being the calendar year the index assesses.

    Raises:
        ValueError: If a year's file has no rows or no score column, a score is
            outside 0 to 100, or a spot check fails.
    """
    wanted = {c["iso3"]: c["iso2"] for c in roster_mod.COUNTRY_ROSTER}
    out: dict[str, dict[int, float]] = {iso3: {} for iso3 in wanted}

    for year in years:
        raw = _get(RSF_CSV_URL.format(year=year))
        text = raw.decode("utf-8-sig", errors="replace")
        if text.count(";") < 100:
            text = raw.decode("latin-1")
        rows = list(csv.DictReader(io.StringIO(text), delimiter=";"))
        if not rows:
            raise ValueError(f"RSF {year}: no rows")

        score_col = next(
            (k for k in rows[0] if k and k.strip().lower().startswith("score")), None
        )
        if not score_col:
            raise ValueError(f"RSF {year}: no score column in {list(rows[0])}")

        period = year + RSF_PERIOD_OFFSET
        found = 0
        for row in rows:
            iso3 = (row.get("ISO") or "").strip()
            if iso3 not in wanted:
                continue
            raw_score = (row.get(score_col) or "").strip().replace(",", ".")
            if not raw_score:
                continue
            score = float(raw_score)
            if not 0.0 <= score <= 100.0:
                raise ValueError(f"RSF {year} {iso3}: score {score} outside 0-100")
            out[iso3][period] = score
            found += 1

        print(f"  RSF {year} (period {period}): {found}/{len(wanted)} roster countries")

        for iso3, expected in RSF_SPOT_CHECKS.get(year, {}).items():
            got = out[iso3].get(period)
            if got is None or abs(got - expected) > 0.005:
                raise ValueError(
                    f"RSF {year} {iso3}: expected {expected}, read {got}. "
                    f"The file has changed shape — do not write the result."
                )

    missing = [iso3 for iso3, series in out.items() if not series]
    if missing:
        print(f"  RSF: no score at all for {missing}")
    return out


# --- PISA -------------------------------------------------------------------

# The statlink attached to the Executive Summary of PISA 2025 Results Volume I (Version 1, 2026-09-08).
# Table I.1 is the OECD's own snapshot of mean performance.
PISA_XLSX_URL = "https://stat.link/z1xqot"
PISA_SHEET = "Table I.1"
PISA_SOURCE_URL = (
    "https://www.oecd.org/en/publications/2026/09/pisa-2025-results-volume-i_5265bfb1.html"
)
PISA_SOURCE_TABLE = (
    "PISA 2025 Results (Volume I), Table I.1 — Snapshot of performance in "
    "science, reading, mathematics and computational problem-solving (statlink https://stat.link/z1xqot)"
)

PISA_ROUND = 2025
PISA_PUBLISHED = dt.date(2026, 9, 8)

# Which column of Table I.1 holds each domain's mean score: the order changes between rounds. The
# score is the mean of these three; computational problem-solving, new in 2025, is not in it.
PISA_COLUMNS = {"mathematics": 3, "reading": 2, "science": 1}

# The OECD averages printed in the same table: a reshaped sheet or a misread column stops matching them.
PISA_OECD_AVERAGE = {
    "mathematics": 463.02078,
    "reading": 460.94416,
    "science": 481.90834,
}

# (mathematics, reading, science), as Table I.1 prints them.
PISA_SPOT_CHECKS = {
    "Singapore": (562.89748, 534.90002, 559.85056),
    "Portugal": (459.94304, 462.02744, 481.71602),
}

# The count of country/economy rows Table I.1 holds with all three domains, excluding the OECD
# average row and the title and footnote rows around it (Uzbekistan sat science only).
PISA_EXPECTED_ROWS = 90

# OECD/PISA names to roster ISO-2. Names not here are economies outside the
# roster; roster countries not here did not sit PISA 2025 and stay absent.
PISA_NAME_TO_ISO2 = {
    "Australia": "AU", "Austria": "AT", "Belgium": "BE", "Brazil": "BR",
    "Canada": "CA", "Chile": "CL", "Chinese Taipei": "TW", "Colombia": "CO",
    "Czech Republic": "CZ", "Czechia": "CZ", "Denmark": "DK", "Finland": "FI",
    "France": "FR", "Germany": "DE", "Greece": "GR", "Hong Kong (China)": "HK",
    "Hungary": "HU", "Indonesia": "ID", "Ireland": "IE", "Israel": "IL",
    "Italy": "IT", "Japan": "JP", "Korea": "KR", "Malaysia": "MY",
    "Mexico": "MX", "Netherlands": "NL", "New Zealand": "NZ", "Norway": "NO",
    "Peru": "PE", "Philippines": "PH", "Poland": "PL", "Portugal": "PT",
    "Qatar": "QA", "Saudi Arabia": "SA", "Singapore": "SG", "Spain": "ES",
    "Sweden": "SE", "Switzerland": "CH", "Thailand": "TH", "Türkiye": "TR",
    "Turkiye": "TR", "United Arab Emirates": "AE", "United Kingdom": "GB",
    "United States": "US",
}

# China sat PISA 2025 as a four-province sample (B-S-J-Z), which is not the country: excluded explicitly.
PISA_EXCLUDED = {"CN"}


PisaRow = tuple[str, float, float, float]


def _clean_pisa_name(value: Any) -> str | None:
    """A Table I.1 row name without its footnote stars, or None if the cell holds no text."""
    if not isinstance(value, str):
        return None
    name = value.strip().rstrip("*").strip()
    return name or None


def _read_pisa_rows(frame: Any) -> tuple[list[PisaRow], tuple[float, float, float] | None]:
    """Table I.1's country rows (name, maths, reading, science) and its OECD average row."""
    rows: list[PisaRow] = []
    averages: tuple[float, float, float] | None = None

    for i in range(len(frame)):
        name = _clean_pisa_name(frame.iloc[i, 0])
        if not name:
            continue
        try:
            maths = float(frame.iloc[i, PISA_COLUMNS["mathematics"]])
            reading = float(frame.iloc[i, PISA_COLUMNS["reading"]])
            science = float(frame.iloc[i, PISA_COLUMNS["science"]])
        except (TypeError, ValueError):
            continue
        # `float(nan)` succeeds: without this a title or footnote row reads as a phantom country.
        if any(v != v for v in (maths, reading, science)):
            continue
        if name == "OECD average":
            averages = (maths, reading, science)
            continue
        rows.append((name, maths, reading, science))
    return rows, averages


def _check_pisa(rows: list[PisaRow], averages: tuple[float, float, float] | None) -> None:
    """Raise unless the averages, the row count, the domains' distinctness and the spot checks hold."""
    if averages is None:
        raise ValueError("PISA: the OECD average row was not found in Table I.1")
    for domain, got, expected in zip(
        ("mathematics", "reading", "science"), averages, PISA_OECD_AVERAGE.values()
    ):
        if abs(got - expected) > 0.01:
            raise ValueError(
                f"PISA: OECD average for {domain} reads {got}, the published "
                f"figure is {expected}. The sheet has changed — do not write."
            )

    if len(rows) != PISA_EXPECTED_ROWS:
        raise ValueError(
            f"PISA: read {len(rows)} country rows, expected {PISA_EXPECTED_ROWS}. "
            f"A step that silently drops rows leaves a file that loads cleanly "
            f"and is wrong."
        )

    maths_col = [r[1] for r in rows]
    reading_col = [r[2] for r in rows]
    science_col = [r[3] for r in rows]
    if maths_col == reading_col or reading_col == science_col or maths_col == science_col:
        raise ValueError(
            "PISA: two domain columns are identical — one has been copied over "
            "another."
        )

    by_name = {r[0]: r[1:] for r in rows}
    for name, expected in PISA_SPOT_CHECKS.items():
        got = by_name.get(name)
        if got is None:
            raise ValueError(f"PISA: spot-check country {name!r} is missing")
        for domain, e, g in zip(("maths", "reading", "science"), expected, got):
            if e is not None and abs(g - e) > 0.01:
                raise ValueError(f"PISA {name} {domain}: expected {e}, read {g}")


def fetch_pisa(xlsx: pathlib.Path | None = None) -> dict[str, dict[str, float]]:
    """Read every roster country's PISA means from Table I.1 of `PISA_ROUND`, after checking the table.

    Args:
        xlsx: The statlink spreadsheet saved locally; None downloads `PISA_XLSX_URL`.

    Returns:
        ``{iso2: {"mean", "mathematics", "reading", "science"}}``, rounded to 2 places;
        a roster country that did not sit the round is absent.

    Raises:
        ValueError: If the OECD averages, the row count, the spot checks, the
            column-distinctness check or a score's plausibility fail.
    """
    import pandas as pd

    raw = xlsx.read_bytes() if xlsx is not None else _get(PISA_XLSX_URL)
    frame = pd.read_excel(io.BytesIO(raw), sheet_name=PISA_SHEET, header=None)

    rows, averages = _read_pisa_rows(frame)
    _check_pisa(rows, averages)

    out: dict[str, dict[str, float]] = {}
    for name, maths, reading, science in rows:
        iso2 = PISA_NAME_TO_ISO2.get(name)
        if not iso2 or iso2 in PISA_EXCLUDED:
            continue
        for domain, v in (("maths", maths), ("reading", reading), ("science", science)):
            if not 200.0 <= v <= 700.0:
                raise ValueError(f"PISA {name} {domain}: {v} is not a plausible score")
        out[iso2] = {
            "mean": round((maths + reading + science) / 3, 2),
            "mathematics": round(maths, 2),
            "reading": round(reading, 2),
            "science": round(science, 2),
        }

    roster = {c["iso2"] for c in roster_mod.COUNTRY_ROSTER}
    absent = sorted(roster - set(out))
    print(f"  PISA {PISA_ROUND}: {len(out)}/{len(roster)} roster countries")
    print(f"  PISA {PISA_ROUND}: absent, left absent rather than substituted: {absent}")
    return out


# --- writing ----------------------------------------------------------------


def build(out_path: Any = None, pisa_xlsx: pathlib.Path | None = None) -> int:
    """Acquire both series and write `curated.csv`; its printed lines are the command's output.

    Args:
        out_path: The CSV to write, or None for ``OUT_PATH``.
        pisa_xlsx: PISA's statlink spreadsheet saved locally; None downloads it.

    Returns:
        The number of rows written.

    Raises:
        ValueError: If a source fails its checks (nothing is written).
    """
    out_path = out_path or OUT_PATH
    retrieved = dt.date.today().isoformat()
    rows: list[dict[str, Any]] = []

    print("Reporters Without Borders — World Press Freedom Index")
    rsf = fetch_rsf()
    iso2_by_iso3 = {c["iso3"]: c["iso2"] for c in roster_mod.COUNTRY_ROSTER}
    for iso3, series in sorted(rsf.items()):
        for period, score in sorted(series.items()):
            index_year = period - RSF_PERIOD_OFFSET
            rows.append({
                "country_iso2": iso2_by_iso3[iso3],
                "indicator_code": "RSF.PRESS.SCORE",
                "period": period,
                "value": round(score, 2),
                "as_of": dt.date(index_year, *RSF_PUBLICATION).isoformat(),
                "source_url": RSF_CSV_URL.format(year=index_year),
                "source_table": (
                    f"RSF World Press Freedom Index {index_year}, global score "
                    f"column (0-100, higher = freer); assesses calendar year "
                    f"{period}. Index page: {RSF_INDEX_URL}"
                ),
                "retrieved_at": retrieved,
            })

    print("\nOECD — PISA")
    pisa = fetch_pisa(pisa_xlsx)
    for iso2, scores in sorted(pisa.items()):
        rows.append({
            "country_iso2": iso2,
            "indicator_code": "OECD.PISA.MEAN",
            "period": PISA_ROUND,
            "value": scores["mean"],
            "as_of": PISA_PUBLISHED.isoformat(),
            "source_url": PISA_SOURCE_URL,
            "source_table": (
                f"{PISA_SOURCE_TABLE}; mean of mathematics {scores['mathematics']}, "
                f"reading {scores['reading']}, science {scores['science']}"
            ),
            "retrieved_at": retrieved,
        })

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    print(f"\nWrote {len(rows)} rows to {out_path}")
    return len(rows)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pisa-xlsx", type=pathlib.Path, default=None,
                    help="PISA's statlink spreadsheet saved from a browser (the OECD refuses scripted downloads)")
    sys.exit(0 if build(pisa_xlsx=ap.parse_args().pisa_xlsx) else 1)

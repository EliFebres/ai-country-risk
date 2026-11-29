"""The panel stage: every roster country's World Bank panel on disk, and the
rows `indicator_series` keeps from it and from the IMF's sub-annual refresh.

The weekly run calls `ensure_missing_country_panels` once, before the country
loop; `series_rows` is stored per country as its scoring payload is assembled,
and `imf_series_rows` by the run's IMF refresh.
"""

import pathlib
from typing import Dict, List, Optional

from backend.data_fetching import panel_writer, world_bank
from backend.util import indicators as indicators_mod, roster as roster_mod, vintage


def _has_country_partition(root: pathlib.Path, iso2: str) -> bool:
    """
    Return True if a partition dir like country_code=XX exists, has at least one
    .parquet file, AND holds every column the registry currently expects.

    The column check is the part that matters. Adding an indicator to
    `INDICATOR_REGISTRY` used to be silent: the partition existed, so it was
    never rebuilt, so the new column never appeared, so the indicator resolved
    to nothing forever while the registry said it was expected. A registry entry
    nothing fetches is exactly the kind of writer-with-no-consumer this codebase
    keeps producing.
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
            print(f"[{iso2}] panel is missing {sorted(missing)} — rebuilding.")
            return False
        return True
    except Exception:
        return False


def ensure_missing_country_panels(root: pathlib.Path,
                                  indicators: dict,
                                  start: int | None = None,
                                  end: int | None = None,
                                  roster: Optional[List[Dict]] = None) -> None:
    """
    Make sure every country in roster_mod.COUNTRY_ROSTER has a partition under root.
    Only (re)build and write partitions that are missing or empty.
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
        print(f"All {len(roster)} countries already have parquet partitions in {root}.")
        return

    print(f"Backfilling {len(missing)} missing panels → {missing}")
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
                print(f"[{iso2}] No rows for selected indicators — skipping write.")
                continue

            panel_writer.ingest_panel_wide(panel, iso2, root)
            print(f"[{iso2}] Wrote panel with {panel.shape[0]} years × {panel.shape[1]} indicators.")
        except Exception as e:
            print(f"[{iso2}] ERROR while backfilling panel: {e}")


def series_rows(iso2: str, econ: Dict) -> List[Dict]:
    """Every resolved indicator's full history, shaped for `indicator_series`.

    The whole five-year window rather than only the latest value: a level says
    almost nothing on its own, and storing only the newest point would make the
    trajectory unrecoverable from the record.
    """
    rows: List[Dict] = []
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
    return (indicators_mod.INDICATOR_REGISTRY.get(code) or {}).get("ledger", "")


def imf_series_rows(iso2: str, recent: Dict) -> List[Dict]:
    """Sub-annual IMF observations, shaped for `indicator_series`."""
    rows: List[Dict] = []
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

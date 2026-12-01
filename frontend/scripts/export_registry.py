"""Write the backend's indicator registry and market asset list as JSON for the frontend.

Run from the repo root: python frontend/scripts/export_registry.py
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.data_fetching.market_config import PRICE_ASSETS  # noqa: E402
from backend.util.indicators import INDICATOR_REGISTRY  # noqa: E402

LIB = ROOT / "frontend" / "app" / "lib"

#: The short code a vintage is written with (`WGI 2025`), per `indicator_series.source`.
SOURCE_CODES = {
    "IMF": "IMF",
    "OECD PISA": "PISA",
    "RSF World Press Freedom Index": "RSF",
    "V-Dem via OWID": "VDEM",
    "World Bank SPI": "SPI",
    "World Bank WDI": "WDI",
    "World Bank WGI": "WGI",
}


def indicators() -> dict[str, dict[str, object]]:
    """Return each indicator's display fields, keyed by its code, in registry order."""
    return {
        code: {
            "label": spec["label"],
            # The label without its bracketed unit: "Inflation", "Rule of law".
            "name": spec["label"].split(" (")[0],
            "unit": spec["unit"],
            "ledger": spec["ledger"],
            "scored": bool(spec["scored"]),
        }
        for code, spec in INDICATOR_REGISTRY.items()
    }


def markets() -> list[dict[str, object]]:
    """Return the assets the price loop tracks, in display order."""
    return [
        {
            "symbol": asset["symbol"],
            "label": asset["label"],
            "asset_class": asset["asset_class"],
            "is_yield": asset["is_yield"],
            "sort_order": order,
        }
        for order, asset in enumerate(PRICE_ASSETS)
    ]


def write(name: str, data: object) -> None:
    """Write one JSON file into the frontend's lib folder."""
    (LIB / name).write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    write("indicators.json", {"sources": SOURCE_CODES, "indicators": indicators()})
    write("markets.json", markets())

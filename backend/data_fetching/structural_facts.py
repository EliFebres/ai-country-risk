"""Each country's structural facts (region, income group, monetary regime), read first by the scorer.

Region and income group are fetched from the World Bank (it revises them); the regime is declared
in `roster.MONETARY_REGIME`. The weekly run reads the stored JSON; this command rewrites it:

    python -m backend.data_fetching.structural_facts
"""

from __future__ import annotations

import json
import urllib.request
from typing import Any

from backend.util import roster, paths

__all__ = ["FACTS_PATH", "fetch", "load", "for_country"]


FACTS_PATH = paths.DATA_DIR / "structural_facts.json"

WB_COUNTRY_URL = "https://api.worldbank.org/v2/country?format=json&per_page=400"

SOURCE_NOTE = (
    "Region and income group: World Bank country classifications, "
    "https://api.worldbank.org/v2/country. Monetary regime: declared in "
    "backend/util/roster.py::MONETARY_REGIME."
)

# Countries the World Bank does not classify, each with its reason, so the gap is not read as an error.
FALLBACKS: dict[str, dict[str, str]] = {
    "TW": {
        "region": "East Asia & Pacific",
        "income_group": "High income",
        "classification_source": (
            "not a World Bank member; region and income group assigned here to "
            "match the World Bank's own categories for comparable economies"
        ),
    },
}


def fetch(out_path: Any = None) -> dict[str, dict[str, Any]]:
    """Fetch region and income group, merge the declared regime, and write the JSON.

    Its two printed lines are the command's own output.

    Args:
        out_path: The JSON file to write, or None for ``FACTS_PATH``.

    Returns:
        ``{iso2: facts}`` for every roster country, as written under ``"countries"``.

    Raises:
        ValueError: If the endpoint's answer has the wrong shape, or a roster country
            has no declared regime, or is neither classified nor in ``FALLBACKS``.
    """
    out_path = out_path or FACTS_PATH

    req = urllib.request.Request(
        WB_COUNTRY_URL, headers={"User-Agent": "ai-country-risk/2.0"}
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        body = json.loads(r.read())
    if not isinstance(body, list) or len(body) < 2:
        raise ValueError("World Bank country endpoint returned an unexpected shape")

    wb = {c["iso2Code"]: c for c in body[1] if c.get("iso2Code")}

    facts: dict[str, dict[str, Any]] = {}
    missing = []
    for entry in roster.COUNTRY_ROSTER:
        iso2 = entry["iso2"]
        regime = roster.MONETARY_REGIME.get(iso2)
        if regime is None:
            raise ValueError(
                f"{iso2} has no entry in roster.MONETARY_REGIME. A country "
                f"whose monetary regime is unstated has its whole payload read "
                f"against a guess."
            )

        row = wb.get(iso2)
        if row and (row.get("region") or {}).get("value") not in (None, "", "Aggregates"):
            region = row["region"]["value"]
            income = (row.get("incomeLevel") or {}).get("value") or "unknown"
            source = "World Bank country classification"
        elif iso2 in FALLBACKS:
            region = FALLBACKS[iso2]["region"]
            income = FALLBACKS[iso2]["income_group"]
            source = FALLBACKS[iso2]["classification_source"]
            missing.append(iso2)
        else:
            raise ValueError(
                f"{iso2} is not in the World Bank country endpoint and has no "
                f"declared fallback. Add one to FALLBACKS with its reason."
            )

        facts[iso2] = {
            "name": entry["name"],
            "tier": entry["tier"],
            "region": region,
            "income_group": income,
            "classification_source": source,
            **regime,
        }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps({"_source": SOURCE_NOTE, "countries": facts}, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    print(f"Wrote structural facts for {len(facts)} countries to {out_path}")
    if missing:
        print(f"  used the declared fallback for: {missing}")
    return facts


def load(path: Any = None) -> dict[str, dict[str, Any]]:
    """Read the stored facts of every country.

    Args:
        path: The JSON file to read, or None for ``FACTS_PATH``.

    Returns:
        ``{iso2: facts}``; empty if the file is absent.
    """
    path = path or FACTS_PATH
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("countries", {})
    except FileNotFoundError:
        return {}


def for_country(iso2: str, path: Any = None) -> dict[str, Any] | None:
    """One country's structural facts.

    Args:
        iso2: The country's ISO-2 code, any case.
        path: The JSON file to read, or None for ``FACTS_PATH``.

    Returns:
        The country's facts, or None if it has none stored.
    """
    return load(path).get((iso2 or "").upper())


if __name__ == "__main__":
    fetch()

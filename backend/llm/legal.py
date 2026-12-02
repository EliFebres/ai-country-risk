"""The sanctions badge: whether a country is non-investable, read from
`legal_restrictions.yaml` beside this file. Recorded beside each score by the
scorer; it never alters the score.
"""

from __future__ import annotations

import logging
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# --- The sanctions / investability rules ---
try:
    import yaml  # PyYAML
except Exception:  # without PyYAML the badge is simply not rendered
    yaml = None

LEGAL_RULES_PATH = Path(__file__).with_name("legal_restrictions.yaml")


@lru_cache(maxsize=1)
def _load_legal_rules_index() -> dict[str, dict[str, Any]]:
    """Return the YAML's entries indexed by upper-case iso2 (or code).

    Any failure (PyYAML missing, file missing or malformed) logs a warning and
    returns no rules, so a broken file silently disables the badge for every country.
    """
    if yaml is None:
        logger.warning("PyYAML not installed; legal gate disabled.")
        return {}
    try:
        with open(LEGAL_RULES_PATH, "r", encoding="utf-8") as f:
            y = yaml.safe_load(f) or {}
        entries = y.get("entries") or []
        idx: dict[str, dict[str, Any]] = {}
        for e in entries:
            key = (e.get("iso2") or e.get("code") or "").upper()
            if key:
                idx[key] = e
        return idx
    except Exception as exc:
        logger.warning("Failed to load legal_restrictions.yaml: %s", exc)
        return {}


def _parse_iso_date(s: str | None) -> date:
    """Return the date at the start of `s`, or `date.min` when it is empty or unreadable."""
    if not s:
        return date.min
    try:
        return datetime.fromisoformat(s[:10]).date()
    except Exception:
        return date.min


def legal_badge(iso2: str | None, as_of: date | None = None) -> dict[str, Any] | None:
    """Return the non-investability badge for a country, or None.

    Observation only: the legal fact and the risk reading are two statements, so
    the badge is recorded beside the score and alters nothing.

    Args:
        iso2: The country's ISO2 code; None or empty gives None.
        as_of: The date the badge is read at (the week scored); defaults to today, local time.

    Returns:
        `{"name", "rule", "sources", "effective_from"}` when a prohibition rule for
        the country is in effect on `as_of`, else None (also when the rules file
        failed to load).
    """
    if not iso2:
        return None
    entry = _load_legal_rules_index().get(iso2.upper())
    if not entry:
        return None
    if (entry.get("trigger") or {}).get("set_score_1_0") is not True:
        return None
    effective = _parse_iso_date(entry.get("effective_from"))
    if (as_of or date.today()) < effective:
        return None
    return {
        "name": entry.get("name") or iso2,
        "rule": entry.get("rule") or "Sanctions investability prohibition",
        "sources": entry.get("sources") or [],
        "effective_from": effective.isoformat(),
    }

"""The sanctions badge: whether a country is non-investable, read from
`legal_restrictions.yaml` beside this file."""
import logging
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Dict, Optional

logger = logging.getLogger(__name__)

# -------------------------
# The sanctions / investability rules
# -------------------------
try:
    import yaml  # PyYAML
except Exception:  # graceful degrade: the badge is simply not rendered
    yaml = None

LEGAL_RULES_PATH = Path(__file__).with_name("legal_restrictions.yaml")


@lru_cache(maxsize=1)
def _load_legal_rules_index() -> Dict[str, Dict]:
    """Load YAML and return a dict index by iso2 OR code."""
    if yaml is None:
        logger.warning("PyYAML not installed; legal gate disabled.")
        return {}
    try:
        with open(LEGAL_RULES_PATH, "r", encoding="utf-8") as f:
            y = yaml.safe_load(f) or {}
        entries = y.get("entries") or []
        idx: Dict[str, Dict] = {}
        for e in entries:
            key = (e.get("iso2") or e.get("code") or "").upper()
            if key:
                idx[key] = e
        return idx
    except Exception as exc:
        logger.warning("Failed to load legal_restrictions.yaml: %s", exc)
        return {}

def _parse_iso_date(s: Optional[str]) -> date:
    if not s:
        return date.min
    try:
        return datetime.fromisoformat(s[:10]).date()
    except Exception:
        return date.min


def legal_badge(iso2: Optional[str], as_of: Optional[date] = None) -> Optional[Dict]:
    """Return the non-investability badge for a country, or None.

    **Observation only.** This used to overwrite the model's score with 1.0, so
    Russia's rating was a constant and carried no information: the same number
    whether the week held a mobilisation or nothing at all. The legal fact and
    the risk reading are two different statements, and collapsing them threw the
    second one away.

    The badge is now recorded beside the score and alters nothing. The prompt
    says so explicitly, so the model knows the rating is the whole of its answer.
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

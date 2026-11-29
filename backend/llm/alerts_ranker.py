"""
Global news-alert ranking for the front-end "AI Alerts" table.

The per-country pipeline already picks each country's Top-3 articles. This module
pools those across all countries and asks the LLM to rank them **relative to each
other** by importance to the GLOBAL economy, tagging each with one fixed topic
(``ALERT_TOPICS``) and one severity label (``ALERT_SEVERITIES``). Only the global
top-N are returned for storage in the ``news_alert`` table.

Mirrors the structured-output conventions of ``calendar_ranker.rank_calendar_events``:
``ChatOpenAI(...).with_structured_output(schema, strict=True)`` driven by the
``ALERTS_RANK_PROMPT`` / ``ALERTS_RANK_SCHEMA`` defined below.

Graceful degradation by design: missing key, network, or schema errors log a
warning and return ``[]`` so the surrounding run is never blocked.
"""

import os
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from backend.util import env, usage
env.load()

from langchain_core.messages import SystemMessage

from backend.llm import client, prompt_files

logger = logging.getLogger(__name__)

#: The ranker's model with its request parameters, from `models.MODELS`.
DEFAULT_SPEC = client.spec_for("alert_ranker")
MAX_OUTPUT_TOKENS = client.max_tokens_for("alert_ranker")

# Cap how much summary text reaches the prompt (keeps the single call bounded).
_SUMMARY_CHARS = 300

# Global news-alert ranking: after the per-country loop pools every country's
# Top-3 articles, the LLM ranks them by importance to the global economy and
# only the top-N are persisted to the `news_alert` table each run.
ALERTS_TOP_N: int = 30


# ---------------------------------------------------------------------------
# Global news-alert ranking
# Used by ai/alerts_ranker.py to rank each run's pooled Top-3 country articles
# by importance to the GLOBAL economy, tagging a fixed topic + severity label.
# NOTE: literal braces inside JSON examples are escaped as {{ }} for .format().
# ---------------------------------------------------------------------------

# Fixed topic taxonomy. The model MUST pick exactly one of these per alert
# (enforced as an enum in ALERTS_RANK_SCHEMA). "Macro" covers monetary policy.
ALERT_TOPICS = [
    "Conflict",
    "Sanctions",
    "Macro",
    "Politics",
    "Trade",
    "Energy",
    "Security",
    "Markets",
]

# Fixed severity labels (enum in ALERTS_RANK_SCHEMA), AI-judged per alert.
ALERT_SEVERITIES = ["Critical", "Caution", "Watch"]


ALERTS_RANK_PROMPT = prompt_files.load("alerts_ranker").strip()


ALERTS_RANK_SCHEMA: Dict = {
    "title": "GlobalNewsAlertRanking",
    "description": "Per-article global-economy importance, fixed topic + severity, and a short rationale.",
    "type": "object",
    "properties": {
        "alerts": {
            "title": "Alerts",
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id":         {"type": "string"},
                    "importance": {"type": "number", "minimum": 0, "maximum": 1},
                    "topic":      {"type": "string", "enum": ALERT_TOPICS},
                    "severity":   {"type": "string", "enum": ALERT_SEVERITIES},
                    "rationale":  {"type": "string", "maxLength": 200},
                },
                "required": ["id", "importance", "topic", "severity", "rationale"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["alerts"],
    "additionalProperties": False,
}


def _published_iso(published_at: Any) -> str:
    """Best-effort 'YYYY-MM-DD' for the prompt (accepts datetime or string)."""
    if isinstance(published_at, datetime):
        return published_at.strftime("%Y-%m-%d")
    if isinstance(published_at, str):
        return published_at[:10]
    return ""


def _compact(articles: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    """Reduce pooled articles to the minimal fields the model needs to rank them."""
    out: List[Dict[str, str]] = []
    for a in articles:
        rid = a.get("_rank_id")
        if not rid:
            continue
        summary = (a.get("summary") or "").strip()
        out.append({
            "id": rid,
            "country": (a.get("country_name") or a.get("country_iso2") or "").strip(),
            "source": (a.get("source") or "").strip(),
            "published_at": _published_iso(a.get("published_at")),
            "title": (a.get("title") or "").strip(),
            "summary": summary[:_SUMMARY_CHARS],
        })
    return out


def rank_global_alerts(
    articles: List[Dict[str, Any]],
    *,
    top_n: Optional[int] = None,
    spec: client.ModelSpec = DEFAULT_SPEC,
    meter: Optional[usage.Meter] = None,
    api_key: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Rank pooled country articles by importance to the global economy.

    The whole pool is ranked in a SINGLE LLM call so the comparison is truly
    global (every article scored against every other). Each article is tagged
    with one ``ALERT_TOPICS`` topic and one ``ALERT_SEVERITIES`` severity.

    Args:
        articles: pooled article dicts, each carrying at least ``country_iso2`` /
            ``country_name`` plus ``url`` / ``title`` / ``source`` /
            ``published_at`` / ``summary`` / ``image``.
        top_n: how many top-ranked alerts to return; defaults to
            ``ALERTS_TOP_N``.

    Returns:
        The global top-``top_n`` alerts, sorted by importance (desc), each enriched
        with ``topic`` / ``severity`` / ``importance`` / ``rationale`` / ``global_rank``
        and the originating ``country_iso2`` / ``country_name``. Empty list if there
        is nothing to score, the key is missing, or the call failed.
    """
    if not articles:
        return []

    top_n = top_n or ALERTS_TOP_N

    api_key = api_key or os.getenv("OPENAI_API_KEY")
    if not api_key:
        logger.warning("OPENAI_API_KEY not set; skipping global alert ranking.")
        return []

    # Mint pool-stable ids (per-country a1..aN collide across countries).
    pool = [a for a in articles if isinstance(a, dict) and (a.get("url") or "").strip()]
    if not pool:
        return []
    for i, a in enumerate(pool, start=1):
        a["_rank_id"] = f"g{i}"
    by_id = {a["_rank_id"]: a for a in pool}

    compact = _compact(pool)
    if not compact:
        return []

    structured_llm = client.make_client(spec, api_key=api_key, max_tokens=MAX_OUTPUT_TOKENS).with_structured_output(
        schema=ALERTS_RANK_SCHEMA, strict=True, include_raw=True)

    import json
    today = datetime.now(timezone.utc).date().isoformat()
    prompt = ALERTS_RANK_PROMPT.format(
        today=today,
        articles_json=json.dumps(compact, ensure_ascii=False),
    )

    try:
        response = structured_llm.invoke([SystemMessage(content=prompt)])
    except Exception as exc:  # noqa: BLE001 - graceful degradation by design
        logger.warning("Global alert ranking failed (%d articles): %s", len(compact), exc)
        return []
    if meter is not None:
        meter.add_response(spec.model, response)
    data = response.get("parsed") if isinstance(response, dict) else response

    alerts = (data or {}).get("alerts") if isinstance(data, dict) else None
    if not isinstance(alerts, list):
        logger.warning("Global alert ranking returned no 'alerts' array: %s", str(data)[:200])
        return []

    enriched: List[Dict[str, Any]] = []
    for r in alerts:
        if not isinstance(r, dict):
            continue
        src = by_id.get(r.get("id"))
        if not src:
            continue
        try:
            importance = float(r.get("importance"))
        except (TypeError, ValueError):
            continue
        importance = max(0.0, min(1.0, importance))
        topic = (r.get("topic") or "").strip()
        severity = (r.get("severity") or "").strip()
        if topic not in ALERT_TOPICS or severity not in ALERT_SEVERITIES:
            continue
        enriched.append({
            "country_iso2": src.get("country_iso2"),
            "country_name": src.get("country_name"),
            "url":          src.get("url"),
            "title":        src.get("title"),
            "source":       src.get("source"),
            "published_at": src.get("published_at"),
            "summary":      src.get("summary"),
            "image":        src.get("image"),
            "topic":        topic,
            "severity":     severity,
            "importance":   importance,
            "rationale":    (r.get("rationale") or "").strip(),
        })

    enriched.sort(key=lambda a: a["importance"], reverse=True)
    top = enriched[:top_n]
    for rank, a in enumerate(top, start=1):
        a["global_rank"] = rank

    logger.info("AI-ranked %d/%d pooled articles; kept top %d.", len(enriched), len(pool), len(top))
    return top

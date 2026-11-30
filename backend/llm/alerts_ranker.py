"""The frontend's "AI Alerts": after the country loop, every country's Top-3 articles
are pooled and ranked against each other in one call by importance to the global
economy, each tagged with a topic and a severity; the top N go to `news_alert`."""

from __future__ import annotations

import json
import os
import logging
from datetime import datetime, timezone
from typing import Any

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

#: How many ranked alerts are kept and stored in `news_alert` each run.
ALERTS_TOP_N: int = 30

# The prompt file escapes its literal JSON braces as {{ }} for `.format()`.

# One topic per alert, enforced as an enum in ALERTS_RANK_SCHEMA. "Macro" covers monetary policy.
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

# One severity per alert, enforced as an enum in ALERTS_RANK_SCHEMA; `news_alert` checks the same three.
ALERT_SEVERITIES = ["Critical", "Caution", "Watch"]


ALERTS_RANK_PROMPT = prompt_files.load("alerts_ranker").strip()


ALERTS_RANK_SCHEMA: dict[str, Any] = {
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


def _compact(articles: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Reduce pooled articles to the minimal fields the model needs to rank them."""
    out: list[dict[str, str]] = []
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


def _enrich(alerts: list[Any], by_id: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """The model's rankings joined to their pooled articles; a ranking with an unknown id or an illegal label is dropped."""
    enriched: list[dict[str, Any]] = []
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
    return enriched


def rank_global_alerts(
    articles: list[dict[str, Any]],
    *,
    top_n: int | None = None,
    spec: client.ModelSpec = DEFAULT_SPEC,
    meter: usage.Meter | None = None,
    api_key: str | None = None,
) -> list[dict[str, Any]]:
    """Rank pooled country articles against each other by importance to the global economy.

    One call for the whole pool, so every article is scored against every
    other. No key, a failed call or a malformed answer logs a warning and returns ``[]``.

    Args:
        articles: Pooled article dicts, each with ``country_iso2`` / ``country_name``,
            ``url``, ``title``, ``source``, ``published_at``, ``summary`` and ``image``;
            each gains a ``_rank_id`` in place. One without a url is skipped.
        top_n: How many alerts to return; ``ALERTS_TOP_N`` when None or 0.
        spec: The model and its request parameters.
        meter: Where the call's usage is added, if given.
        api_key: The OpenAI key; ``OPENAI_API_KEY`` when None.

    Returns:
        The top ``top_n`` alerts by importance, each with its article's fields plus
        ``topic``, ``severity``, ``importance``, ``rationale`` and ``global_rank``.
        Empty if there is nothing to rank, no key, or the call failed.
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

    enriched = _enrich(alerts, by_id)
    enriched.sort(key=lambda a: a["importance"], reverse=True)
    top = enriched[:top_n]
    for rank, a in enumerate(top, start=1):
        a["global_rank"] = rank

    logger.info("AI-ranked %d/%d pooled articles; kept top %d.", len(enriched), len(pool), len(top))
    return top

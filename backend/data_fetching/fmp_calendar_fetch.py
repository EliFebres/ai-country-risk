"""Fetch the next two weeks of economic events from FMP's economic calendar, filtered and normalised.

The weekly run stores them (`feeds.upsert_economic_events`) after the ranker scores them. Any failure
logs a warning and returns ``[]``, so the run never aborts on the calendar. FMP times are UTC.
"""

from __future__ import annotations

import os
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import requests
from backend.util import env
from requests.exceptions import HTTPError, Timeout, ConnectionError, RequestException
from tenacity import (
    retry,
    wait_exponential_jitter,
    stop_after_attempt,
    retry_if_exception,
)

from backend.data_fetching import market_config
from backend.util.shapes import CalendarEvent

env.load()

logger = logging.getLogger(__name__)

# Transient statuses worth retrying.
_RETRYABLE_STATUS = {429, 500, 502, 503, 504}
_DEFAULT_HEADERS = {
    "User-Agent": "AI-Country-Risk/1.0 (+https://github.com/EliFebres/AI-Country-Risk-Dashboard)"
}
_TIMEOUT = 20  # seconds


def _is_retryable_exc(exc: BaseException) -> bool:
    """Retry on network/transient HTTP conditions only."""
    if isinstance(exc, (Timeout, ConnectionError)):
        return True
    if isinstance(exc, HTTPError):
        resp = getattr(exc, "response", None)
        return getattr(resp, "status_code", None) in _RETRYABLE_STATUS
    if isinstance(exc, RequestException):
        resp = getattr(exc, "response", None)
        return getattr(resp, "status_code", None) in _RETRYABLE_STATUS
    return False


@retry(
    wait=wait_exponential_jitter(initial=1, max=30),
    stop=stop_after_attempt(5),
    retry=retry_if_exception(_is_retryable_exc),
    reraise=True,
)
def _fmp_request(params: dict[str, str]) -> requests.Response:
    """Single GET to the FMP economic-calendar endpoint, retrying transient errors."""
    resp = requests.get(
        market_config.FMP_ECON_CALENDAR_ENDPOINT,
        params=params,
        headers=_DEFAULT_HEADERS,
        timeout=_TIMEOUT,
    )
    if resp.status_code in _RETRYABLE_STATUS:
        # Raise so tenacity retries; non-transient statuses fall through to the caller.
        resp.raise_for_status()
    return resp


def _to_float_or_none(v: Any) -> float | None:
    """Coerce FMP's numeric-ish fields (often strings or None) to float or None."""
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _parse_fmp_datetime(s: Any) -> datetime | None:
    """Parse an FMP ``date`` ('YYYY-MM-DD HH:MM:SS', UTC) to an aware UTC datetime."""
    if not isinstance(s, str) or not s.strip():
        return None
    text = s.strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    # Last resort: ISO 8601 (allow trailing Z).
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _normalize_event(raw: dict[str, Any]) -> CalendarEvent | None:
    """One raw FMP event as a stored row, or None if its impact, country, time or name rules it out."""
    if not isinstance(raw, dict):
        return None

    impact = (raw.get("impact") or "").strip().title()
    if impact not in market_config.FMP_CALENDAR_KEEP_IMPACTS:
        return None

    code = (raw.get("country") or "").strip().upper()
    code = market_config.FMP_CODE_ALIASES.get(code, code)
    country_name = market_config.FMP_CALENDAR_COUNTRIES.get(code)
    if not country_name:
        return None

    event_time = _parse_fmp_datetime(raw.get("date"))
    if event_time is None:
        return None

    event = (raw.get("event") or "").strip()
    if not event:
        return None

    return {
        "event_time": event_time,
        "country_code": code,
        "country_name": country_name,
        "event": event,
        "importance": market_config.FMP_IMPACT_TO_CODE[impact],
        "currency": (raw.get("currency") or "").strip() or None,
        "previous": _to_float_or_none(raw.get("previous")),
        "estimate": _to_float_or_none(raw.get("estimate")),
        "actual": _to_float_or_none(raw.get("actual")),
    }


def fetch_economic_calendar(
    days_ahead: int = market_config.FMP_CALENDAR_DAYS_AHEAD,
) -> list[CalendarEvent]:
    """Fetch the economic events from today through ``days_ahead`` days on (UTC).

    Kept: the impacts in ``FMP_CALENDAR_KEEP_IMPACTS`` and the countries in
    ``FMP_CALENDAR_COUNTRIES``, each (time, country, event) once.

    Args:
        days_ahead: How many days past today the window reaches.

    Returns:
        Event dicts (``event_time``, ``country_code``, ``country_name``, ``event``,
        ``importance``, ``currency``, ``previous``, ``estimate``, ``actual``) in FMP's
        order; empty on a missing key or any fetch or parse failure.
    """
    api_key = os.getenv("FMP_API_KEY")
    if not api_key:
        logger.warning("FMP_API_KEY is not set; skipping economic-calendar fetch.")
        return []

    now = datetime.now(timezone.utc)
    params = {
        "from": now.strftime("%Y-%m-%d"),
        "to": (now + timedelta(days=days_ahead)).strftime("%Y-%m-%d"),
        "apikey": api_key,
    }

    try:
        resp = _fmp_request(params)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:  # noqa: BLE001 - graceful degradation by design
        logger.warning("Could not fetch FMP economic calendar: %s", e)
        return []

    if not isinstance(data, list):
        logger.warning("Unexpected FMP economic-calendar payload type: %s", type(data).__name__)
        return []

    out: list[CalendarEvent] = []
    seen: set[tuple[datetime, str, str]] = set()
    for raw in data:
        norm = _normalize_event(raw)
        if norm is None:
            continue
        key = (norm["event_time"], norm["country_code"], norm["event"])
        if key in seen:
            continue
        seen.add(key)
        out.append(norm)

    logger.info("Fetched %d economic-calendar events from FMP (after filtering).", len(out))
    return out

"""Fetch the Prices pane's market data from FMP: live quotes, reference closes and US Treasury yields.

Called by the prices loop (`prices_loop.py`): one batched quote call per tick; references and yields
at most once a day. Any failure logs a warning and returns an empty result, so the loop never stops.
"""

from __future__ import annotations

import os
import logging
from datetime import datetime, timezone, date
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

env.load()

logger = logging.getLogger(__name__)

# Transient statuses worth retrying (as in fmp_calendar_fetch).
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


def _to_float_or_none(v: Any) -> float | None:
    """Coerce FMP's numeric-ish fields (sometimes strings, '+1.2%', or None)."""
    if v is None or v == "":
        return None
    if isinstance(v, str):
        v = v.strip().rstrip("%")
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


@retry(
    wait=wait_exponential_jitter(initial=1, max=30),
    stop=stop_after_attempt(5),
    retry=retry_if_exception(_is_retryable_exc),
    reraise=True,
)
def _fmp_get(url: str, params: dict[str, str]) -> requests.Response:
    """Single GET to an FMP endpoint, retrying transient errors."""
    resp = requests.get(url, params=params, headers=_DEFAULT_HEADERS, timeout=_TIMEOUT)
    if resp.status_code in _RETRYABLE_STATUS:
        # Raise so tenacity retries; non-transient statuses fall through to the caller.
        resp.raise_for_status()
    return resp


def fetch_live_quotes(source_symbols: list[str]) -> dict[str, dict[str, float | None]]:
    """Fetch the current price and 1D % change of every symbol in one batch call.

    Args:
        source_symbols: FMP quote symbols (``PRICE_ASSETS``' ``source_symbol``).

    Returns:
        ``{source_symbol: {"px", "chg_1d"}}`` for the symbols FMP returned (a missing
        symbol is absent); empty on a missing key or any fetch or parse failure.
    """
    if not source_symbols:
        return {}

    api_key = os.getenv("FMP_API_KEY")
    if not api_key:
        logger.warning("FMP_API_KEY is not set; skipping live-quote fetch.")
        return {}

    try:
        resp = _fmp_get(
            market_config.FMP_QUOTE_ENDPOINT,
            {"symbols": ",".join(source_symbols), "apikey": api_key},
        )
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:  # noqa: BLE001 - graceful degradation by design
        logger.warning("Could not fetch FMP live quotes: %s", e)
        return {}

    if not isinstance(data, list):
        logger.warning("Unexpected FMP quote payload type: %s", type(data).__name__)
        return {}

    out: dict[str, dict[str, float | None]] = {}
    for raw in data:
        if not isinstance(raw, dict):
            continue
        sym = raw.get("symbol")
        if not sym:
            continue
        out[sym] = {
            "px": _to_float_or_none(raw.get("price")),
            # The stable quote names it `changePercentage`; the v3 one `changesPercentage`.
            "chg_1d": _to_float_or_none(
                raw.get("changePercentage", raw.get("changesPercentage"))
            ),
        }

    logger.info("Fetched %d/%d FMP live quotes.", len(out), len(source_symbols))
    return out


def _quarter_start(d: date) -> date:
    """First calendar day of the quarter containing ``d``."""
    q_first_month = ((d.month - 1) // 3) * 3 + 1
    return date(d.year, q_first_month, 1)


def _dated_rows(data: list[Any]) -> list[dict[str, Any]]:
    """The treasury-rates rows as ``{date, row}``, ascending by date, undated rows dropped."""
    rows: list[dict[str, Any]] = []
    for r in data:
        if not isinstance(r, dict):
            continue
        ds = r.get("date")
        if not ds:
            continue
        try:
            d = date.fromisoformat(str(ds)[:10])
        except ValueError:
            continue
        rows.append({"date": d, "row": r})
    rows.sort(key=lambda x: x["date"])
    return rows


def _tenor_metrics(
    rows: list[dict[str, Any]], field: str, quarter_start: date, year_start: date
) -> dict[str, float | None] | None:
    """One tenor's latest yield and its 1D/1Q/YTD point changes, or None if it has no value."""
    # Series of (date, value) for this tenor, dropping gaps.
    series = [
        (x["date"], _to_float_or_none(x["row"].get(field)))
        for x in rows
        if _to_float_or_none(x["row"].get(field)) is not None
    ]
    if not series:
        return None
    px = series[-1][1]
    prev = series[-2][1] if len(series) >= 2 else None
    ref_q = next((v for d, v in series if d >= quarter_start), None)
    ref_ytd = next((v for d, v in series if d >= year_start), None)
    return {
        "px": round(px, 3),
        "chg": round(px - prev, 3) if prev is not None else None,
        "q": round(px - ref_q, 3) if ref_q is not None else None,
        "ytd": round(px - ref_ytd, 3) if ref_ytd is not None else None,
    }


def fetch_treasury_yields(
    assets: list[dict[str, Any]], now_utc: datetime | None = None
) -> dict[str, dict[str, float | None]]:
    """Fetch the US Treasury par yields of the given bond assets in one call.

    The endpoint returns a daily history with every tenor as a column, so one
    from/to call gives each tenor's yield and its 1D/1Q/YTD changes in points.

    Args:
        assets: ``PRICE_ASSETS`` bond entries; ``source_symbol`` is the tenor field
            (``year2``, ``year10``, ``year30``).
        now_utc: The moment to compute for, or None for now.

    Returns:
        ``{internal_symbol: {"px", "chg", "q", "ytd"}}`` for the tenors that resolved;
        empty on a missing key or any fetch or parse failure.
    """
    if not assets:
        return {}

    api_key = os.getenv("FMP_API_KEY")
    if not api_key:
        logger.warning("FMP_API_KEY is not set; skipping treasury-yield fetch.")
        return {}

    now = now_utc or datetime.now(timezone.utc)
    today = now.astimezone(timezone.utc).date()
    year_start = date(today.year, 1, 1)
    quarter_start = _quarter_start(today)

    params = {
        "from": year_start.strftime("%Y-%m-%d"),
        "to": today.strftime("%Y-%m-%d"),
        "apikey": api_key,
    }
    try:
        resp = _fmp_get(market_config.FMP_TREASURY_ENDPOINT, params)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:  # noqa: BLE001 - graceful degradation by design
        logger.warning("Could not fetch FMP treasury rates: %s", e)
        return {}

    if not isinstance(data, list) or not data:
        logger.warning("Unexpected FMP treasury-rates payload.")
        return {}

    rows = _dated_rows(data)
    if not rows:
        return {}

    out: dict[str, dict[str, float | None]] = {}
    for a in assets:
        internal = a.get("symbol")
        field = a.get("source_symbol")
        if not internal or not field:
            continue
        metrics = _tenor_metrics(rows, field, quarter_start, year_start)
        if metrics is None:
            continue
        out[internal] = metrics

    logger.info("Fetched FMP treasury yields for %d/%d tenors.", len(out), len(assets))
    return out


def _first_close_on_or_after(
    series: list[dict[str, Any]], cutoff: date
) -> dict[str, Any] | None:
    """First ``{date, close}`` in an ascending series whose date >= ``cutoff``."""
    for row in series:
        if row["date"] >= cutoff:
            return row
    return None


def _fetch_history(symbol: str, api_key: str, year_start: date, today: date) -> list[dict[str, Any]]:
    """Return an ascending ``[{date, close}]`` daily series for ``symbol``."""
    params = {
        "symbol": symbol,
        "from": year_start.strftime("%Y-%m-%d"),
        "to": today.strftime("%Y-%m-%d"),
        "apikey": api_key,
    }
    resp = _fmp_get(market_config.FMP_HISTORICAL_ENDPOINT, params)
    resp.raise_for_status()
    data = resp.json()

    # The stable endpoint answers a bare list (newest first); the v3 one wraps it
    # as {"symbol": ..., "historical": [...]}. Both are read.
    raw_rows = data.get("historical") if isinstance(data, dict) else data
    if not isinstance(raw_rows, list):
        return []

    rows: list[dict[str, Any]] = []
    for r in raw_rows:
        if not isinstance(r, dict):
            continue
        ds = r.get("date")
        close = _to_float_or_none(r.get("close"))
        if not ds or close is None:
            continue
        try:
            d = date.fromisoformat(str(ds)[:10])
        except ValueError:
            continue
        rows.append({"date": d, "close": close})

    rows.sort(key=lambda x: x["date"])
    return rows


def fetch_reference_closes(
    source_symbols: list[str], now_utc: datetime | None = None
) -> dict[str, dict[str, Any]]:
    """Read each symbol's first close of the quarter and of the year, for the 1Q and YTD changes.

    Each symbol is fetched on its own; a failure on one never drops the others.

    Args:
        source_symbols: FMP quote symbols.
        now_utc: The moment to compute for, or None for now.

    Returns:
        ``{source_symbol: {"ref_ytd", "ref_ytd_date", "ref_q", "ref_q_date"}}`` for the
        symbols that resolved; empty if the API key is missing.
    """
    if not source_symbols:
        return {}

    api_key = os.getenv("FMP_API_KEY")
    if not api_key:
        logger.warning("FMP_API_KEY is not set; skipping reference-close fetch.")
        return {}

    now = now_utc or datetime.now(timezone.utc)
    today = now.astimezone(timezone.utc).date()
    year_start = date(today.year, 1, 1)
    quarter_start = _quarter_start(today)

    out: dict[str, dict[str, Any]] = {}
    for sym in source_symbols:
        try:
            series = _fetch_history(sym, api_key, year_start, today)
        except Exception as e:  # noqa: BLE001 - degrade per-symbol
            logger.warning("Could not fetch FMP history for %s: %s", sym, e)
            continue
        if not series:
            continue

        ytd_row = _first_close_on_or_after(series, year_start)
        q_row = _first_close_on_or_after(series, quarter_start)
        if ytd_row is None and q_row is None:
            continue

        out[sym] = {
            "ref_ytd": ytd_row["close"] if ytd_row else None,
            "ref_ytd_date": ytd_row["date"] if ytd_row else None,
            "ref_q": q_row["close"] if q_row else None,
            "ref_q_date": q_row["date"] if q_row else None,
        }

    logger.info("Fetched reference closes for %d/%d FMP symbols.", len(out), len(source_symbols))
    return out

"""Fetch World Bank indicator series, one country at a time, into year-indexed panels.

The panel stage (`panels.py`) calls `build_country_panel` for each country whose panel is missing.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import pandas as pd
import requests
from requests.exceptions import HTTPError, Timeout, ConnectionError, RequestException
from tenacity import (
    retry,
    wait_exponential_jitter,
    stop_after_attempt,
    retry_if_exception,
)

from backend.util import indicators as indicators_mod

logger = logging.getLogger(__name__)

# A series as the World Bank returns it: (year, value or None), newest year first.
YearPairs = list[tuple[int, float | None]]


# ---------------------------- Helpers --------------------------------- #
_RETRYABLE_STATUS = {400, 429, 500, 502, 503, 504}  # WB sporadically throws spurious 400s under load
_DEFAULT_HEADERS = {
    "User-Agent": "AI-Country-Risk/1.0 (+https://github.com/EliFebres/AI-Country-Risk-Dashboard)"
}


def _is_retryable_exc(exc: BaseException) -> bool:
    """Retry on network/transient HTTP conditions only."""
    if isinstance(exc, (Timeout, ConnectionError)):
        return True
    if isinstance(exc, HTTPError):
        try:
            status = exc.response.status_code if exc.response is not None else None
        except Exception:
            status = None
        return status in _RETRYABLE_STATUS
    # Some libraries wrap HTTPError inside RequestException
    if isinstance(exc, RequestException):
        resp = getattr(exc, "response", None)
        status = getattr(resp, "status_code", None)
        return status in _RETRYABLE_STATUS or isinstance(exc, (Timeout, ConnectionError))
    return False


def _empty_return(indicator: str, tidy: bool) -> YearPairs | pd.Series:
    """Return the correct 'empty' shape for wb_series depending on tidy flag."""
    if tidy:
        return pd.Series(dtype="float64", name=indicator)
    return []  # for descending list-of-pairs mode


# ----------------------------- Fetch one series ----------------------------- #
@retry(
    wait=wait_exponential_jitter(initial=1, max=30),
    stop=stop_after_attempt(5),
    retry=retry_if_exception(_is_retryable_exc),
    reraise=True,
)
def _wb_request(
    url: str,
    params: dict[str, str],
    session: requests.Session | None,
) -> requests.Response:
    """One GET to the World Bank API, raising on a transient status so tenacity retries it."""
    req = session or requests
    resp = req.get(url, params=params, headers=_DEFAULT_HEADERS, timeout=20)
    # A non-transient status is returned for the caller to handle.
    if resp.status_code in _RETRYABLE_STATUS:
        try:
            resp.raise_for_status()
        except HTTPError as e:
            e.response = resp  # ensure status is visible in retry predicate
            raise e
    return resp


def _check_series_args(
    code: Any,
    indicator: Any,
    start: Any,
    end: Any,
    tidy: Any,
    session: Any,
) -> None:
    """Raise if an argument of `wb_series` has the wrong type or the years are reversed."""
    if not (isinstance(code, str) and code.strip()):
        raise ValueError(f"code must be a non-empty str, got {code!r}")
    if not (isinstance(indicator, str) and indicator.strip()):
        raise ValueError(f"indicator must be a non-empty str, got {indicator!r}")
    if not isinstance(tidy, bool):
        raise TypeError(f"tidy must be bool, got {type(tidy).__name__}")
    if start is not None and not isinstance(start, int):
        raise TypeError(f"start must be an int year or None, got {start!r}")
    if end is not None and not isinstance(end, int):
        raise TypeError(f"end must be an int year or None, got {end!r}")
    if start is not None and end is not None and start > end:
        raise ValueError(f"start year must be <= end year, got {start} > {end}")
    if session is not None and not isinstance(session, requests.Session):
        raise TypeError(f"session must be a requests.Session or None, got {type(session).__name__}")


def _payload_rows(resp: requests.Response, norm_code: str, indicator: str) -> list[dict[str, Any]] | None:
    """The response's observation rows, or None when it is to be read as no data."""
    # A non-transient status (400/404 above all) means no data, not an error.
    if resp.status_code >= 400:
        if resp.status_code in (400, 404):
            logger.warning("WB %s for %s/%s (treating as empty)", resp.status_code, norm_code, indicator)
            return None
        # Anything else 4xx that slipped through
        try:
            resp.raise_for_status()
        except HTTPError as e:
            logger.warning("WB HTTP %s for %s/%s: %s (skipping)", resp.status_code, norm_code, indicator, e)
            return None

    try:
        payload = resp.json()
    except ValueError:
        logger.warning("WB invalid JSON for %s/%s (treating as empty)", norm_code, indicator)
        return None

    if not isinstance(payload, list) or len(payload) < 2:
        logger.warning("WB unexpected payload for %s/%s: %s (treating as empty)", norm_code, indicator, payload)
        return None

    return payload[1] or []  # WB returns [meta, rows]; rows can be None


def _year_pairs(rows: list[dict[str, Any]], start: int | None, end: int | None) -> YearPairs:
    """(year, value) for each row in the World Bank's order, a one-sided year bound applied here."""
    series_pairs: YearPairs = []
    for item in rows:
        try:
            year = int(item.get("date"))
        except (TypeError, ValueError):
            continue
        val = item.get("value")
        series_pairs.append((year, float(val) if val is not None else None))

    # With both bounds the API filtered already (the `date` parameter).
    if start is not None and end is None:
        series_pairs = [(y, v) for y, v in series_pairs if y >= start]
    elif end is not None and start is None:
        series_pairs = [(y, v) for y, v in series_pairs if y <= end]
    return series_pairs


def wb_series(
    code: str,
    indicator: str,
    *,
    start: int | None = None,
    end:   int | None = None,
    tidy: bool = False,
    session: requests.Session | None = None,
) -> YearPairs | pd.Series:
    """Fetch one World Bank indicator series for one country.

    Transient statuses (400, 429, 5xx) and network errors are retried; a 400 or
    404 that persists, an empty answer or a bad payload is read as no data.

    Args:
        code: The country code the World Bank accepts (ISO-2 or ISO-3), any case.
        indicator: The World Bank indicator code, e.g. ``"NY.GDP.MKTP.KD.ZG"``.
        start: The first year to keep, inclusive, or None for no lower bound.
        end: The last year to keep, inclusive, or None for no upper bound.
        tidy: True for a Series in ascending years, False for the list of pairs.
        session: A session to reuse for the request, or None for a one-off GET.

    Returns:
        ``[(year, value | None)]`` newest first when ``tidy`` is False, or a
        float Series indexed by year, ascending, when it is True. Empty on no data.

    Raises:
        ValueError: If ``code`` or ``indicator`` is empty, or ``start`` > ``end``.
        TypeError: If ``tidy``, ``start``, ``end`` or ``session`` has the wrong type.
    """
    _check_series_args(code, indicator, start, end, tidy, session)

    norm_code = (code or "").strip().upper()

    if "?" in indicators_mod.WB_ENDPOINT:
        raise ValueError("WB_ENDPOINT should not include query parameters")

    url = indicators_mod.WB_ENDPOINT.format(code=norm_code, ind=indicator)
    params: dict[str, str] = {"format": "json", "per_page": "1000"}
    if start is not None and end is not None:
        params["date"] = f"{start}:{end}"

    try:
        resp = _wb_request(url, params, session)
    except RequestException as e:
        # Retries exhausted, or an error not worth retrying.
        logger.warning("WB network error for %s/%s: %s (skipping)", norm_code, indicator, e)
        return _empty_return(indicator, tidy)

    rows = _payload_rows(resp, norm_code, indicator)
    if rows is None:
        return _empty_return(indicator, tidy)

    series_pairs = _year_pairs(rows, start, end)

    if tidy:
        if not series_pairs:
            return pd.Series(dtype="float64", name=indicator)
        years = [y for (y, _) in series_pairs]
        vals  = [v for (_, v) in series_pairs]
        s = pd.Series(vals, index=years, name=indicator)
        return s.sort_index()

    return series_pairs


# --------------------------- Multi-indicator panel --------------------------- #
def _check_panel_args(
    code: Any,
    indicators: Any,
    start: Any,
    end: Any,
    tidy_fetch: Any,
) -> None:
    """Raise if an argument of `build_country_panel` is empty, of the wrong type, or the years are reversed."""
    if not (isinstance(code, str) and code.strip()):
        raise ValueError(f"code must be a non-empty str, got {code!r}")
    if not indicators:
        raise ValueError("indicators mapping must not be empty")
    if not all(isinstance(k, str) and k.strip() for k in indicators.keys()):
        raise ValueError(f"all indicator names must be non-empty str, got {list(indicators.keys())!r}")
    if not all(isinstance(v, str) and v.strip() for v in indicators.values()):
        raise ValueError(f"all World Bank codes must be non-empty str, got {list(indicators.values())!r}")
    if start is not None and end is not None and start > end:
        raise ValueError(f"start year must be <= end year, got {start} > {end}")
    if not isinstance(tidy_fetch, bool):
        raise TypeError(f"tidy_fetch must be bool, got {type(tidy_fetch).__name__}")


def build_country_panel(
    code: str,
    indicators: Mapping[str, str],
    *,
    start: int | None = None,
    end:   int | None = None,
    tidy_fetch: bool = True,
) -> pd.DataFrame:
    """Fetch several World Bank indicators for one country into one year-indexed table.

    One session serves every indicator; an indicator that fails is an empty column.

    Args:
        code: The country code the World Bank accepts (ISO-2 or ISO-3).
        indicators: Panel column name -> World Bank indicator code.
        start: The first year to keep, inclusive, or None.
        end: The last year to keep, inclusive, or None.
        tidy_fetch: Fetch each series as a Series (True) or as pairs (False).

    Returns:
        A float DataFrame, one row per year (outer join), one column per indicator;
        empty if ``indicators`` produced no columns.

    Raises:
        ValueError: If ``code`` is empty, ``indicators`` is empty or holds an empty
            name or code, or ``start`` > ``end``.
        TypeError: If ``tidy_fetch`` is not a bool.
    """
    _check_panel_args(code, indicators, start, end, tidy_fetch)

    frames: list[pd.Series] = []
    with requests.Session() as sess:
        sess.headers.update(_DEFAULT_HEADERS)
        for col, ind_code in indicators.items():
            try:
                if tidy_fetch:
                    s: Any = wb_series(code, ind_code, start=start, end=end, tidy=True, session=sess)
                    if isinstance(s, pd.Series):
                        s.name = col
                    else:
                        s = pd.Series(dtype="float64", name=col)
                else:
                    lst = wb_series(code, ind_code, start=start, end=end, tidy=False, session=sess)
                    if not lst:
                        s = pd.Series(dtype="float64", name=col)
                    else:
                        years, vals = zip(*lst)  # WB order is descending
                        s = pd.Series(list(vals)[::-1], index=list(years)[::-1], name=col)
            except RequestException as e:
                logger.warning("WB network error for %s/%s: %s (skipping)", code, ind_code, e)
                s = pd.Series(dtype="float64", name=col)
            except Exception as e:
                logger.warning("WB error for %s/%s: %s (skipping)", code, ind_code, e)
                s = pd.Series(dtype="float64", name=col)

            frames.append(s)

    if not frames:
        return pd.DataFrame()

    panel = pd.concat(frames, axis=1, sort=True)  # outer-join on year
    try:
        panel = panel.astype("float64")
    except Exception:
        pass
    return panel

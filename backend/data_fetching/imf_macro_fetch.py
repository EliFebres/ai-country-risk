"""Fetch the freshest monthly or quarterly IMF print of each `indicators.IMF_RECENT_INDICATORS` entry.

The World Bank's annual values lag a year or two; the weekly run's IMF refresh stores these beside them
in `indicator_series`. Every failure degrades to "no value", so an IMF outage never aborts the run.
"""

from __future__ import annotations

import logging
import datetime as _dt
from typing import Any
from xml.etree import ElementTree as ET

import requests

from backend.util import indicators

logger = logging.getLogger(__name__)

# Polite identification; the IMF API serves anonymous GETs.
_HEADERS = {"User-Agent": "AI-Country-Risk-Dashboard/1.0 (+imf-macro-refresh)"}
_TIMEOUT = 40  # seconds


def _localname(tag: str) -> str:
    """Strip any XML namespace from an element tag (``{ns}Obs`` -> ``Obs``)."""
    return tag.rsplit("}", 1)[-1]


def _period_to_date(time_period: str) -> _dt.date | None:
    """Convert an SDMX ``TIME_PERIOD`` to an end-of-period calendar date.

    Handles the three frequencies the IMF returns:
      * monthly   ``'2026-M03'`` -> 2026-03-31 (last day of the month)
      * quarterly ``'2026-Q1'``  -> 2026-03-31 (last day of the quarter)
      * annual    ``'2026'``     -> 2026-12-31

    Returns ``None`` for anything unrecognized.
    """
    tp = (time_period or "").strip()
    try:
        if "-M" in tp:
            y_str, m_str = tp.split("-M")
            y, m = int(y_str), int(m_str)
            if not 1 <= m <= 12:
                return None
            return (_dt.date(y, 12, 31) if m == 12
                    else _dt.date(y, m + 1, 1) - _dt.timedelta(days=1))
        if "-Q" in tp:
            y_str, q_str = tp.split("-Q")
            y, q = int(y_str), int(q_str)
            if not 1 <= q <= 4:
                return None
            end_month = q * 3
            return (_dt.date(y, 12, 31) if end_month == 12
                    else _dt.date(y, end_month + 1, 1) - _dt.timedelta(days=1))
        if tp.isdigit():
            return _dt.date(int(tp), 12, 31)
    except Exception:  # noqa: BLE001 - any malformed period degrades to None
        return None
    return None


def _fetch_latest_obs(dataflow: str, key: str, *, start_period: str) -> tuple[str, float] | None:
    """Return ``(time_period, value)`` of the latest non-null observation, or ``None``.

    SDMX period strings are zero-padded (``2026-M03``), so a plain string
    comparison orders them correctly within one frequency.
    """
    url = f"{indicators.IMF_DATA_ENDPOINT}/{dataflow}/{key}"
    try:
        resp = requests.get(url, headers=_HEADERS, params={"startPeriod": start_period}, timeout=_TIMEOUT)
        if resp.status_code != 200 or not resp.text:
            logger.warning("IMF %s/%s -> HTTP %s (no data)", dataflow, key, resp.status_code)
            return None
        root = ET.fromstring(resp.text)
    except Exception as e:  # noqa: BLE001 - network/parse errors degrade to None
        logger.warning("IMF fetch failed for %s/%s: %s", dataflow, key, e)
        return None

    best: tuple[str, float] | None = None
    for el in root.iter():
        if _localname(el.tag) != "Obs":
            continue
        tp = el.get("TIME_PERIOD")
        raw = el.get("OBS_VALUE")
        if not tp or raw in (None, "", "NaN"):
            continue
        try:
            val = float(raw)
        except (TypeError, ValueError):
            continue
        if best is None or tp > best[0]:
            best = (tp, val)
    return best


def fetch_recent_indicators(iso3: str) -> dict[str, dict[str, Any]]:
    """The freshest sub-annual observation of each configured indicator for one country.

    Args:
        iso3: ISO-3 country code (the IMF country-dimension key, e.g. ``'ARG'``).

    Returns:
        ``{indicator_display_name: {value, period (date), freq, unit, source}}``.
        An indicator with no usable observation is omitted, so the result may be empty.
    """
    out: dict[str, dict[str, Any]] = {}
    if not iso3:
        return out

    # Two years back is enough for one observation even from a slow reporter.
    start_period = str(_dt.date.today().year - 2)

    for name, spec in indicators.IMF_RECENT_INDICATORS.items():
        key = spec["key"].format(iso3=iso3)
        latest = _fetch_latest_obs(spec["dataflow"], key, start_period=start_period)
        if latest is None:
            continue
        time_period, value = latest
        period = _period_to_date(time_period)
        if period is None:
            continue
        out[name] = {
            "value": round(value, 2),
            "period": period,
            "freq": spec.get("freq", "M"),
            "unit": spec.get("unit"),
            "source": "IMF",
        }
    return out

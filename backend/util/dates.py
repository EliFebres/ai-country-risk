"""Date helpers that are the same in every folder that uses them.

Parsers that differ in what they accept or return on bad input stay beside their callers.
"""

from __future__ import annotations

import datetime as dt
from datetime import datetime, timezone
from typing import Any


def to_date(value: Any) -> dt.date | None:
    """Return the calendar date a value names, or None if it names none.

    Args:
        value: A datetime, a date, or a string starting with an ISO date; anything else gives None.

    Returns:
        The date, or None for an unparseable string or an unsupported type.
    """
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if isinstance(value, str) and len(value) >= 10:
        try:
            return dt.date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def utc_minute_stamp(dt: datetime) -> str:
    """Return a datetime as a UTC stamp to the minute, such as 2026-11-29T14:05Z.

    Args:
        dt: The moment; a naive datetime is taken to be UTC already.

    Returns:
        The stamp, formatted ``%Y-%m-%dT%H:%MZ``.
    """
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")

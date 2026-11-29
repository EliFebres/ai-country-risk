"""Date helpers shared across folders.

Only the ones that are the same everywhere live here. Parsers that differ in
what they accept, in what bad input gives back, or in whether "today" is local
or UTC stay beside their callers.
"""

import datetime as dt
from datetime import datetime, timezone
from typing import Any, Optional


def to_date(value: Any) -> Optional[dt.date]:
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
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")

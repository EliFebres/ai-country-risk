"""When an indicator value became knowable (`as_of`), and by which scheme, never the fetch clock:

    source-published          the date the source states
    publication-lag-estimate  period end + the source's cited lag, rounded up (err long)
    first-seen                the day we first held it, when that is earlier than the estimate
"""

from __future__ import annotations

import calendar
import datetime as dt

__all__ = [
    "SOURCE_PUBLISHED",
    "LAG_ESTIMATE",
    "FIRST_SEEN",
    "LAG_DAYS",
    "period_end",
    "as_of_for",
    "staleness_days",
    "CADENCE_DAYS",
]


SOURCE_PUBLISHED = "source-published"
LAG_ESTIMATE = "publication-lag-estimate"
FIRST_SEEN = "first-seen"


# Days from the end of the period to the day the figure became public, each citing the
# publisher's release calendar; rounded up, since an underestimate claims a number was known early.
LAG_DAYS: dict[str, int] = {
    # Quarterly refreshes; last year's values land in a spring/summer update: 18 months, with margin for late reporters.
    # https://datatopics.worldbank.org/world-development-indicators/ (release notes)
    "World Bank WDI": 548,

    # Annual, each September/October after the reference year, from sources themselves lagged: 18 months.
    # https://www.worldbank.org/en/publication/worldwide-governance-indicators
    "World Bank WGI": 548,

    # Annual, alongside WDI updates, on the same lag.
    # https://www.worldbank.org/en/programs/statistical-performance-indicators
    "World Bank SPI": 548,

    # Released each March for the previous year, mirrored by OWID shortly after: 15 months with margin.
    # https://v-dem.net/data/the-v-dem-dataset/
    "V-Dem via OWID": 456,

    # Published each 3 May (World Press Freedom Day) for the previous year.
    # https://rsf.org/en/index
    "RSF World Press Freedom Index": 154,

    # Published in early December of the year after the assessment round: 12 months plus margin.
    # https://www.oecd.org/pisa/
    "OECD PISA": 380,

    # A fallback only: IMF SDMX responses carry their own vintage; monthly CPI lands within 6 weeks.
    # https://data.imf.org/
    "World Bank WDI / IMF CPI": 45,

    # The IMF's monthly CPI y/y, as scored by the data half: national releases reach the IMF within 6 weeks.
    # https://data.imf.org/
    "IMF": 45,
}

# Each frequency's cadence, so staleness is judged against the series' own rhythm, not the calendar.
CADENCE_DAYS: dict[str, int] = {"A": 365, "Q": 92, "M": 31}

# The margin beyond the declared lag that `is_plausible` allows: further out is a bug, not a late release.
MAX_EXTRA_DAYS = 120


def period_end(period: object, freq: str = "A") -> dt.date:
    """Return the last day of the period an observation covers.

    Args:
        period: A year (``2024`` or ``"2024"``), an ISO date, or a date (returned as it is).
        freq: ``A``, ``Q`` or ``M``; anything else is read as monthly.

    Returns:
        The period's last day.

    Raises:
        ValueError: If the period cannot be read.
    """
    if isinstance(period, dt.datetime):
        period = period.date()
    if isinstance(period, dt.date):
        return period

    text = str(period).strip()
    if text.isdigit() and len(text) == 4:
        return dt.date(int(text), 12, 31)

    try:
        d = dt.date.fromisoformat(text[:10])
    except ValueError:
        raise ValueError(f"cannot read a period from {period!r}") from None

    if freq == "A":
        return dt.date(d.year, 12, 31)
    if freq == "Q":
        q_end_month = ((d.month - 1) // 3) * 3 + 3
        return dt.date(d.year, q_end_month, calendar.monthrange(d.year, q_end_month)[1])
    return dt.date(d.year, d.month, calendar.monthrange(d.year, d.month)[1])


def as_of_for(
    source: str,
    period: object,
    *,
    freq: str = "A",
    published: object | None = None,
    seen: dt.date | None = None,
) -> tuple[dt.date, str]:
    """Return when an observation became knowable, and by which scheme.

    The one place an `as_of` is stamped; a fetch date says when we looked, not when the data existed.

    Args:
        source: The registry's `source` string, which selects the lag.
        period: The period the observation covers.
        freq: The series' cadence.
        published: The date the source itself stated, if it stated one.
        seen: The first day we held this value. Caps an estimate that would
            otherwise land after it; ignored when the source stated a date.

    Returns:
        ``(as_of, scheme)`` where scheme is `source-published`,
        `publication-lag-estimate` or `first-seen`.

    Raises:
        KeyError: If the source has no declared lag and published no date, rather
            than quietly defaulting to zero lag.
        ValueError: If `published` or `period` cannot be read as a date.
    """
    if published is not None:
        if isinstance(published, dt.datetime):
            published = published.date()
        elif not isinstance(published, dt.date):
            published = dt.date.fromisoformat(str(published)[:10])
        return published, SOURCE_PUBLISHED

    if source not in LAG_DAYS:
        raise KeyError(
            f"no publication lag declared for {source!r}. Add it to "
            f"vintage.LAG_DAYS with a citation to the publisher's release "
            f"calendar rather than letting the date default to the period end."
        )

    estimate = period_end(period, freq) + dt.timedelta(days=LAG_DAYS[source])
    if seen is not None and seen < estimate:
        return seen, FIRST_SEEN
    return estimate, LAG_ESTIMATE


def staleness_days(as_of: dt.date, today: dt.date | None = None) -> int:
    """Return how many days ago a value became knowable.

    Args:
        as_of: When the value became knowable.
        today: The day to measure from; None means the local date today.

    Returns:
        The age in days, negative if `as_of` is after `today`.
    """
    today = today or dt.date.today()
    return (today - as_of).days


def is_plausible(as_of: dt.date, source: str, period: object, freq: str = "A") -> bool:
    """Return whether `as_of` could be a real publication date for an observation.

    It must fall between the period's end and that end plus the source's lag and `MAX_EXTRA_DAYS`.

    Args:
        as_of: The stamped date.
        source: The registry's `source` string; an unknown one allows no lag.
        period: The period the observation covers.
        freq: The series' cadence.

    Returns:
        True if the date is within the window.

    Raises:
        ValueError: If the period cannot be read.
    """
    end = period_end(period, freq)
    if as_of < end:
        return False
    ceiling = end + dt.timedelta(days=LAG_DAYS.get(source, 0) + MAX_EXTRA_DAYS)
    return as_of <= ceiling

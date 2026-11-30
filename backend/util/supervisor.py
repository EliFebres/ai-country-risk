"""The `run` command: one main-thread loop that ticks the prices poller and runs the ETL when it is due.

Due is read from the data (the newest ``risk_snapshot`` older than ``ETL_MAX_AGE_DAYS``, or none), never
the clock, so a fresh deploy runs at once, a restart does nothing and a month off runs once; the ETL runs inline.
"""

from __future__ import annotations

import logging
import signal
import threading
from datetime import date, datetime, timezone
from types import FrameType
from typing import Any

from backend.data_fetching import prices_loop
from backend.data_upsert import feeds, store
from backend.util import roster as roster_mod, pipeline
from backend.data_fetching import market_config

logger = logging.getLogger(__name__)

#: Ratings older than this mean the ETL is due. The ETL is a weekly job.
ETL_MAX_AGE_DAYS = 7

#: A failing ETL leaves the ratings stale and so retries every tick; this caps it, since each
#: attempt is a full pass over the roster against paid APIs.
MAX_ETL_ATTEMPTS_PER_DAY = 3

#: No snapshot newer than this is an alert. One day past `ETL_MAX_AGE_DAYS`, so a daily check
#: that ran the ETL successfully never trips it.
ALERT_STALE_DAYS = 8


class Supervisor:
    """The `run` loop; its only cross-tick state is the attempt cap, a rate limit rather than a schedule."""

    def __init__(self) -> None:
        """Hold the prices daemon, the stop event and today's attempt count."""
        self.prices = prices_loop.PricesDaemon()
        self._stop = threading.Event()
        self._attempts_day: date | None = None
        self._attempts_today = 0

    def _install_signals(self) -> None:
        """Make SIGINT and SIGTERM stop the loop after the tick in flight.

        Its own handler rather than the prices daemon's, so `prices` and `run` stay independent.
        """
        def _handler(signum: int, _frame: FrameType | None) -> None:
            """Ask the loop to stop once the tick in flight finishes."""
            logger.info("Received signal %s; shutting down after this tick.", signum)
            self._stop.set()

        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                signal.signal(sig, _handler)
            except (ValueError, OSError):
                pass  # not in the main thread / unsupported on this platform

    # -- the ETL decision ---------------------------------------------------
    def _record_attempt(self, today: date) -> None:
        """Count one ETL attempt against `today`, resetting the count on a new day."""
        if self._attempts_day != today:
            self._attempts_day = today
            self._attempts_today = 0
        self._attempts_today += 1

    def etl_is_due(self, now: datetime) -> bool:
        """Return whether the ETL is due, from the age of the newest stored rating, logging the answer.

        Logged either way, since a supervisor that silently does nothing looks stuck.

        Args:
            now: The tick's UTC instant.

        Returns:
            True if no rating is stored or the newest is older than `ETL_MAX_AGE_DAYS`;
            False if not, if today's attempt cap is spent, or if the database cannot be read.
        """
        today = now.date()  # UTC, the same calendar the ETL stamps as_of with
        if self._attempts_day == today and self._attempts_today >= MAX_ETL_ATTEMPTS_PER_DAY:
            logger.warning(
                "ETL: %d attempts already today (cap %d); holding off until tomorrow. "
                "If ratings are still stale, the ETL is failing - check the log above.",
                self._attempts_today, MAX_ETL_ATTEMPTS_PER_DAY,
            )
            return False

        try:
            last = feeds.read_latest_snapshot_date()
        except Exception as e:  # noqa: BLE001 - a DB blip must not kill the loop
            logger.warning("ETL: could not read the last snapshot date (%s); skipping this tick.", e)
            return False

        if last is None:
            logger.info("ETL: no ratings in the database at all; due (threshold %dd).", ETL_MAX_AGE_DAYS)
            return True

        age = (now.date() - last).days
        due = age > ETL_MAX_AGE_DAYS
        logger.info(
            "ETL: last ratings %s (%dd old), threshold %dd -> %s.",
            last, age, ETL_MAX_AGE_DAYS, "RUN" if due else "skip",
        )
        return due

    def maybe_run_etl(self, now: datetime) -> date | None:
        """Run the ETL if it is due; a failed ETL is logged, not raised.

        Args:
            now: The tick's UTC instant.

        Returns:
            The UTC date the ETL ran on (failed or not), or None if it was not due.
        """
        if not self.etl_is_due(now):
            return None
        self._record_attempt(now.date())
        logger.info("ETL: starting (attempt %d today). The price feed pauses until it finishes.",
                    self._attempts_today)
        started = datetime.now(timezone.utc)
        try:
            pipeline.run_etl()
        except Exception as e:  # noqa: BLE001 - one failed ETL must not kill the loop
            logger.exception("ETL: failed after %ds: %s",
                             round((datetime.now(timezone.utc) - started).total_seconds()), e)
            return now.date()
        logger.info("ETL: finished in %ds.",
                    round((datetime.now(timezone.utc) - started).total_seconds()))
        # The date run_etl stamps with: it reads the UTC clock once, at its start.
        return now.date()

    # -- the alert ------------------------------------------------------------
    def alerts(self, now: datetime, ran_on: date | None) -> list[dict[str, Any]]:
        """Return what is wrong after the ETL decision, logging each as one ``ALERT:`` line.

        Unscored roster countries on the run's date (a failed country does not fail the run),
        or no snapshot newer than `ALERT_STALE_DAYS`; each also writes an 'alert' `run_ledger` row.

        Args:
            now: The tick's UTC instant.
            ran_on: The date the ETL ran on this tick, or None if it did not run.

        Returns:
            One dict per alert, keyed by ``kind`` (unscored, stale or unreadable); empty if all is well.
        """
        found: list[dict[str, Any]] = []
        today = now.date()
        try:
            if ran_on is not None:
                roster = [c["iso2"] for c in roster_mod.COUNTRY_ROSTER]
                scored = feeds.read_scored_on(ran_on)
                unscored = [c for c in roster if c not in scored]
                if unscored:
                    found.append({"kind": "unscored", "run_date": ran_on.isoformat(),
                                  "unscored": unscored, "scored": len(roster) - len(unscored),
                                  "roster": len(roster)})
            last = feeds.read_latest_snapshot_date()
            age = None if last is None else (today - last).days
            if age is None or age > ALERT_STALE_DAYS:
                found.append({"kind": "stale", "last_snapshot": last.isoformat() if last else None,
                              "stale_days": age, "threshold_days": ALERT_STALE_DAYS})
        except Exception as e:  # noqa: BLE001 - not knowing is itself worth an alert
            found.append({"kind": "unreadable", "error": str(e)[:300]})

        for a in found:
            line = _alert_line(a)
            logger.warning("ALERT: %s", line)
            try:
                store.write_ledger(job_type="alert", run_date=today, status="error",
                                   started_at=datetime.now(timezone.utc),
                                   finished_at=datetime.now(timezone.utc),
                                   detail=a, error=line)
            except Exception as e:  # noqa: BLE001
                logger.error("ALERT: could not write the run_ledger row: %s", e)
        return found

    def run_once(self, now: datetime | None = None) -> int:
        """Run one tick and the alert check: the form the daily scheduled task runs.

        Args:
            now: The tick's UTC instant; None reads the clock.

        Returns:
            The exit code: 0 if all is well, 1 if any alert was raised.
        """
        now = now or datetime.now(timezone.utc)
        self.prices.load_state()
        try:
            self.prices.tick(now)
        except Exception as e:  # noqa: BLE001
            logger.exception("prices tick failed: %s", e)
        ran_on = self.maybe_run_etl(now)
        found = self.alerts(now, ran_on)
        logger.info("Supervisor --once: %s, %d alert(s).",
                    f"ETL ran on {ran_on}" if ran_on else "ETL not run", len(found))
        return 1 if found else 0

    # -- the loop -----------------------------------------------------------
    def tick(self, now: datetime | None = None) -> None:
        """Run one price tick, then the ETL if it is due, then the alert check if the ETL ran.

        Prices first: the cheap half, and every ETL run then follows a fresh price tick.

        Args:
            now: The tick's UTC instant; None reads the clock.
        """
        now = now or datetime.now(timezone.utc)
        try:
            self.prices.tick(now)
        except Exception as e:  # noqa: BLE001
            logger.exception("prices tick failed: %s", e)
        ran_on = self.maybe_run_etl(now)
        if ran_on is not None:
            self.alerts(now, ran_on)

    def run(self) -> None:
        """Tick every `PRICES_POLL_SECONDS` until a stop signal arrives."""
        self._install_signals()
        self.prices.load_state()
        poll = market_config.PRICES_POLL_SECONDS
        logger.info(
            "Supervisor started (poll=%ss, ETL when ratings exceed %dd old). "
            "Running until stopped - press Ctrl-C to quit.",
            poll, ETL_MAX_AGE_DAYS,
        )
        while not self._stop.is_set():
            started = datetime.now(timezone.utc)
            try:
                self.tick(started)
            except Exception as e:  # noqa: BLE001 - never let one tick kill the loop
                logger.exception("Tick failed: %s", e)
            elapsed = (datetime.now(timezone.utc) - started).total_seconds()
            sleep_s = max(1.0, poll - elapsed)
            if not self._stop.is_set():
                logger.info("Idle - next tick in %ds (Ctrl-C to stop).", round(sleep_s))
            self._stop.wait(sleep_s)
        logger.info("Supervisor stopped.")


def _alert_line(a: dict[str, Any]) -> str:
    """Return the one-line text of an alert dict."""
    if a["kind"] == "unscored":
        return (f"the {a['run_date']} run scored {a['scored']}/{a['roster']}; "
                f"unscored: {', '.join(a['unscored'])}")
    if a["kind"] == "stale":
        if a["last_snapshot"] is None:
            return "no snapshot in the database at all"
        return (f"no snapshot newer than {a['threshold_days']} days "
                f"(last {a['last_snapshot']}, {a['stale_days']} days ago)")
    return f"could not read the snapshot dates: {a.get('error')}"


def _stamp(command: str, what: str) -> None:
    """Print the line that marks where a `run` begins or ends in its appended log.

    ``=== 2026-11-29T22:15:03Z run --once: started ===``: the rest of the log is bare lines,
    so these put a time on them.
    """
    print(f"=== {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')} {command}: {what} ===", flush=True)


def run_supervisor(once: bool = False) -> int:
    """Run the supervisor, stamping its start and end: ``python -m backend.main run [--once]``.

    Args:
        once: One tick and the alert check, then exit, instead of looping.

    Returns:
        The exit code: 0 if all is well, 1 if `--once` raised an alert; always 0 for the loop.
    """
    command = "run --once" if once else "run"
    _stamp(command, "started")
    try:
        code = Supervisor().run_once() if once else (Supervisor().run() or 0)
    except BaseException as e:
        _stamp(command, f"aborted by {type(e).__name__}, traceback on stderr")
        raise
    _stamp(command, f"finished, exit {code}")
    return code

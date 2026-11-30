"""The supervisor: one process, started once and left alone.

This is what a deployment runs. A single loop in the main thread ticks the
prices poller on its existing cadence and, on every tick, asks whether the ETL
is due.

Whether it is due is read from the data, not from the clock and not from when
the process happened to start. Every tick reads the newest ``risk_snapshot``
date - the table the ETL actually writes - and runs the ETL when it is older
than ``ETL_MAX_AGE_DAYS`` or missing entirely. Startup is not an event; it is
just the first tick, asking the same question every other tick asks. That gives,
without a marker table and without a schema change:

  * a fresh deploy against an empty database runs immediately
  * a restart after a successful run this week does nothing
  * a restart after a crash that missed last week's run catches up on the first tick
  * a machine that was off for a month runs once, not four times

Asking the data rather than recording an attempt also means a failed ETL leaves
the age growing, so the next tick retries - which is correct, and is why the
per-day attempt cap exists: a persistently failing ETL must not hammer the
upstream APIs, and its failure must be visible in the log rather than silent.

The loop is in the main thread because the prices daemon installs its
SIGINT/SIGTERM handlers there, and signal.signal is a no-op anywhere else. The
ETL runs inline, so a long ETL is a gap in the price feed - the deliberate
trade for one loop, one thread, and no shared state to get wrong.
"""

import logging
import signal
import threading
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional

from backend.data_fetching import prices_loop
from backend.data_upsert import feeds, store
from backend.util import roster as roster_mod, pipeline
from backend.data_fetching import market_config

logger = logging.getLogger("supervisor")

#: Ratings older than this mean the ETL is due. The ETL is a weekly job.
ETL_MAX_AGE_DAYS = 7

#: A persistently failing ETL retries, but not without limit: each attempt is a
#: full pass over the roster against paid APIs.
MAX_ETL_ATTEMPTS_PER_DAY = 3

#: No snapshot newer than this is an alert: the week was due a day ago and
#: nothing landed. One day past `ETL_MAX_AGE_DAYS`, so a daily check that ran
#: the ETL successfully never trips it.
ALERT_STALE_DAYS = 8


class Supervisor:
    """Cross-tick state: only the attempt cap, which is a rate limit, not a schedule."""

    def __init__(self) -> None:
        self.prices = prices_loop.PricesDaemon()
        self._stop = threading.Event()
        self._attempts_day: Optional[date] = None
        self._attempts_today = 0

    def _install_signals(self) -> None:
        """Own stop signal, rather than reaching into the daemon's.

        The same cooperative shutdown the prices command uses: the handler only
        sets the event, the tick in flight finishes, then the loop exits. Kept
        here rather than borrowed from PricesDaemon so that the two commands
        stay independent - `prices` still runs its own loop, untouched.
        """
        def _handler(signum, _frame):
            logger.info("Received signal %s; shutting down after this tick.", signum)
            self._stop.set()

        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                signal.signal(sig, _handler)
            except (ValueError, OSError):
                pass  # not in the main thread / unsupported on this platform

    # -- the ETL decision ---------------------------------------------------
    def _record_attempt(self, today: date) -> None:
        if self._attempts_day != today:
            self._attempts_day = today
            self._attempts_today = 0
        self._attempts_today += 1

    def etl_is_due(self, now: datetime) -> bool:
        """Ask the database how old the ratings are, and say so either way.

        Logged on every check, not only when it acts: a supervisor that silently
        decides to do nothing is indistinguishable from one that is stuck.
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

    def maybe_run_etl(self, now: datetime) -> Optional[date]:
        """Run the ETL if it is due. Returns the UTC date it ran on, or None."""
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
    def alerts(self, now: datetime, ran_on: Optional[date]) -> List[Dict[str, Any]]:
        """What is wrong after the ETL decision, each recorded and said in one line.

        Two conditions, both read from the database:
          * the week was due and ran, but some roster country has no snapshot
            for the run's date (`pipeline.run_etl` catches each country's
            failure, so the run itself finishes 'ok' with countries missing);
          * no snapshot newer than `ALERT_STALE_DAYS` exists at all - the ETL
            failed, or never got to run.
        Each writes a `run_ledger` row with job_type 'alert' and status 'error'.
        """
        found: List[Dict[str, Any]] = []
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
            print(f"ALERT: {line}", flush=True)
            try:
                store.write_ledger(job_type="alert", run_date=today, status="error",
                                   started_at=datetime.now(timezone.utc),
                                   finished_at=datetime.now(timezone.utc),
                                   detail=a, error=line)
            except Exception as e:  # noqa: BLE001
                logger.error("ALERT: could not write the run_ledger row: %s", e)
        return found

    def run_once(self, now: Optional[datetime] = None) -> int:
        """One tick and the alert check, then return an exit code (0 = all well).

        The form a daily scheduled task runs: on the six days the week is not
        due it reads two dates and exits without spending anything.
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
    def tick(self, now: Optional[datetime] = None) -> None:
        """Prices first, then the ETL question.

        Prices first because it is the cheap half, and because it means every
        ETL run is preceded by a fresh price tick rather than followed by a
        stale one.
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


def _alert_line(a: Dict[str, Any]) -> str:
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
    """One line marking where a `run` begins or ends in a log appended to forever.

    ``=== 2026-11-29T22:15:03Z run --once: started ===``: the UTC instant, the
    command, what happened. The rest of the log is bare lines, so these are what
    puts a time on them.
    """
    print(f"=== {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')} {command}: {what} ===", flush=True)


def run_supervisor(once: bool = False) -> int:
    """The dispatch target for ``python -m backend.main run [--once]``."""
    command = "run --once" if once else "run"
    _stamp(command, "started")
    try:
        code = Supervisor().run_once() if once else (Supervisor().run() or 0)
    except BaseException as e:
        _stamp(command, f"aborted by {type(e).__name__}, traceback on stderr")
        raise
    _stamp(command, f"finished, exit {code}")
    return code

"""The one executable.

    python -m backend.main etl              # the weekly ETL
    python -m backend.main prices           # the live-prices poll loop (--once for a single tick)
    python -m backend.main run              # the supervisor: both, one process
    python -m backend.main forecast-report  # the forecast ledger (also: bootstrap, report, forecast-export)
    python -m backend.main replay ...       # stored weeks through another model (--help for the flags)
    python -m backend.main benchmark ...    # a candidate model against the stored references (costs money)
    python -m backend.main backup           # every table to CSV, read-only (also: audit, week-report, readonly-role)

Argument parsing and dispatch only: each command is a row in `COMMANDS` and `FLAGS`, its handler
imported by name only once chosen. Every command but `benchmark` first prints the command, the
project root and the database it resolved (password stripped), after loading and checking backend/.env.
"""

from __future__ import annotations

import argparse
import pathlib
import sys
from collections.abc import Callable
from importlib import import_module
from typing import Any, NamedTuple

# --- Make "backend/" importable ----------------------------------------------
# The repo root must be on sys.path before the first backend.* import (a PEP 420 namespace
# package), so this duplicates util/paths.py, which an invariant test checks it agrees with.
_REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from backend.util import env, log, paths  # noqa: E402  (must follow the sys.path insert)


class Command(NamedTuple):
    """One command: the module and function that handle it, and its help line."""

    module: str
    function: str
    help: str


COMMANDS: dict[str, Command] = {
    "etl": Command(
        "backend.util.pipeline", "run_etl",
        "run the weekly ETL once: panels, calendar, IMF, per-country scoring, alerts",
    ),
    "prices": Command(
        "backend.data_fetching.prices_loop", "run_daemon",
        "poll live market prices continuously (--once for a single tick)",
    ),
    "run": Command(
        "backend.util.supervisor", "run_supervisor",
        "the supervisor: prices continuously, the ETL when the data says it is due",
    ),
    "bootstrap": Command(
        "backend.data_upsert.store", "ensure_schema",
        "build an empty database into the full twelve-table schema",
    ),
    "report": Command(
        "backend.llm.quality_report", "run_report",
        "the weekly quality report: state per country, and what changed against its own history",
    ),
    "forecast-report": Command("backend.llm.forecast.report", "run_report",
                               "the forecast ledger: grade matured outlooks, then hit rates, Brier, calibration, systematic errors"),
    "forecast-export": Command("backend.llm.forecast.export", "run_export",
                               "the matured outlooks with payloads and grades, as JSONL under backend/data/exports/"),
    "replay": Command("backend.llm.replay", "run_replay",
                      "re-score stored weeks through another model from the database alone, into snapshot_diagnostic"),
    "backup": Command("backend.data_upsert.backup", "run_backup",
                      "every table of the database to CSV under backend/data/backups/, read-only"),
    "audit": Command("backend.data_upsert.audit", "run_audit",
                     "does the record say what the code means: read-only checks, a JSON report under "
                     "backend/data/reports/"),
    "week-report": Command("backend.data_upsert.week_report", "run_week_report",
                           "one week, every country, from the database, read-only: JSON and Markdown under "
                           "backend/data/reports/"),
    "readonly-role": Command("backend.data_upsert.readonly_role", "run_readonly_role",
                             "the frontend's read-only role: create it (or rotate its password), prove what "
                             "it cannot do, or read an outlook as it"),
    "benchmark": Command("backend.benchmark.run", "run_benchmark",
                         "a candidate model against the production instrument's stored references: the scorer "
                         "on six frozen payloads, the gate on 60 hand-labelled articles; costs money, no database"),
}

#: Commands that never open a database: no database is resolved or announced.
NO_DATABASE = {"benchmark"}

# Each command's flags, passed to its handler by name. A command absent here takes none.
FLAGS: dict[str, list[tuple[str, dict[str, Any]]]] = {
    "prices": [("--once", {"action": "store_true", "help": "run a single tick and exit, instead of looping"})],
    "etl": [
        ("--test-set", {"action": "store_true", "help": "run only the test-set countries (roster_mod.TEST_SET)"}),
        ("--countries", {"nargs": "+", "metavar": "ISO2",
                         "help": "run only these roster countries, e.g. to re-run one after a failure"}),
        ("--dry-run", {"action": "store_true",
                       "help": "run the week against a local stand-in seeded read-only from production; write one "
                               "report per country under backend/data/reports/dry-run/<date>/, never the database"}),
    ],
    "backup": [("--label", {"default": "", "help": "added to the filenames, e.g. before-migration"})],
    "audit": [
        ("--label", {"default": "", "help": "names the report, audit_<label>.json; default today's UTC date"}),
        ("--only", {"default": "", "help": "comma-separated check names, e.g. stamps,caches; default all"}),
    ],
    "week-report": [
        ("run_date", {"help": "the run_date to report, YYYY-MM-DD"}),
        ("--log", {"default": "", "help": "that day's run log, from which the story counts are read"}),
    ],
    "readonly-role": [
        ("action", {"choices": ("create", "prove", "outlook"),
                    "help": "create the role (printing a new login once, never storing it), prove what it "
                            "cannot do, or read one country's outlook as it"}),
        ("--rotate", {"action": "store_true", "help": "with create: set a new password and print the login once"}),
        ("--iso2", {"default": "PT", "help": "with outlook: the country to read"}),
    ],
    "run": [("--once", {"action": "store_true",
                        "help": "one tick, then exit: the form a daily scheduled task runs"})],
    "replay": [
        ("--model", {"required": True, "help": "the model id to replay through"}),
        ("--params", {"default": "none", "help": "reasoning effort, or gpt4o for the legacy request shape"}),
        ("--countries", {"nargs": "+", "required": True, "help": "ISO-2 codes"}),
        ("--from", {"dest": "from_date", "required": True, "help": "first run_date, inclusive"}),
        ("--to", {"dest": "to_date", "required": True, "help": "last run_date, inclusive"}),
        ("--cap-usd", {"type": float, "default": 1.0, "help": "metered spend ceiling for the whole replay"}),
        ("--role", {"choices": ("scorer", "gate"), "default": "scorer", "help": "which model's role is replayed"}),
        ("--project-only", {"action": "store_true", "help": "print the cost projection and stop"}),
        ("--kind", {"choices": ("replay", "rescore"), "default": "replay",
                    "help": "the diagnostic kind written; rescore: the kind used when measuring a model switch"}),
    ],
    "benchmark": [
        ("--model", {"required": True, "help": "the candidate model id (priced in util/usage.py)"}),
        ("--effort", {"default": None, "help": "the scorer's reasoning effort (none, low, medium, high, xhigh, "
                                               "max); unset sends no effort parameter"}),
        ("--gate-effort", {"default": None, "help": "the gate's reasoning effort, if not --effort"}),
        ("--cap-usd", {"type": float, "default": 1.0, "help": "refuse a projection above this; the meter holds it too"}),
        ("--project-only", {"action": "store_true", "help": "print the cost projection and stop"}),
    ],
}


def _resolve(command: str) -> Callable[..., Any]:
    """Import a handler only once its command has been chosen, so one broken import stops nothing else."""
    spec = COMMANDS[command]
    return getattr(import_module(spec.module), spec.function)


def _build_parser() -> argparse.ArgumentParser:
    """Build the parser: one subcommand per `COMMANDS` row, with its `FLAGS`."""
    parser = argparse.ArgumentParser(
        prog="python -m backend.main",
        description="AI Country Risk backend. One executable, thirteen commands.",
    )
    subparsers = parser.add_subparsers(dest="command", metavar="command", required=True)
    for name, spec in COMMANDS.items():
        sub = subparsers.add_parser(name, help=spec.help, description=spec.help)
        for flag, options in FLAGS.get(name, ()):
            sub.add_argument(flag, **options)
    return parser


def main(argv: list[str] | None = None) -> None:
    """Parse the command line, check the environment, and run the chosen command's handler.

    Args:
        argv: The arguments after the program name; None reads `sys.argv`.

    Raises:
        SystemExit: On a usage error, a missing required key, or a `run` that exits non-zero.
    """
    env.utf8_console()
    # The one logging setup (util/log.py); nowhere else configures logging.
    log.configure()
    args = _build_parser().parse_args(argv)

    # Load, validate and announce before the handler is imported, so a missing key is named first.
    env.load()
    env.require(args.command)
    if args.command not in NO_DATABASE:
        env.announce(args.command, paths.PROJECT_ROOT)

    options = {k: v for k, v in vars(args).items() if k != "command"}
    if args.command == "etl":
        dry = options.pop("dry_run")
        options = {"only": etl_selection(options.pop("test_set"), options.pop("countries"))}
        options = {k: v for k, v in options.items() if v}
        if dry:
            from backend.util import dry_run

            dry_run.run(**options)
            return
    result = _resolve(args.command)(**options)
    if args.command == "bootstrap":
        print_bootstrap(result)
    if args.command == "run" and isinstance(result, int) and result:
        sys.exit(result)


def etl_selection(test_set: bool, countries: list[str] | None) -> list[str] | None:
    """Return the `only` list for `etl`, or None for the whole roster.

    An unknown code is refused, since `run_etl` would otherwise run nothing and exit cleanly.

    Args:
        test_set: `--test-set`: the roster's `TEST_SET`.
        countries: `--countries`: ISO-2 codes in any case, or None.

    Returns:
        The upper-cased codes, `TEST_SET`, or None when neither flag was given.

    Raises:
        SystemExit: If both flags are given, or a code is not in the roster.
    """
    from backend.util import roster as roster_mod

    if test_set and countries:
        raise SystemExit("etl: --test-set and --countries are exclusive")
    if test_set:
        return list(roster_mod.TEST_SET)
    if not countries:
        return None
    roster = {c["iso2"] for c in roster_mod.COUNTRY_ROSTER}
    wanted = [c.upper() for c in countries]
    unknown = [c for c in wanted if c not in roster]
    if unknown:
        raise SystemExit(f"etl: not in the roster: {', '.join(unknown)}")
    return wanted


def print_bootstrap(present: dict[str, bool]) -> None:
    """Print what bootstrap verified: each table, then the drift check.

    Args:
        present: Table name to whether it was verified, as `store.ensure_schema` returns it.
    """
    from backend.data_upsert import store

    print(f"[bootstrap] {sum(present.values())}/{len(present)} tables present")
    for name, ok in present.items():
        print(f"  {name:<26} verify={ok}")
    drifted = store.schema_drift()
    print("[bootstrap] drift: clean" if not drifted else f"[bootstrap] drift: {drifted}")


if __name__ == "__main__":
    main()

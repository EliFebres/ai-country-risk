"""Back up every table of the database to CSV over read-only connections, never overwriting a file.

One file per table, `backend/data/backups/YYYY-MM-DD-<db>[-<label>]-<table>.csv`; it restores
with `\\copy` into a freshly bootstrapped database (docs/operations.md).

    python -m backend.main backup [--label before-x]
"""

from __future__ import annotations

import datetime as dt
import pathlib
import re

from backend.data_upsert import schema, store
from backend.util import db, paths

BACKUP_DIR = paths.PROJECT_ROOT / "backend" / "data" / "backups"


def backup_paths(database: str, today: dt.date, label: str = "",
                 directory: pathlib.Path | None = None) -> dict[str, pathlib.Path]:
    """Return where each table's CSV goes; the database name is always in the file name.

    Args:
        database: The database's name, as `db.announce` reports it.
        today: The backup's date, the first part of every file name.
        label: An optional tag for a second backup on the same day.
        directory: The folder to write into; `BACKUP_DIR` when None.

    Returns:
        Each table in `schema.TABLES` mapped to its CSV path.

    Raises:
        ValueError: If the label holds anything but letters, digits, `-` and `_`.
    """
    if label and not re.fullmatch(r"[A-Za-z0-9_-]+", label):
        raise ValueError(f"label {label!r}: letters, digits, - and _ only")
    directory = directory or BACKUP_DIR
    stem = "-".join(p for p in (today.isoformat(), database, label) if p)
    return {t: directory / f"{stem}-{t}.csv" for t in schema.TABLES}


def run_backup(label: str = "") -> dict[str, int]:
    """Dump every table to CSV and print one line per table (`main.py backup`).

    Args:
        label: An optional tag for a second backup on the same day.

    Returns:
        Each table mapped to the number of rows written.

    Raises:
        SystemExit: If any of today's files already exists.
        ValueError: If the label holds anything but letters, digits, `-` and `_`.
    """
    host, database = db.announce()
    files = backup_paths(database, dt.datetime.now(dt.timezone.utc).date(), label)
    taken = [str(p) for p in files.values() if p.exists()]
    if taken:
        raise SystemExit(f"backup: refusing to overwrite {len(taken)} file(s), e.g. {taken[0]}; "
                         f"pass --label to take a second backup today")
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    with db.read_only():
        for table, path in files.items():
            counts[table] = store.dump_table_csv(table, path)
            print(f"[backup] {table:<26} {counts[table]:>8} rows -> {path.name}")
    print(f"[backup] {database} on {host}: {len(counts)} tables, {sum(counts.values())} rows in {BACKUP_DIR}")
    return counts

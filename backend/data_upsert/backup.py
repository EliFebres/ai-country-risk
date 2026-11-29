"""Back up every table of the selected database to CSV, read-only.

    RISK_DB_TARGET=prod python -m backend.main backup [--label before-x]

One file per table, `backend/data/backups/YYYY-MM-DD-<target>-<db>[-<label>]-<table>.csv`,
so a filename says which database it came from without anyone having to
remember (`neondb` is the name of both). The folder is gitignored. Every
connection is read-only, and an existing file is never overwritten: a second
backup on the same day takes a label.

`pg_dump` is not installed on the machine that runs this, and CSV with a
header restores into a freshly bootstrapped database with `\\copy`; see
docs/production.md.
"""

from __future__ import annotations

import datetime as dt
import pathlib
import re
from typing import Dict, Optional

from backend.data_upsert import schema, store
from backend.util import db, paths

BACKUP_DIR = paths.PROJECT_ROOT / "backend" / "data" / "backups"


def backup_paths(target: str, database: str, today: dt.date, label: str = "",
                 directory: Optional[pathlib.Path] = None) -> Dict[str, pathlib.Path]:
    """Where each table's CSV goes. The target is always in the name."""
    if label and not re.fullmatch(r"[A-Za-z0-9_-]+", label):
        raise ValueError(f"label {label!r}: letters, digits, - and _ only")
    directory = directory or BACKUP_DIR
    stem = "-".join(p for p in (today.isoformat(), target, database, label) if p)
    return {t: directory / f"{stem}-{t}.csv" for t in schema.TABLES}


def run_backup(label: str = "") -> Dict[str, int]:
    """Dump all twelve tables. Returns {table: rows}."""
    target = db.announce()
    _, database = db.where()
    files = backup_paths(target, database, dt.datetime.now(dt.timezone.utc).date(), label)
    taken = [str(p) for p in files.values() if p.exists()]
    if taken:
        raise SystemExit(f"backup: refusing to overwrite {len(taken)} file(s), e.g. {taken[0]}; "
                         f"pass --label to take a second backup today")
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    counts: Dict[str, int] = {}
    with db.read_only():
        for table, path in files.items():
            counts[table] = store.dump_table_csv(table, path)
            print(f"[backup] {table:<26} {counts[table]:>8} rows -> {path.name}")
    print(f"[backup] {target}: {len(counts)} tables, {sum(counts.values())} rows in {BACKUP_DIR}")
    return counts

"""Run the whole test suite: no network, no database, no model, no spend.

    python backend/test.py             # everything
    python backend/test.py -k invariant # pytest args pass straight through

A test that needs a live service belongs behind an explicit opt-in variable, never behind
``DATABASE_URL``, so that a bare run can never reach production.
"""

from __future__ import annotations

import pathlib
import subprocess
import sys

if __name__ == "__main__":
    root = pathlib.Path(__file__).resolve().parent.parent
    sys.exit(subprocess.call(
        [sys.executable, "-m", "pytest", "backend/testing", *sys.argv[1:]],
        cwd=root))

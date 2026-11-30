"""Where the project lives on disk: one resolver, anchored on this file.

Anchoring on this file makes every path independent of the directory the process started in.
"""

from __future__ import annotations

from pathlib import Path

#: ``<repo>/backend/util`` - this file's own directory.
UTIL_DIR = Path(__file__).resolve().parent

#: ``<repo>/backend``
BACKEND_DIR = UTIL_DIR.parent

#: ``<repo>`` - the directory that must be on ``sys.path`` for ``backend.*``
#: imports to resolve, since the package has no ``__init__.py`` (a PEP 420 namespace package).
PROJECT_ROOT = BACKEND_DIR.parent

#: ``<repo>/backend/data`` - everything the backend keeps on disk outside the
#: database. Not created here; the writer creates it.
DATA_DIR = BACKEND_DIR / "data"

#: ``<repo>/backend/data/wb_panel_wide`` - the Hive-partitioned World Bank
#: panel, written by data_fetching and read back by the ETL.
PANEL_DIR = DATA_DIR / "wb_panel_wide"

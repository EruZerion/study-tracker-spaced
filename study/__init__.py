"""Study Tracker Spaced - a spaced-repetition study tracker built on SM-2.

The package is split into small, independently testable modules:

``study.db``         SQLite schema, migrations and data access helpers.
``study.sm2``        Pure SM-2 scheduling math (no I/O).
``study.scheduler``  Due-card queries and review scheduling.
``study.stats``      Retention, streak and forecast statistics.
``study.io_csv``     CSV import/export with header validation.
``study.cli``        argparse command line interface.
"""

from __future__ import annotations

__version__ = "0.1.0"

__all__ = ["__version__"]

"""Entry point so the CLI can be run as ``python -m study``."""

from __future__ import annotations

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())

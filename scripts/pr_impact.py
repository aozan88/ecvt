#!/usr/bin/env python3
"""`ecvt pr` from a checkout (M7-T3; moved into the package in M8-T11): see `ecvt/pr_impact.py`."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ecvt.pr_impact import main  # after the path is set

if __name__ == "__main__":
    sys.exit(main())

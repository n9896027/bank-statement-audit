#!/usr/bin/env python3
"""Run bsaudit without installing: ``python3 bsaudit.py FILE...``."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from bsaudit.cli import main  # noqa: E402

if __name__ == "__main__":
    main()

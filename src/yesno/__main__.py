"""Module entrypoint for `python -m yesno`."""

from __future__ import annotations

import sys

from yesno.cli import main

if __name__ == "__main__":
    sys.exit(main())

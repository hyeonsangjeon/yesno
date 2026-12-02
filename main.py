"""Backward-compatible entrypoint shim for `python main.py`.

Defaults to launching the hardened live YES/NO poll mode on 127.0.0.1 when run
without subcommand arguments, or forwards CLI arguments directly to `yesno.cli`.
"""

from __future__ import annotations

import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parent / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from yesno.cli import main  # noqa: E402

if __name__ == "__main__":
    argv = sys.argv[1:] or ["poll"]
    sys.exit(main(argv))

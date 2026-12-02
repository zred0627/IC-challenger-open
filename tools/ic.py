"""Entry point: `python tools/ic.py <command> ...` (see AGENTS.md for the command list)."""

from __future__ import annotations

import sys
from pathlib import Path


def _run() -> int:
    tools_dir = Path(__file__).resolve().parent
    # Own package first, then bundled pure-Python libraries (pypdf, markdown).
    for entry in (tools_dir / "vendor", tools_dir):
        if str(entry) not in sys.path:
            sys.path.insert(0, str(entry))
    from iccalc.cli import main

    return main(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(_run())

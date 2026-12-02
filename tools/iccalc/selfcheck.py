"""`selfcheck`: report the Python runtime and whether Edge is available for PDF rendering."""

from __future__ import annotations

import json
import os
import platform
import sys
from pathlib import Path

EDGE_RELATIVE = Path("Microsoft") / "Edge" / "Application" / "msedge.exe"
# The vendored pypdf needs Python 3.10+ (typing_extensions.Self on 3.10).
MIN_PYTHON = (3, 10)


def python_version_tuple() -> tuple[int, int]:
    return (sys.version_info.major, sys.version_info.minor)


def default_edge_roots() -> list[Path]:
    """Windows program-files roots, taken from the environment (absent on other systems)."""
    roots: list[Path] = []
    for name in ("ProgramFiles(x86)", "ProgramFiles"):
        value = os.environ.get(name)
        if value:
            roots.append(Path(value))
    return roots


def find_edge(edge_roots: list[Path] | None = None) -> Path | None:
    roots = default_edge_roots() if edge_roots is None else edge_roots
    for root in roots:
        candidate = root / EDGE_RELATIVE
        if candidate.is_file():
            return candidate
    return None


def build_report(edge_roots: list[Path] | None = None) -> dict[str, object]:
    """`ok` is False only when Python is older than MIN_PYTHON.

    A missing Edge is not fatal: `render` falls back to HTML output.
    """
    edge = find_edge(edge_roots)
    return {
        "python": platform.python_version(),
        "min_python": ".".join(str(part) for part in MIN_PYTHON),
        "edge": str(edge) if edge is not None else None,
        "ok": python_version_tuple() >= MIN_PYTHON,
    }


def main(argv: list[str]) -> int:
    del argv  # selfcheck takes no arguments
    report = build_report()
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["ok"] else 1

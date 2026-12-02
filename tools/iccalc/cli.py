"""Command dispatcher. All commands are registered here once; later modules only add files."""

from __future__ import annotations

import importlib
import json
import sys
from collections.abc import Callable
from typing import cast

# Command name -> module exposing `main(argv: list[str]) -> int`.
COMMANDS: dict[str, str] = {
    "selfcheck": "iccalc.selfcheck",
    "run": "iccalc.run",
    "calc": "iccalc.receipts",
    "extract": "iccalc.extract",
    "render": "iccalc.render",
}


def _emit_error(message: str) -> int:
    print(json.dumps({"error": message}, ensure_ascii=False))
    return 1


def _is_module_missing(error: ModuleNotFoundError, module_name: str) -> bool:
    """True when the command module itself (or one of its parent packages) is absent."""
    missing = error.name or ""
    return module_name == missing or module_name.startswith(missing + ".")


def main(argv: list[str]) -> int:
    # Windows consoles default to a legacy code page; JSON output must stay UTF-8.
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(encoding="utf-8")

    if not argv:
        return _emit_error("no command given; available: " + ", ".join(COMMANDS))
    command, rest = argv[0], argv[1:]
    module_name = COMMANDS.get(command)
    if module_name is None:
        return _emit_error(f"unknown command: {command}")
    try:
        module = importlib.import_module(module_name)
    except ModuleNotFoundError as error:
        if _is_module_missing(error, module_name):
            return _emit_error(f"{command} not available")
        return _emit_error(f"{command} failed to load: missing module {error.name}")
    entry = getattr(module, "main", None)
    if not callable(entry):
        return _emit_error(f"{command} not available")
    return cast(Callable[[list[str]], int], entry)(rest)

"""`calc`: run one deterministic calculation and write its receipt, or list the available calculations.

    calc <calc_id> --run <run_id> --in <inputs.json>
    calc list

A receipt lands in `.ic-work/<run_id>/calc/<receipt_id>.json`. Stopped calculations get a receipt too
(`status = stopped`, exit code 2): the analysis text must cite it as 【计算停止：<stop_reason>】.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, NoReturn, cast

from iccalc.calc import REGISTRY, CalcDef, CalcResult, CalcStopped
from iccalc.contracts import evaluate
from iccalc.run import RunError, resolve_run_dir, touch_activity

MAX_RECEIPT_ATTEMPTS = 1000
STOP_TAG_TEMPLATE = "【计算停止：{reason}】"


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        raise RunError(f"usage: {message}")


# ---------------------------------------------------------------------------
# Inputs file
# ---------------------------------------------------------------------------


def _parse_float(text: str) -> float | str:
    """Keep literals such as 1e999 as text, so they stop as invalid_value instead of becoming `inf`."""
    number = float(text)
    return number if math.isfinite(number) else text


def _load_inputs(file: str, calc_id: str) -> dict[str, object]:
    path = Path(file).resolve()
    if not path.is_file():
        raise RunError(f"inputs file not found: {file}")
    try:
        # `parse_constant=str` turns NaN / Infinity into text for the same reason.
        data = json.loads(
            path.read_bytes().decode("utf-8-sig"),
            parse_float=_parse_float,
            parse_constant=str,
        )
    except ValueError as error:
        raise RunError(f"inputs file is not valid JSON: {error}") from error
    if not isinstance(data, dict):
        raise RunError(
            'inputs file must be a JSON object: {"calc_id": ..., "inputs": {...}}'
        )
    fields = cast(dict[str, object], data)
    inputs = fields.get("inputs")
    if not isinstance(inputs, dict):
        raise RunError('inputs file needs an "inputs" object')
    declared = fields.get("calc_id")
    if declared is not None and declared != calc_id:
        raise RunError(f"inputs file calc_id {declared!r} does not match {calc_id}")
    return cast(dict[str, object], inputs)


# ---------------------------------------------------------------------------
# Receipts
# ---------------------------------------------------------------------------


def _receipt_body(
    definition: CalcDef,
    inputs: dict[str, object],
    result: CalcResult | None,
    stop: CalcStopped | None,
) -> dict[str, Any]:
    """Everything of the receipt except `receipt_id`."""
    return {
        "calc_id": definition.calc_id,
        "spec_ref": definition.spec_anchor,
        "status": "stopped" if result is None else "ok",
        "inputs": inputs,
        "result": None
        if result is None
        else {
            "value": result.value,
            "unit": result.unit,
            "display": result.display,
            "flags": dict(result.flags),
        },
        "stop_reason": None if stop is None else stop.reason,
    }


def _write_new_receipt(
    calc_dir: Path, run_id: str, body: dict[str, Any]
) -> dict[str, Any]:
    """Claim the next free receipt number by exclusive create; parallel calls never overwrite."""
    calc_dir.mkdir(exist_ok=True)
    tag = run_id[-4:]
    for sequence in range(1, MAX_RECEIPT_ATTEMPTS + 1):
        receipt_id = f"c-{tag}-{sequence:04d}-{body['calc_id']}"
        path = calc_dir / f"{receipt_id}.json"
        receipt = {"receipt_id": receipt_id, **body}
        try:
            with open(path, "x", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
        except FileExistsError:
            continue
        except OSError:
            # A half-written receipt would hold the number but never be readable.
            path.unlink(missing_ok=True)
            raise
        return receipt
    raise RunError(f"no free receipt number after {MAX_RECEIPT_ATTEMPTS} attempts")


def _stdout_payload(
    receipt: dict[str, Any], stop: CalcStopped | None
) -> dict[str, Any]:
    """The receipt plus the ready-to-paste text: `display` goes directly before the `[calc:...]` marker."""
    if stop is None:
        display = cast(dict[str, Any], receipt["result"])["display"]
    else:
        display = STOP_TAG_TEMPLATE.format(reason=stop.reason)
    payload: dict[str, Any] = {
        **receipt,
        "display": display,
        "citation": f"{display}[calc:{receipt['receipt_id']}]",
    }
    if stop is not None:
        payload["detail"] = str(stop)
    return payload


def run_calc(
    calc_id: str, run_id: str, inputs_file: str, workspace: Path | None = None
) -> tuple[dict[str, Any], int]:
    """Return (stdout payload, exit code): 0 = ok, 2 = stopped. Parameter errors raise `RunError` (exit 1)."""
    run_dir = resolve_run_dir(run_id, workspace)
    touch_activity(run_dir)
    definition = REGISTRY.get(calc_id)
    if definition is None:
        raise RunError(
            f"unknown calc_id: {calc_id}; `calc list` shows the available ones"
        )
    inputs = _load_inputs(inputs_file, calc_id)
    result: CalcResult | None = None
    stop: CalcStopped | None = None
    try:
        result = evaluate(calc_id, inputs)
    except CalcStopped as stopped:
        stop = stopped
    body = _receipt_body(definition, inputs, result, stop)
    receipt = _write_new_receipt(run_dir / "calc", run_id, body)
    return _stdout_payload(receipt, stop), 0 if stop is None else 2


def _describe_inputs(definition: CalcDef) -> list[dict[str, Any]]:
    groups = ((definition.inputs, False), (definition.optional_inputs, True))
    return [
        {
            "name": name,
            "shape": shape,
            "kind": definition.kinds.get(name),
            "optional": optional,
        }
        for declared, optional in groups
        for name, shape in declared.items()
    ]


def list_calcs() -> dict[str, Any]:
    return {
        "calcs": [
            {
                "id": definition.calc_id,
                "spec": definition.spec_anchor,
                "spec_pending": definition.spec_pending,
                "inputs": _describe_inputs(definition),
            }
            for definition in REGISTRY.values()
        ]
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: list[str]) -> int:
    try:
        parser = _Parser(prog="ic.py calc")
        parser.add_argument("calc_id")
        parser.add_argument("--run")
        parser.add_argument("--in", dest="inputs_file")
        args = parser.parse_args(argv)
        if args.calc_id == "list":
            if args.run or args.inputs_file:
                raise RunError("usage: calc list takes no arguments")
            payload, code = list_calcs(), 0
        else:
            if not args.run or not args.inputs_file:
                raise RunError(
                    "usage: calc <calc_id> --run <run_id> --in <inputs.json>"
                )
            payload, code = run_calc(args.calc_id, args.run, args.inputs_file)
    except RunError as error:
        print(json.dumps({"error": str(error), **error.extra}, ensure_ascii=False))
        return error.code
    except OSError as error:
        print(
            json.dumps(
                {"error": f"{type(error).__name__}: {error}"}, ensure_ascii=False
            )
        )
        return 1
    print(json.dumps(payload, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

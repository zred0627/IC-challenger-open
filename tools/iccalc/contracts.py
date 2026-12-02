"""Input contract of `calc` (calc-spec §1, §2, §5): shape, unit and period checks, then `compute`.

Every input arrives as `{"value", "unit", "period", "source"}`. `evaluate` turns a raw inputs object into a
`CalcResult` or raises `CalcStopped` with the first stop reason that applies, in this order:
conflict -> missing_input -> invalid_value (shape / finiteness / source label of the generic calcs) ->
unit_mismatch -> period_mismatch ->
whatever `compute` itself reports (domain limits, overflow). Nothing is ever converted or guessed.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from typing import cast

from iccalc.calc import (
    REGISTRY,
    CalcDef,
    CalcResult,
    CalcStopped,
    InputKind,
    Shape,
    Value,
    compute,
)

REQUIRED_FIELDS = ("value", "unit", "period", "source")

# ---------------------------------------------------------------------------
# Units (calc-spec §1)
# ---------------------------------------------------------------------------

# Kinds whose unit string is fixed. Every time input of the registry is a number of years.
_FIXED_UNITS: dict[InputKind, str] = {"ratio": "比率", "multiple": "倍", "time": "年"}
# Counts whose unit the spec names outright (cac: 客户数; unverified_ratio: 项).
_FIXED_COUNT_UNITS: dict[tuple[str, str], str] = {
    ("cac", "new_customers"): "客户",
    ("unverified_ratio", "unverified_count"): "项",
    ("unverified_ratio", "activated_count"): "项",
}
_PER_CUSTOMER_SUFFIX = "/客户"
# Kinds whose inputs must all carry one and the same unit string within a calculation.
_SHARED_UNIT_KINDS: tuple[InputKind, ...] = ("amount", "per_customer_amount", "count")

# Generic scenario calcs: every input's `source` must say whose number it is, so a competitor's or
# an assumed figure cannot pass as the target's.
_ATTRIBUTED_CALCS = frozenset({"relative_multiple", "part_share", "per_unit_value"})
_ATTRIBUTION_LABELS = ("标的：", "外部：", "假设：")


def _check_attribution(definition: CalcDef, sources: Mapping[str, str]) -> None:
    """`sources` are already stripped by `validate_inputs`."""
    if definition.calc_id not in _ATTRIBUTED_CALCS:
        return
    for source in sources.values():
        if not source.startswith(_ATTRIBUTION_LABELS):
            raise CalcStopped(
                "invalid_value",
                "source must start with " + "/".join(_ATTRIBUTION_LABELS),
            )


def _check_units(definition: CalcDef, units: Mapping[str, str]) -> None:
    for name, kind in definition.kinds.items():
        if name not in units:
            continue
        unit = units[name]
        expected = _FIXED_UNITS.get(kind) or _FIXED_COUNT_UNITS.get(
            (definition.calc_id, name)
        )
        if expected is not None and unit != expected:
            raise CalcStopped(
                "unit_mismatch", f"{name} must use the unit {expected}, got {unit}"
            )
        if kind == "per_customer_amount" and not (
            unit.endswith(_PER_CUSTOMER_SUFFIX)
            and unit[: -len(_PER_CUSTOMER_SUFFIX)].strip()
        ):
            raise CalcStopped(
                "unit_mismatch",
                f"{name} must be written as <amount unit>{_PER_CUSTOMER_SUFFIX}, got {unit}",
            )
    for kind in _SHARED_UNIT_KINDS:
        group = {
            name: units[name]
            for name, k in definition.kinds.items()
            if k == kind and name in units
        }
        if len(set(group.values())) > 1:
            listed = ", ".join(f"{name}={unit}" for name, unit in group.items())
            raise CalcStopped(
                "unit_mismatch", f"{kind} inputs must share one unit: {listed}"
            )


# ---------------------------------------------------------------------------
# Periods (calc-spec §2 「期间关系」)
# ---------------------------------------------------------------------------

# Quarter slots [lo, hi) of a year covered by each part designator.
_PART_QUARTERS: dict[str, tuple[int, int]] = {
    "": (0, 4),
    "H1": (0, 2),
    "H2": (2, 4),
    "Q1": (0, 1),
    "Q2": (1, 2),
    "Q3": (2, 3),
    "Q4": (3, 4),
}
_PART_ALIASES = {"上半年": "H1", "下半年": "H2"}
_DASHES = str.maketrans(dict.fromkeys("‐‑‒–—―−~至到", "-"))
_YEAR = r"(?:FY)?([0-9]{4})(?:年度?)?"
_SINGLE_PERIOD = re.compile(_YEAR + r"(H1|H2|Q[1-4]|上半年|下半年)?(E?)")
_SPAN_PERIOD = re.compile(_YEAR + "-" + _YEAR + r"(E?)")
_QUARTERS_PER_YEAR = 4
_YEARS_TOLERANCE = 1e-9


@dataclass(frozen=True)
class _Period:
    """A recognised period: fiscal years `first..last`, optionally one half / quarter of a single year."""

    first: int
    last: int
    part: str
    estimate: bool

    @property
    def single(self) -> bool:
        return self.first == self.last

    @property
    def start(self) -> int:
        """Index of the first quarter covered."""
        return self.first * _QUARTERS_PER_YEAR + _PART_QUARTERS[self.part][0]

    @property
    def end(self) -> int:
        """Index of the quarter after the last one covered."""
        return self.last * _QUARTERS_PER_YEAR + _PART_QUARTERS[self.part][1]


def _normalize_period(text: str) -> str:
    folded = unicodedata.normalize("NFKC", text).upper().translate(_DASHES)
    return "".join(folded.split())


def _parse_period(text: str) -> _Period | None:
    """FY2024 / 2024 / 2024年度 / 2024H1 / 2024Q3 / FY2022-FY2024 / FY2025E; anything else is not recognised."""
    normalized = _normalize_period(text)
    span = _SPAN_PERIOD.fullmatch(normalized)
    if span is not None:
        first, last = int(span.group(1)), int(span.group(2))
        return _Period(first, last, "", bool(span.group(3))) if first < last else None
    single = _SINGLE_PERIOD.fullmatch(normalized)
    if single is None:
        return None
    part = single.group(2) or ""
    year = int(single.group(1))
    return _Period(year, year, _PART_ALIASES.get(part, part), bool(single.group(3)))


def _canonical(text: str) -> _Period | str:
    return _parse_period(text) or _normalize_period(text)


def _mismatch(detail: str) -> CalcStopped:
    return CalcStopped("period_mismatch", detail)


def _need_recognised(
    names: list[str], periods: Mapping[str, str]
) -> dict[str, _Period]:
    parsed: dict[str, _Period] = {}
    for name in names:
        period = _parse_period(periods[name])
        if period is None:
            raise _mismatch(
                f"period of {name} ({periods[name]}) cannot be read; "
                "write it as FY2024, FY2022-FY2024, 2024H1 or 2024Q3"
            )
        parsed[name] = period
    return parsed


# Inputs left out of the period comparison, with the spec line that frees them: durations (kind `time`)
# and selectors carry no period; valuation-date amounts are paired with a period-bound flow by the spec
# itself (ev_to_revenue 「revenue 的期间须在 period 写明」). ltv_to_cac is not exempt: it has its own
# 「期间相同或相邻」 check (`_check_ltv_cac_periods`).
_PERIOD_EXEMPT: dict[str, frozenset[str]] = {
    "top_n_share": frozenset({"n"}),
    "ev_to_revenue": frozenset({"ev"}),
    "ev_to_ebitda": frozenset({"ev"}),
    "ev_from_equity": frozenset({"equity_value"}),
    "pe": frozenset({"equity_value"}),
    "peg": frozenset({"equity_value"}),
    "post_round_ownership": frozenset({"new_shares_issued"}),
    "cac_payback_months": frozenset({"cac"}),
    "revenue_shock_runway": frozenset({"revenue_decline"}),
}
# `ordered_non_overlapping` reads inputs as (earlier, later) in declaration order, except this one
# (calc-spec: history comes before forecast, but the function declares forecast first).
_LATER_DECLARED_FIRST = frozenset({"growth_vs_history_ratio"})
# Inputs are growth rates over spans, not point-in-time values.
_GROWTH_RATE_INPUTS = frozenset({"growth_vs_history_ratio"})


def _check_periods(
    definition: CalcDef, periods: Mapping[str, str], values: Mapping[str, Value]
) -> None:
    rule = definition.period_rule
    if rule == "none":
        return
    names = [name for name in definition.kinds if name in periods]
    if rule == "same_period":
        if definition.calc_id == "ltv_to_cac":
            _check_ltv_cac_periods(periods)
            return
        exempt = _PERIOD_EXEMPT.get(definition.calc_id, frozenset())
        scope = [
            name
            for name in names
            if definition.kinds[name] != "time" and name not in exempt
        ]
        if len({_canonical(periods[name]) for name in scope}) > 1:
            listed = ", ".join(f"{name}={periods[name]}" for name in scope)
            raise _mismatch(f"inputs must cover the same period: {listed}")
        return
    if rule == "span_matches_years":
        _check_span_years(definition, names, periods, values)
        return
    first_name, second_name = names[0], names[1]
    if (
        rule == "ordered_non_overlapping"
        and definition.calc_id in _LATER_DECLARED_FIRST
    ):
        first_name, second_name = second_name, first_name
    parsed = _need_recognised([first_name, second_name], periods)
    first, second = parsed[first_name], parsed[second_name]
    if rule == "adjacent_periods":
        if not _is_next_period(first, second):
            raise _mismatch(
                f"{second_name} must be the period right after {first_name} "
                f"(same half / quarter, next fiscal year): {periods[first_name]} -> {periods[second_name]}"
            )
    elif rule == "ordered_non_overlapping":
        if definition.calc_id in _GROWTH_RATE_INPUTS:
            # A multi-year growth span FY2022-FY2024 grows over 2023-2024 (FY2022 is its base),
            # so a forecast span may start from the history span's last year.
            first_growth_end = first.last
            second_growth_start = second.first if second.single else second.first + 1
            if first_growth_end >= second_growth_start:
                raise _mismatch(
                    f"{first_name} must cover growth years before {second_name}: "
                    f"{periods[first_name]} / {periods[second_name]}"
                )
        elif first.end > second.start:
            raise _mismatch(
                f"{first_name} must end before {second_name} starts: "
                f"{periods[first_name]} / {periods[second_name]}"
            )
    elif rule == "balance_vs_full_year":
        # names = (balance, full-year flow): the flow must be one whole fiscal year, the balance its year end.
        if not (second.single and second.part == "" and first == second):
            raise _mismatch(
                f"{first_name} (balance) and {second_name} (full year) must be the same whole fiscal year: "
                f"{periods[first_name]} / {periods[second_name]}"
            )
    elif rule == "burn_not_after_cash" and second.end > first.end:
        # names = (cash, burn): the burn period may not extend past the cash date.
        raise _mismatch(
            f"{second_name} period must not be later than the {first_name} date: "
            f"{periods[second_name]} / {periods[first_name]}"
        )


def _is_next_period(earlier: _Period, later: _Period) -> bool:
    """Same half / quarter of the next fiscal year."""
    return (
        earlier.single
        and later.single
        and earlier.part == later.part
        and later.first == earlier.first + 1
    )


def _check_ltv_cac_periods(periods: Mapping[str, str]) -> None:
    """calc-spec ltv_to_cac: the two periods are the same, or adjacent in either direction."""
    ltv_text, cac_text = periods["ltv"], periods["cac"]
    if _canonical(ltv_text) == _canonical(cac_text):
        return
    parsed = _need_recognised(["ltv", "cac"], periods)
    ltv, cac = parsed["ltv"], parsed["cac"]
    if not (_is_next_period(ltv, cac) or _is_next_period(cac, ltv)):
        raise _mismatch(
            f"ltv and cac must cover the same or adjacent periods: {ltv_text} / {cac_text}"
        )


def _check_industry_period(
    names: list[str], periods: Mapping[str, str], start: _Period, end: _Period
) -> None:
    """calc-spec implied_cagr: the industry CAGR span must cover the investment period (start -> exit)."""
    if "industry_cagr" not in names:
        return
    industry = _need_recognised(["industry_cagr"], periods)["industry_cagr"]
    if not (industry.first <= start.first and industry.last >= end.last):
        raise _mismatch(
            f"industry_cagr period {periods['industry_cagr']} must cover the investment period "
            f"{periods['current_value']} -> {periods['exit_value']}"
        )


def _check_span_years(
    definition: CalcDef,
    names: list[str],
    periods: Mapping[str, str],
    values: Mapping[str, Value],
) -> None:
    """`years` must equal the distance between the two value periods; an optional industry_cagr span must cover them."""
    amounts = [name for name in names if definition.kinds[name] == "amount"]
    years_name = next(name for name in names if definition.kinds[name] == "time")
    parsed = _need_recognised(amounts, periods)
    start, end = parsed[amounts[0]], parsed[amounts[1]]
    if not (start.single and end.single):
        raise _mismatch(
            f"{amounts[0]} and {amounts[1]} must each be one period, not a span"
        )
    years = values[years_name]
    derived = (end.start - start.start) / _QUARTERS_PER_YEAR
    if isinstance(years, list) or abs(derived - years) > _YEARS_TOLERANCE:
        raise _mismatch(
            f"{years_name}={years} does not match {periods[amounts[0]]} -> {periods[amounts[1]]} ({derived:g} years)"
        )
    _check_industry_period(names, periods, start, end)


# ---------------------------------------------------------------------------
# Input objects
# ---------------------------------------------------------------------------


def _as_mapping(entry: object) -> Mapping[str, object] | None:
    if isinstance(entry, Mapping):
        return cast(Mapping[str, object], entry)
    return None


def _number(raw: object, label: str) -> float:
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise CalcStopped("invalid_value", f"{label} must be a number")
    try:
        number = float(raw)
    except OverflowError as error:
        raise CalcStopped("invalid_value", f"{label} is too large") from error
    if not math.isfinite(number):
        raise CalcStopped("invalid_value", f"{label} must be finite")
    return number


def _value_of(raw: object, shape: Shape, name: str) -> Value:
    if shape == "scalar":
        return _number(raw, name)
    if not isinstance(raw, list) or not raw:
        raise CalcStopped(
            "invalid_value", f"{name} must be a non-empty array of numbers"
        )
    items = cast(list[object], raw)
    return [_number(item, f"{name}[{index}]") for index, item in enumerate(items)]


def _field_problem(spec: Mapping[str, object], field: str) -> bool:
    raw = spec.get(field)
    if field == "value":
        return raw is None
    return not isinstance(raw, str) or not raw.strip()


@dataclass(frozen=True)
class Validated:
    values: dict[str, Value]
    units: dict[str, str]
    periods: dict[str, str]
    sources: dict[str, str]


def validate_inputs(definition: CalcDef, raw: Mapping[str, object]) -> Validated:
    """Check one inputs object against the calculation's declaration; raises `CalcStopped`."""
    specs: dict[str, Mapping[str, object]] = {}
    not_objects: list[str] = []
    for name, entry in raw.items():
        mapping = _as_mapping(entry)
        if mapping is None:
            not_objects.append(name)
        else:
            specs[name] = mapping

    conflicting = [name for name, spec in specs.items() if "candidates" in spec]
    if conflicting:
        raise CalcStopped(
            "conflict", "candidate values disagree for: " + ", ".join(conflicting)
        )

    problems = [
        f"{name}: input absent" for name in definition.inputs if name not in raw
    ]
    for name in definition.kinds:
        if name in not_objects:
            problems.append(
                f"{name}: must be an object with {', '.join(REQUIRED_FIELDS)}"
            )
        elif name in specs:
            problems.extend(
                f"{name}.{field}: required"
                for field in REQUIRED_FIELDS
                if _field_problem(specs[name], field)
            )
    if problems:
        raise CalcStopped("missing_input", "; ".join(problems))

    unknown = [name for name in raw if name not in definition.kinds]
    if unknown:
        raise CalcStopped(
            "invalid_value",
            f"unknown input: {', '.join(unknown)}; expected: {', '.join(definition.kinds)}",
        )

    values: dict[str, Value] = {}
    units: dict[str, str] = {}
    periods: dict[str, str] = {}
    sources: dict[str, str] = {}
    for name in definition.kinds:
        if name not in specs:
            continue
        shape = definition.inputs.get(name) or definition.optional_inputs[name]
        spec = specs[name]
        values[name] = _value_of(spec["value"], shape, name)
        units[name] = cast(str, spec["unit"]).strip()
        periods[name] = cast(str, spec["period"]).strip()
        sources[name] = cast(str, spec["source"]).strip()
    return Validated(values, units, periods, sources)


def evaluate(calc_id: str, raw_inputs: Mapping[str, object]) -> CalcResult:
    """Validate `raw_inputs` for `calc_id` and run the calculation; raises `CalcStopped` on any stop."""
    definition = REGISTRY[calc_id]
    if definition.spec_pending:
        raise CalcStopped("spec_pending", f"{calc_id} is not settled in calc-spec")
    checked = validate_inputs(definition, raw_inputs)
    _check_attribution(definition, checked.sources)
    _check_units(definition, checked.units)
    _check_periods(definition, checked.periods, checked.values)
    return compute(calc_id, checked.values, checked.units)

"""Deterministic calculations defined by `prompts/calc-spec.md`.

Every calculation is a pure function over already-validated numbers. Unit and period checks live in the
contracts layer, which reads the per-input metadata declared on each `CalcDef` (`kinds`, `period_rule`).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Literal

StopReason = Literal[
    "missing_input",
    "unit_mismatch",
    "period_mismatch",
    "conflict",
    "spec_pending",
    "invalid_value",
]
Shape = Literal["scalar", "series"]
Value = float | list[float]

# Unit class of an input. All `amount` inputs of one calculation must carry the same unit string, as
# must all `per_customer_amount` inputs (calc-spec §1); the other kinds fix the unit string itself.
InputKind = Literal[
    "amount", "ratio", "multiple", "time", "count", "per_customer_amount"
]

# How the `period` of the inputs must relate (calc-spec "期间关系" lines).
PeriodRule = Literal[
    "same_period",  # every input covers the same period
    "adjacent_periods",  # previous_value / current_value are consecutive periods
    "span_matches_years",  # `years` equals the fiscal-year difference between the two value periods
    "ordered_non_overlapping",  # first input strictly precedes the second, no overlap
    "balance_vs_full_year",  # point-in-time balance paired with a full-year flow of the same year
    "burn_not_after_cash",  # burn period must not be later than the cash date
    "none",  # no period relation
]

# Spec: all threshold decisions run on `round(value, 10)`.
_ROUND_DIGITS = 10
_SHARE_SUM_TOLERANCE = 1e-9


class CalcStopped(Exception):
    def __init__(self, reason: StopReason, detail: str) -> None:
        super().__init__(detail)
        self.reason = reason


@dataclass(frozen=True)
class CalcResult:
    value: float | None
    unit: str
    display: str
    flags: dict[str, bool | str] = field(default_factory=dict[str, bool | str])


@dataclass(frozen=True)
class CalcDef:
    calc_id: str
    inputs: dict[str, Shape]
    fn: Callable[[dict[str, Value]], CalcResult]
    spec_anchor: str
    spec_pending: bool = False
    optional_inputs: dict[str, Shape] = field(default_factory=dict[str, Shape])
    # Unit class of every input, required and optional alike.
    kinds: dict[str, InputKind] = field(default_factory=dict[str, InputKind])
    period_rule: PeriodRule = "same_period"
    # Per-customer results carry `<input unit><unit_suffix>`; `compute` appends it to unit and display.
    unit_from: str | None = None
    unit_suffix: str = ""
    # Quotient results carry `<numerator unit>/<denominator unit>`; exclusive with `unit_from`.
    unit_join: tuple[str, str] | None = None


REGISTRY: dict[str, CalcDef] = {}


def _calc(
    calc_id: str,
    kinds: Mapping[str, InputKind],
    period_rule: PeriodRule,
    *,
    series: tuple[str, ...] = (),
    optional: tuple[str, ...] = (),
    unit_from: str | None = None,
    unit_suffix: str = "",
    unit_join: tuple[str, str] | None = None,
) -> Callable[
    [Callable[[dict[str, Value]], CalcResult]], Callable[[dict[str, Value]], CalcResult]
]:
    def shape_of(name: str) -> Shape:
        return "series" if name in series else "scalar"

    def register(
        fn: Callable[[dict[str, Value]], CalcResult],
    ) -> Callable[[dict[str, Value]], CalcResult]:
        REGISTRY[calc_id] = CalcDef(
            calc_id=calc_id,
            inputs={name: shape_of(name) for name in kinds if name not in optional},
            fn=fn,
            spec_anchor=f"prompts/calc-spec.md#{calc_id}",
            optional_inputs={name: shape_of(name) for name in optional},
            kinds=dict(kinds),
            period_rule=period_rule,
            unit_from=unit_from,
            unit_suffix=unit_suffix,
            unit_join=unit_join,
        )
        return fn

    return register


def compute(
    calc_id: str,
    values: Mapping[str, Value],
    units: Mapping[str, str] | None = None,
) -> CalcResult:
    """Run one registered calculation on bare numbers.

    `units` (input name -> unit string) is only read by calcs that declare `unit_from` or `unit_join`,
    whose unit and display embed the caller's input units. Raises `CalcStopped` for every stop condition the numbers can reveal.
    """
    definition = REGISTRY[calc_id]
    if definition.spec_pending:
        raise CalcStopped("spec_pending", f"{calc_id} is not settled in calc-spec")
    missing = [name for name in definition.inputs if name not in values]
    if missing:
        raise CalcStopped("missing_input", "missing: " + ", ".join(missing))
    try:
        result = definition.fn(dict(values))
    except OverflowError as error:
        raise CalcStopped("invalid_value", f"numeric overflow: {error}") from error
    if result.value is not None and not math.isfinite(result.value):
        raise CalcStopped("invalid_value", "result is not finite")
    if definition.unit_join is not None:
        numerator, denominator = definition.unit_join
        if units is None or numerator not in units or denominator not in units:
            raise CalcStopped(
                "missing_input", f"unit of {numerator} and {denominator} is required"
            )
        unit = f"{units[numerator]}/{units[denominator]}"
        return CalcResult(result.value, unit, result.display + unit, result.flags)
    if definition.unit_from is None:
        return result
    if units is None or definition.unit_from not in units:
        raise CalcStopped(
            "missing_input", f"unit of {definition.unit_from} is required"
        )
    unit = units[definition.unit_from] + definition.unit_suffix
    return CalcResult(result.value, unit, result.display + unit, result.flags)


def _scalar(values: Mapping[str, Value], name: str) -> float:
    if name not in values:
        raise CalcStopped("missing_input", f"missing: {name}")
    value = values[name]
    if isinstance(value, (list, bool)) or not math.isfinite(value):
        raise CalcStopped("invalid_value", f"{name} must be a finite number")
    return float(value)


def _series(values: Mapping[str, Value], name: str) -> list[float]:
    if name not in values:
        raise CalcStopped("missing_input", f"missing: {name}")
    value = values[name]
    if not isinstance(value, list) or not value:
        raise CalcStopped(
            "invalid_value", f"{name} must be a non-empty list of numbers"
        )
    if any(isinstance(item, bool) or not math.isfinite(item) for item in value):
        raise CalcStopped("invalid_value", f"{name} must contain finite numbers only")
    return [float(item) for item in value]


def _need(condition: bool, detail: str) -> None:
    if not condition:
        raise CalcStopped("invalid_value", detail)


def _r(value: float) -> float:
    return round(value, _ROUND_DIGITS)


def _fmt(value: float, spec: str) -> str:
    """`format` with the spec's rule that a rounded zero never keeps its minus sign."""
    text = format(value, spec)
    return text[1:] if text.startswith("-") and float(text) == 0 else text


def _ratio(value: float, flags: dict[str, bool | str] | None = None) -> CalcResult:
    return CalcResult(value, "比率", _fmt(value * 100, ".1f") + "%", flags or {})


def _multiple(value: float, flags: dict[str, bool | str] | None = None) -> CalcResult:
    return CalcResult(value, "倍", _fmt(value, ".2f") + "x", flags or {})


def _days(value: float) -> CalcResult:
    return CalcResult(value, "天", _fmt(value, ".1f") + "天")


def _unit_ratio(values: Mapping[str, Value], name: str) -> float:
    ratio = _scalar(values, name)
    _need(-1 <= ratio <= 1, f"{name} must be a decimal ratio, not a percentage")
    return ratio


@_calc(
    "yoy", {"previous_value": "amount", "current_value": "amount"}, "adjacent_periods"
)
def _yoy(values: dict[str, Value]) -> CalcResult:
    previous = _scalar(values, "previous_value")
    current = _scalar(values, "current_value")
    _need(previous > 0, "previous_value must be > 0")
    return _ratio(current / previous - 1)


@_calc(
    "cagr",
    {"start_value": "amount", "end_value": "amount", "years": "time"},
    "span_matches_years",
)
def _cagr(values: dict[str, Value]) -> CalcResult:
    start = _scalar(values, "start_value")
    end = _scalar(values, "end_value")
    years = _scalar(values, "years")
    _need(
        start > 0 and end > 0 and years > 0,
        "start_value, end_value and years must be > 0",
    )
    return _ratio((end / start) ** (1 / years) - 1)


@_calc(
    "growth_vs_history_ratio",
    {"forecast_growth": "ratio", "history_growth": "ratio"},
    "ordered_non_overlapping",
)
def _growth_vs_history_ratio(values: dict[str, Value]) -> CalcResult:
    forecast = _scalar(values, "forecast_growth")
    history = _scalar(values, "history_growth")
    _need(history > 0, "history_growth must be > 0")
    value = forecast / history
    return _multiple(value, {"gt_1_5": _r(value) > 1.5})


@_calc(
    "gross_profit_from_cost",
    {"revenue": "amount", "cost_of_revenue": "amount"},
    "same_period",
    unit_from="revenue",
)
def _gross_profit_from_cost(values: dict[str, Value]) -> CalcResult:
    revenue = _scalar(values, "revenue")
    cost = _scalar(values, "cost_of_revenue")
    _need(revenue > 0 and cost >= 0, "revenue must be > 0 and cost_of_revenue >= 0")
    value = revenue - cost
    return CalcResult(value, "", _fmt(value, ".2f"), {"negative": _r(value) < 0})


@_calc(
    "ev_from_equity",
    {"equity_value": "amount", "interest_bearing_debt": "amount", "cash": "amount"},
    "same_period",
    unit_from="equity_value",
)
def _ev_from_equity(values: dict[str, Value]) -> CalcResult:
    equity = _scalar(values, "equity_value")
    debt = _scalar(values, "interest_bearing_debt")
    cash = _scalar(values, "cash")
    _need(
        equity > 0 and debt >= 0 and cash >= 0,
        "equity_value must be > 0, debt and cash >= 0",
    )
    value = equity + debt - cash
    return CalcResult(value, "", _fmt(value, ".2f"), {"negative": _r(value) < 0})


@_calc("gross_margin", {"gross_profit": "amount", "revenue": "amount"}, "same_period")
def _gross_margin(values: dict[str, Value]) -> CalcResult:
    revenue = _scalar(values, "revenue")
    _need(revenue > 0, "revenue must be > 0")
    return _ratio(_scalar(values, "gross_profit") / revenue)


@_calc("expense_ratio", {"expense": "amount", "revenue": "amount"}, "same_period")
def _expense_ratio(values: dict[str, Value]) -> CalcResult:
    expense = _scalar(values, "expense")
    revenue = _scalar(values, "revenue")
    _need(revenue > 0 and expense >= 0, "revenue must be > 0 and expense >= 0")
    return _ratio(expense / revenue)


@_calc(
    "margin_change_pp",
    {"margin_start": "ratio", "margin_end": "ratio"},
    "ordered_non_overlapping",
)
def _margin_change_pp(values: dict[str, Value]) -> CalcResult:
    start = _unit_ratio(values, "margin_start")
    end = _unit_ratio(values, "margin_end")
    value = (end - start) * 100
    return CalcResult(
        value, "pp", _fmt(value, ".1f") + "pp", {"abs_gt_10pp": abs(_r(value)) > 10}
    )


@_calc("dso", {"ar": "amount", "revenue": "amount"}, "balance_vs_full_year")
def _dso(values: dict[str, Value]) -> CalcResult:
    ar = _scalar(values, "ar")
    revenue = _scalar(values, "revenue")
    _need(revenue > 0 and ar >= 0, "revenue must be > 0 and ar >= 0")
    return _days(ar / revenue * 365)


@_calc(
    "dio", {"inventory": "amount", "cost_of_revenue": "amount"}, "balance_vs_full_year"
)
def _dio(values: dict[str, Value]) -> CalcResult:
    inventory = _scalar(values, "inventory")
    cost = _scalar(values, "cost_of_revenue")
    _need(cost > 0 and inventory >= 0, "cost_of_revenue must be > 0 and inventory >= 0")
    return _days(inventory / cost * 365)


@_calc(
    "ar_vs_revenue_growth",
    {"ar_growth": "ratio", "revenue_growth": "ratio"},
    "same_period",
)
def _ar_vs_revenue_growth(values: dict[str, Value]) -> CalcResult:
    revenue_growth = _scalar(values, "revenue_growth")
    _need(revenue_growth > 0, "revenue_growth must be > 0")
    value = _scalar(values, "ar_growth") / revenue_growth
    return _multiple(value, {"gt_1_5": _r(value) > 1.5})


@_calc("ocf_to_ni", {"ocf": "amount", "net_income": "amount"}, "same_period")
def _ocf_to_ni(values: dict[str, Value]) -> CalcResult:
    net_income = _scalar(values, "net_income")
    _need(net_income > 0, "net_income must be > 0")
    value = _scalar(values, "ocf") / net_income
    rounded = _r(value)
    return _ratio(
        value,
        {"lt_0_7": rounded < 0.7, "lt_0_5": rounded < 0.5, "gt_1_5": rounded > 1.5},
    )


@_calc("ocf_to_ebitda", {"ocf": "amount", "ebitda": "amount"}, "same_period")
def _ocf_to_ebitda(values: dict[str, Value]) -> CalcResult:
    ebitda = _scalar(values, "ebitda")
    _need(ebitda > 0, "ebitda must be > 0")
    value = _scalar(values, "ocf") / ebitda
    rounded = _r(value)
    grade = (
        "top_candidate" if rounded < 0.4 else "discount" if rounded < 0.6 else "normal"
    )
    return _ratio(
        value, {"grade": grade, "lt_0_6": rounded < 0.6, "lt_0_4": rounded < 0.4}
    )


@_calc(
    "subsidy_to_ebitda",
    {"one_time_subsidy": "amount", "ebitda": "amount"},
    "same_period",
)
def _subsidy_to_ebitda(values: dict[str, Value]) -> CalcResult:
    subsidy = _scalar(values, "one_time_subsidy")
    ebitda = _scalar(values, "ebitda")
    _need(ebitda > 0 and subsidy >= 0, "ebitda must be > 0 and one_time_subsidy >= 0")
    value = subsidy / ebitda
    return _ratio(value, {"gt_0_15": _r(value) > 0.15})


@_calc("ev_to_revenue", {"ev": "amount", "revenue": "amount"}, "same_period")
def _ev_to_revenue(values: dict[str, Value]) -> CalcResult:
    ev = _scalar(values, "ev")
    revenue = _scalar(values, "revenue")
    _need(ev > 0 and revenue > 0, "ev and revenue must be > 0")
    value = ev / revenue
    return _multiple(value, {"gt_10": _r(value) > 10})


@_calc("ev_to_ebitda", {"ev": "amount", "ebitda": "amount"}, "same_period")
def _ev_to_ebitda(values: dict[str, Value]) -> CalcResult:
    ev = _scalar(values, "ev")
    ebitda = _scalar(values, "ebitda")
    _need(ev > 0 and ebitda > 0, "ev and ebitda must be > 0")
    return _multiple(ev / ebitda)


@_calc("pe", {"equity_value": "amount", "net_income": "amount"}, "same_period")
def _pe(values: dict[str, Value]) -> CalcResult:
    equity_value = _scalar(values, "equity_value")
    net_income = _scalar(values, "net_income")
    _need(
        equity_value > 0 and net_income > 0, "equity_value and net_income must be > 0"
    )
    value = equity_value / net_income
    return _multiple(value, {"gt_30": _r(value) > 30})


@_calc(
    "peg",
    {"equity_value": "amount", "net_income": "amount", "net_income_growth": "ratio"},
    "same_period",
)
def _peg(values: dict[str, Value]) -> CalcResult:
    equity_value = _scalar(values, "equity_value")
    net_income = _scalar(values, "net_income")
    growth = _scalar(values, "net_income_growth")
    _need(
        equity_value > 0 and net_income > 0 and growth > 0,
        "equity_value, net_income and net_income_growth must be > 0",
    )
    value = (equity_value / net_income) / (growth * 100)
    return CalcResult(value, "无量纲", _fmt(value, ".2f"), {"gt_1_5": _r(value) > 1.5})


@_calc(
    "implied_cagr",
    {
        "current_value": "amount",
        "exit_value": "amount",
        "years": "time",
        "industry_cagr": "ratio",
    },
    "span_matches_years",
    optional=("industry_cagr",),
)
def _implied_cagr(values: dict[str, Value]) -> CalcResult:
    current = _scalar(values, "current_value")
    exit_value = _scalar(values, "exit_value")
    years = _scalar(values, "years")
    _need(
        current > 0 and exit_value > 0 and years > 0,
        "current_value, exit_value and years must be > 0",
    )
    value = (exit_value / current) ** (1 / years) - 1
    if "industry_cagr" not in values:
        return _ratio(value)
    industry = _scalar(values, "industry_cagr")
    _need(industry > 0, "industry_cagr must be > 0 when provided")
    return _ratio(value, {"gt_2x_industry": _r(value) > _r(2 * industry)})


@_calc("required_multiple_for_irr", {"target_irr": "ratio", "years": "time"}, "none")
def _required_multiple_for_irr(values: dict[str, Value]) -> CalcResult:
    target_irr = _scalar(values, "target_irr")
    years = _scalar(values, "years")
    _need(target_irr > -1 and years > 0, "target_irr must be > -1 and years > 0")
    return _multiple((1 + target_irr) ** years)


@_calc(
    "premium_to_comps",
    {"subject_multiple": "multiple", "comps_multiple": "multiple"},
    "same_period",
)
def _premium_to_comps(values: dict[str, Value]) -> CalcResult:
    subject = _scalar(values, "subject_multiple")
    comps = _scalar(values, "comps_multiple")
    _need(subject > 0 and comps > 0, "subject_multiple and comps_multiple must be > 0")
    return _ratio(subject / comps - 1, {"ratio_ge_2x": _r(subject / comps) >= 2})


def _checked_shares(values: Mapping[str, Value]) -> list[float]:
    shares = _series(values, "shares")
    _need(all(share >= 0 for share in shares), "shares must be >= 0")
    _need(sum(shares) <= 1 + _SHARE_SUM_TOLERANCE, "shares must sum to at most 1")
    return shares


# n -> (warn threshold, severe threshold; None = never severe). calc-spec [决议-5].
_TOP_N_THRESHOLDS: dict[int, tuple[float, float | None]] = {
    1: (0.30, 0.50),
    3: (0.50, None),
    5: (0.60, 0.70),
}


@_calc(
    "top_n_share", {"shares": "ratio", "n": "count"}, "same_period", series=("shares",)
)
def _top_n_share(values: dict[str, Value]) -> CalcResult:
    shares = _checked_shares(values)
    n_value = _scalar(values, "n")
    _need(n_value in (1, 3, 5), "n must be 1, 3 or 5")
    n = int(n_value)
    _need(len(shares) >= n, "shares must have at least n entries")
    value = sum(sorted(shares, reverse=True)[:n])
    warn, severe = _TOP_N_THRESHOLDS[n]
    return _ratio(
        value,
        {"warn": _r(value) > warn, "severe": severe is not None and _r(value) > severe},
    )


@_calc("hhi", {"shares": "ratio"}, "same_period", series=("shares",))
def _hhi(values: dict[str, Value]) -> CalcResult:
    shares = _checked_shares(values)
    value = sum(share**2 for share in shares) * 10000
    return CalcResult(
        value,
        "HHI(0-10000)",
        _fmt(value, ".0f"),
        {
            "gt_1800": _r(value) > 1800,
            "gt_2500": _r(value) > 2500,
            "partial_coverage": sum(shares) < 1 - 1e-6,
        },
    )


@_calc(
    "cac",
    {"sales_marketing_expense": "amount", "new_customers": "count"},
    "same_period",
    unit_from="sales_marketing_expense",
    unit_suffix="/客户",
)
def _cac(values: dict[str, Value]) -> CalcResult:
    expense = _scalar(values, "sales_marketing_expense")
    new_customers = _scalar(values, "new_customers")
    _need(
        new_customers > 0 and expense >= 0, "new_customers must be > 0 and expense >= 0"
    )
    value = expense / new_customers
    return CalcResult(value, "", _fmt(value, ".2f"))


@_calc(
    "ltv",
    {"arpu": "per_customer_amount", "gross_margin": "ratio", "retention_years": "time"},
    "same_period",
    unit_from="arpu",
)
def _ltv(values: dict[str, Value]) -> CalcResult:
    arpu = _scalar(values, "arpu")
    gross_margin = _scalar(values, "gross_margin")
    retention_years = _scalar(values, "retention_years")
    _need(
        arpu >= 0 and 0 < gross_margin <= 1 and retention_years > 0,
        "arpu >= 0, 0 < gross_margin <= 1 and retention_years > 0 required",
    )
    value = arpu * gross_margin * retention_years
    return CalcResult(value, "", _fmt(value, ".2f"))


@_calc(
    "ltv_to_cac",
    {"ltv": "per_customer_amount", "cac": "per_customer_amount"},
    "same_period",
)
def _ltv_to_cac(values: dict[str, Value]) -> CalcResult:
    ltv = _scalar(values, "ltv")
    cac = _scalar(values, "cac")
    _need(cac > 0 and ltv >= 0, "cac must be > 0 and ltv >= 0")
    value = ltv / cac
    rounded = _r(value)
    return _multiple(
        value, {"lt_3": rounded < 3, "lt_2": rounded < 2, "lt_4_saas_only": rounded < 4}
    )


@_calc(
    "cac_payback_months",
    {
        "cac": "per_customer_amount",
        "arpu": "per_customer_amount",
        "gross_margin": "ratio",
    },
    "same_period",
)
def _cac_payback_months(values: dict[str, Value]) -> CalcResult:
    cac = _scalar(values, "cac")
    arpu = _scalar(values, "arpu")
    gross_margin = _scalar(values, "gross_margin")
    _need(
        cac >= 0 and arpu > 0 and 0 < gross_margin <= 1,
        "cac >= 0, arpu > 0 and 0 < gross_margin <= 1 required",
    )
    value = cac / (arpu * gross_margin / 12)
    return _months(value, {"gt_24": _r(value) > 24})


@_calc(
    "post_round_ownership",
    {
        "holder_shares": "count",
        "total_shares_before": "count",
        "new_shares_issued": "count",
    },
    "same_period",
)
def _post_round_ownership(values: dict[str, Value]) -> CalcResult:
    holder = _scalar(values, "holder_shares")
    total_before = _scalar(values, "total_shares_before")
    new_shares = _scalar(values, "new_shares_issued")
    _need(
        total_before > 0 and 0 <= holder <= total_before and new_shares >= 0,
        "need 0 <= holder_shares <= total_shares_before, total_shares_before > 0, new_shares_issued >= 0",
    )
    value = holder / (total_before + new_shares)
    return _ratio(value, {"lt_0_20": _r(value) < 0.20})


@_calc(
    "old_share_ratio",
    {"secondary_amount": "amount", "primary_amount": "amount"},
    "same_period",
)
def _old_share_ratio(values: dict[str, Value]) -> CalcResult:
    secondary = _scalar(values, "secondary_amount")
    primary = _scalar(values, "primary_amount")
    _need(
        secondary >= 0 and primary >= 0 and secondary + primary > 0,
        "amounts must be >= 0 with a positive sum",
    )
    value = secondary / (secondary + primary)
    return _ratio(value, {"gt_0_30": _r(value) > 0.30})


_NO_BURN_DISPLAY = "不消耗现金"


def _months(value: float, flags: dict[str, bool | str]) -> CalcResult:
    return CalcResult(value, "月", _fmt(value, ".1f") + "个月", flags)


@_calc(
    "cash_runway_months",
    {"cash": "amount", "monthly_net_burn": "amount"},
    "burn_not_after_cash",
)
def _cash_runway_months(values: dict[str, Value]) -> CalcResult:
    cash = _scalar(values, "cash")
    burn = _scalar(values, "monthly_net_burn")
    _need(cash >= 0, "cash must be >= 0")
    if burn <= 0:
        return CalcResult(None, "月", _NO_BURN_DISPLAY, {"no_burn": True})
    return _months(cash / burn, {"no_burn": False})


@_calc(
    "debt_to_ebitda",
    {"total_interest_bearing_debt": "amount", "ebitda": "amount"},
    "balance_vs_full_year",
)
def _debt_to_ebitda(values: dict[str, Value]) -> CalcResult:
    debt = _scalar(values, "total_interest_bearing_debt")
    ebitda = _scalar(values, "ebitda")
    _need(ebitda > 0 and debt >= 0, "ebitda must be > 0 and debt >= 0")
    value = debt / ebitda
    rounded = _r(value)
    if rounded < 2:
        grade = "low"
    elif rounded < 3:
        grade = "moderate"
    elif rounded <= 5:
        grade = "elevated"
    else:
        grade = "high"
    return _multiple(value, {"grade": grade})


@_calc(
    "interest_coverage", {"ebit": "amount", "interest_expense": "amount"}, "same_period"
)
def _interest_coverage(values: dict[str, Value]) -> CalcResult:
    interest = _scalar(values, "interest_expense")
    _need(interest > 0, "interest_expense must be > 0")
    value = _scalar(values, "ebit") / interest
    rounded = _r(value)
    grade = "warning" if rounded < 2 else "moderate" if rounded <= 4 else "safe"
    return _multiple(value, {"grade": grade})


@_calc(
    "current_ratio",
    {"current_assets": "amount", "current_liabilities": "amount"},
    "same_period",
)
def _current_ratio(values: dict[str, Value]) -> CalcResult:
    assets = _scalar(values, "current_assets")
    liabilities = _scalar(values, "current_liabilities")
    _need(
        liabilities > 0 and assets >= 0,
        "current_liabilities must be > 0 and current_assets >= 0",
    )
    value = assets / liabilities
    rounded = _r(value)
    grade = "alarm" if rounded < 1 else "moderate" if rounded <= 2 else "ample"
    return _multiple(value, {"grade": grade})


@_calc(
    "revenue_shock_runway",
    {
        "cash": "amount",
        "annual_revenue": "amount",
        "annual_ebitda": "amount",
        "revenue_decline": "ratio",
        "contribution_margin_rate": "ratio",
    },
    "same_period",
)
def _revenue_shock_runway(values: dict[str, Value]) -> CalcResult:
    cash = _scalar(values, "cash")
    revenue = _scalar(values, "annual_revenue")
    ebitda = _scalar(values, "annual_ebitda")
    decline = _scalar(values, "revenue_decline")
    margin = _scalar(values, "contribution_margin_rate")
    _need(
        cash >= 0 and revenue > 0 and 0 < decline <= 1 and 0 < margin <= 1,
        "need cash >= 0, annual_revenue > 0, 0 < revenue_decline <= 1, 0 < contribution_margin_rate <= 1",
    )
    shocked = ebitda - revenue * decline * margin
    if _r(shocked) >= 0:
        return CalcResult(
            None,
            "月",
            _NO_BURN_DISPLAY,
            {"shocked_ebitda_negative": False, "no_burn": True},
        )
    return _months(
        cash / (-shocked / 12), {"shocked_ebitda_negative": True, "no_burn": False}
    )


@_calc(
    "customer_loss_impact",
    {
        "revenue": "amount",
        "customer_share": "ratio",
        "variable_cost_rate": "ratio",
        "ebitda": "amount",
    },
    "same_period",
)
def _customer_loss_impact(values: dict[str, Value]) -> CalcResult:
    revenue = _scalar(values, "revenue")
    share = _scalar(values, "customer_share")
    variable_cost_rate = _scalar(values, "variable_cost_rate")
    ebitda = _scalar(values, "ebitda")
    _need(
        revenue > 0 and 0 < share <= 1 and 0 <= variable_cost_rate <= 1 and ebitda > 0,
        "need revenue > 0, 0 < customer_share <= 1, 0 <= variable_cost_rate <= 1, ebitda > 0",
    )
    revenue_gap = revenue * share
    value = (revenue_gap - revenue_gap * variable_cost_rate) / ebitda
    rounded = _r(value)
    return _ratio(value, {"gt_0_20": rounded > 0.20, "gt_0_35": rounded > 0.35})


@_calc(
    "triangulation_deviation",
    {"reported_value": "amount", "rebuilt_value": "amount"},
    "same_period",
)
def _triangulation_deviation(values: dict[str, Value]) -> CalcResult:
    rebuilt = _scalar(values, "rebuilt_value")
    _need(rebuilt > 0, "rebuilt_value must be > 0")
    value = (_scalar(values, "reported_value") - rebuilt) / rebuilt
    return _ratio(value, {"abs_gt_0_20": abs(_r(value)) > 0.20})


@_calc(
    "unverified_ratio",
    {"unverified_count": "count", "activated_count": "count"},
    "same_period",
)
def _unverified_ratio(values: dict[str, Value]) -> CalcResult:
    unverified = _scalar(values, "unverified_count")
    activated = _scalar(values, "activated_count")
    _need(unverified.is_integer() and activated.is_integer(), "counts must be integers")
    _need(
        activated > 0 and 0 <= unverified <= activated,
        "activated_count must be > 0 and 0 <= unverified_count <= activated_count",
    )
    value = unverified / activated
    return _ratio(value, {"gt_0_60": _r(value) > 0.60})


@_calc(
    "relative_multiple",
    {"numerator": "amount", "denominator": "amount"},
    "none",
)
def _relative_multiple(values: dict[str, Value]) -> CalcResult:
    numerator = _scalar(values, "numerator")
    denominator = _scalar(values, "denominator")
    _need(
        denominator > 0 and numerator >= 0,
        "denominator must be > 0 and numerator >= 0",
    )
    return _multiple(numerator / denominator)


@_calc("part_share", {"part": "amount", "whole": "amount"}, "none")
def _part_share(values: dict[str, Value]) -> CalcResult:
    part = _scalar(values, "part")
    whole = _scalar(values, "whole")
    _need(whole > 0 and part >= 0, "whole must be > 0 and part >= 0")
    value = part / whole
    return _ratio(value, {"gt_whole": _r(value) > 1})


@_calc(
    "per_unit_value",
    {"total": "amount", "units": "count"},
    "none",
    unit_join=("total", "units"),
)
def _per_unit_value(values: dict[str, Value]) -> CalcResult:
    total = _scalar(values, "total")
    units = _scalar(values, "units")
    _need(units > 0, "units must be > 0")
    value = total / units
    return CalcResult(value, "", _per_unit_display(value))


def _per_unit_display(value: float) -> str:
    """Two decimals from 1 up; below 1, three significant digits (0.778, 0.00417) without exponent."""
    if value == 0 or abs(value) >= 1:
        return _fmt(value, ".2f")
    decimals = 2 - math.floor(math.log10(abs(value)))
    text = _fmt(value, f".{decimals}f")
    # 0.9996 rounds up to 1.000 at three significant digits; show it the way values from 1 up are shown.
    return _fmt(value, ".2f") if abs(float(text)) >= 1 else text

"""Cash-flow forecast v1: a transparent baseline (handoff section 6.10). Pure functions.

Inputs are the user's *complete* past months (oldest first): income and net
spending per category for each. The forecast for each of the next months is:

    income baseline    = median income of the last 3 complete months (or 2)
    category baseline  = median net spending of that category, same months
    projected_net      = income baseline - sum of category baselines
    low / high         = projected_net -/+ k * MAD, k = 1.5,
                         MAD = median absolute deviation of the net cash flow of
                         up to the last 12 complete months

Seasonality (only with 12+ complete months): each category baseline is
multiplied by same_month_last_year / mean_of_last_12_months, capped to [0.5, 2.0].

Confidence: 2 complete months -> low; 3-5 -> medium; 6+ -> high if MAD is below
25% of the mean absolute net cash flow, else medium.
"""

from collections.abc import Hashable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from statistics import median
from typing import Literal

K = Decimal("1.5")
BASELINE_MONTHS = 3
SPREAD_MONTHS = 12
SEASONALITY_MONTHS = 12
SEASONALITY_CAP = (Decimal("0.5"), Decimal("2.0"))
ZERO = Decimal("0")

Confidence = Literal["low", "medium", "high"]


@dataclass(frozen=True)
class MonthData:
    month: date  # first day of the month
    income: Decimal
    spending: dict[Hashable, Decimal]  # category key -> net spending
    net_cash_flow: Decimal


@dataclass(frozen=True)
class ForecastMonth:
    month: date
    income: Decimal
    spending: Decimal
    projected_net: Decimal
    low: Decimal
    high: Decimal


@dataclass(frozen=True)
class Forecast:
    income_baseline: Decimal
    category_baselines: dict[Hashable, Decimal]
    mad: Decimal
    k: Decimal
    confidence: Confidence
    seasonality_applied: bool
    months: list[ForecastMonth]


def dec_median(values: Sequence[Decimal]) -> Decimal:
    return Decimal(median(values))


def mad(values: Sequence[Decimal]) -> Decimal:
    """Median absolute deviation: the typical distance from the median."""
    centre = dec_median(values)
    return dec_median([abs(v - centre) for v in values])


def confidence(complete_months: int, spread: Decimal, nets: Sequence[Decimal]) -> Confidence:
    if complete_months <= 2:
        return "low"
    if complete_months < 6:
        return "medium"
    mean_abs = sum((abs(n) for n in nets), ZERO) / len(nets)
    return "high" if spread < mean_abs * Decimal("0.25") else "medium"


def _seasonal_factor(history: Sequence[MonthData], key: Hashable, target: date) -> Decimal:
    last12 = history[-SEASONALITY_MONTHS:]
    mean = sum((m.spending.get(key, ZERO) for m in last12), ZERO) / len(last12)
    same = next(
        (
            m.spending.get(key, ZERO)
            for m in last12
            if (m.month.year, m.month.month) == (target.year - 1, target.month)
        ),
        None,
    )
    if same is None or mean <= 0:
        return Decimal(1)
    low, high = SEASONALITY_CAP
    return min(max(same / mean, low), high)


def build_forecast(history: Sequence[MonthData], targets: Sequence[date]) -> Forecast:
    """``history``: complete months, oldest first (at least 2). ``targets``: months to forecast."""
    if len(history) < 2:
        raise ValueError("at least 2 complete months are needed")
    window = history[-BASELINE_MONTHS:]
    keys = {key for m in window for key in m.spending}
    baselines = {key: dec_median([m.spending.get(key, ZERO) for m in window]) for key in keys}
    income = dec_median([m.income for m in window])
    nets = [m.net_cash_flow for m in history[-SPREAD_MONTHS:]]
    spread = mad(nets)
    seasonal = len(history) >= SEASONALITY_MONTHS

    months = []
    for target in targets:
        spending = sum(
            (
                value * (_seasonal_factor(history, key, target) if seasonal else 1)
                for key, value in baselines.items()
            ),
            ZERO,
        )
        projected = income - spending
        months.append(
            ForecastMonth(
                target, income, spending, projected, projected - K * spread, projected + K * spread
            )
        )
    return Forecast(
        income_baseline=income,
        category_baselines=baselines,
        mad=spread,
        k=K,
        confidence=confidence(len(history), spread, nets),
        seasonality_applied=seasonal,
        months=months,
    )

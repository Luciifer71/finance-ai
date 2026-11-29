"""Deterministic insight rules (handoff section 6.11). Pure functions.

- Unusual transaction: an expense above median + 3 x MAD of the same category's
  expenses in the previous 90 days, needing at least 5 earlier samples and MAD > 0.
- Recurring payment: the same merchant at least 3 times, amounts within 10% of
  their median, every gap between consecutive payments 26 to 35 days;
  next expected = last payment + median gap (rounded to whole days).
- Category changes: this month vs last month, change amount and percent
  (percent is None when last month was 0).
"""

import itertools
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from app.domain.forecast import dec_median, mad

UNUSUAL_MIN_SAMPLES = 5
UNUSUAL_MADS = 3
RECURRING_MIN_COUNT = 3
RECURRING_TOLERANCE = Decimal("0.10")
RECURRING_GAP_DAYS = (26, 35)


@dataclass(frozen=True)
class Unusual:
    median: Decimal
    mad: Decimal
    threshold: Decimal
    samples: int


def unusual(amount: Decimal, earlier: Sequence[Decimal]) -> Unusual | None:
    """The rule's numbers if ``amount`` is unusual against ``earlier`` amounts, else None."""
    if len(earlier) < UNUSUAL_MIN_SAMPLES:
        return None
    centre, spread = dec_median(earlier), mad(earlier)
    if spread <= 0:
        return None
    threshold = centre + UNUSUAL_MADS * spread
    return Unusual(centre, spread, threshold, len(earlier)) if amount > threshold else None


@dataclass(frozen=True)
class Payment[T]:
    posted_on: date
    amount: Decimal
    ref: T  # e.g. the transaction id


@dataclass(frozen=True)
class Recurring[T]:
    payments: list[Payment[T]]
    typical_amount: Decimal
    median_gap_days: int
    next_expected: date


def recurring[T](payments: Sequence[Payment[T]]) -> Recurring[T] | None:
    """The pattern among one merchant's payments, or None if there is none."""
    if len(payments) < RECURRING_MIN_COUNT:
        return None
    typical = dec_median([p.amount for p in payments])
    close = sorted(
        (p for p in payments if abs(p.amount - typical) <= typical * RECURRING_TOLERANCE),
        key=lambda p: p.posted_on,
    )
    if len(close) < RECURRING_MIN_COUNT:
        return None
    gaps = [(b.posted_on - a.posted_on).days for a, b in itertools.pairwise(close)]
    low, high = RECURRING_GAP_DAYS
    if not all(low <= gap <= high for gap in gaps):
        return None
    gap = int(dec_median([Decimal(g) for g in gaps]).quantize(Decimal(1), ROUND_HALF_UP))
    return Recurring(close, typical, gap, close[-1].posted_on + timedelta(days=gap))


@dataclass(frozen=True)
class CategoryChange:
    key: object
    this_month: Decimal
    last_month: Decimal
    change: Decimal
    change_percent: Decimal | None


def top_category_changes(
    this_month: dict[object, Decimal], last_month: dict[object, Decimal], top: int = 5
) -> list[CategoryChange]:
    """The ``top`` categories by this month's net spending, compared with last month."""
    ranked = sorted(this_month.items(), key=lambda kv: kv[1], reverse=True)[:top]
    changes = []
    for key, now in ranked:
        before = last_month.get(key, Decimal("0.00"))
        percent = (now - before) * 100 / before if before != 0 else None
        changes.append(CategoryChange(key, now, before, now - before, percent))
    return changes

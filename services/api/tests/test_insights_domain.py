"""Section 6.11 rules. Every expected value is worked out by hand in the comments."""

from datetime import date
from decimal import Decimal

from app.domain.insights import Payment, recurring, top_category_changes, unusual

D = Decimal


def test_unusual_needs_five_samples_and_spread():
    earlier = [D(100), D(110), D(120), D(130), D(140)]
    # median 120; distances 20, 10, 0, 10, 20 -> MAD 10; threshold 120 + 3*10 = 150
    found = unusual(D("150.01"), earlier)
    assert found is not None
    assert (found.median, found.mad, found.threshold, found.samples) == (D(120), D(10), D(150), 5)
    assert unusual(D(150), earlier) is None  # must be above the threshold, not equal
    assert unusual(D(10000), earlier[:4]) is None  # only 4 samples
    assert unusual(D(10000), [D(200)] * 6) is None  # MAD 0: no spread, no rule


def subscription(days: list[date], amounts: list[str]) -> list[Payment[int]]:
    return [Payment(d, D(a), i) for i, (d, a) in enumerate(zip(days, amounts, strict=True))]


def test_monthly_subscription_with_one_late_month():
    # 5 Aug, 5 Sep (31 days), 9 Oct (34, late), 5 Nov (27): all gaps in 26..35
    payments = subscription(
        [date(2026, 8, 5), date(2026, 9, 5), date(2026, 10, 9), date(2026, 11, 5)],
        ["649.00"] * 4,
    )
    found = recurring(payments)
    assert found is not None
    # gaps 31, 34, 27 -> median 31; next = 5 Nov + 31 days = 6 Dec
    assert (found.median_gap_days, found.next_expected) == (31, date(2026, 12, 6))
    assert found.typical_amount == D("649.00")


def test_irregular_payments_are_not_recurring():
    two = subscription([date(2026, 9, 5), date(2026, 10, 5)], ["649", "649"])
    assert recurring(two) is None  # fewer than 3
    gap_too_long = subscription(
        [date(2026, 7, 5), date(2026, 8, 5), date(2026, 9, 20)], ["649", "649", "649"]
    )
    assert recurring(gap_too_long) is None  # 46-day gap


def test_amounts_far_from_the_median_are_left_out():
    # median of 500, 510, 490, 2000 = 505; 10% tolerance keeps 500, 510, 490 (2000 left out)
    payments = subscription(
        [date(2026, 8, 1), date(2026, 8, 31), date(2026, 9, 30), date(2026, 9, 2)],
        ["500", "510", "490", "2000"],
    )
    found = recurring(payments)
    assert found is not None
    assert [p.amount for p in found.payments] == [D(500), D(510), D(490)]
    assert found.typical_amount == D(505)


def test_top_category_changes():
    this = {
        "food": D(3000),
        "rent": D(20000),
        "fuel": D(1500),
        "fun": D(0),
        "gym": D(800),
        "books": D(900),
    }
    last = {"food": D(2000), "rent": D(20000), "fuel": D(0), "gym": D(1000)}
    changes = top_category_changes(this, last)
    # top 5 by this month: rent 20000, food 3000, fuel 1500, books 900, gym 800
    assert [c.key for c in changes] == ["rent", "food", "fuel", "books", "gym"]
    food = changes[1]
    assert (food.change, food.change_percent) == (D(1000), D(50))  # (3000-2000)/2000 = 50%
    assert changes[2].change_percent is None  # last month 0
    assert changes[4].change_percent == D(-20)  # (800-1000)/1000 = -20%

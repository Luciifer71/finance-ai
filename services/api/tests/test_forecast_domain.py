"""Section 6.10 forecast maths. Every expected value is worked out by hand in the comments."""

from datetime import date
from decimal import Decimal

import pytest

from app.domain.forecast import MonthData, build_forecast, confidence, mad

D = Decimal


def month(m: int, income: str, food: str, rent: str, year: int = 2026) -> MonthData:
    spending = {"food": D(food), "rent": D(rent)}
    net = D(income) - D(food) - D(rent)
    return MonthData(date(year, m, 1), D(income), spending, net)


def test_mad_by_hand():
    # values 10, 20, 40: median 20; distances 10, 0, 20 -> median 10
    assert mad([D(10), D(20), D(40)]) == D(10)
    # 2 values 100, 300: median 200; distances 100, 100 -> 100
    assert mad([D(100), D(300)]) == D(100)


def test_three_complete_months():
    history = [
        month(8, "50000", "6000", "20000"),  # net 24000
        month(9, "52000", "8000", "20000"),  # net 24000
        month(10, "51000", "7000", "20000"),  # net 24000
    ]
    f = build_forecast(history, [date(2026, 12, 1)])
    # income median(50000, 52000, 51000) = 51000; food median(6000, 8000, 7000) = 7000;
    # rent 20000; projected 51000 - 27000 = 24000; nets all 24000 -> MAD 0 -> range 24000..24000
    (only,) = f.months
    assert (f.income_baseline, f.category_baselines["food"]) == (D(51000), D(7000))
    assert (only.spending, only.projected_net, only.low, only.high) == (
        D(27000),
        D(24000),
        D(24000),
        D(24000),
    )
    assert (f.mad, f.confidence, f.seasonality_applied) == (D(0), "medium", False)


def test_two_months_low_confidence_and_mad_range():
    history = [
        month(9, "50000", "5000", "20000"),  # net 25000
        month(10, "50000", "9000", "20000"),  # net 21000
    ]
    f = build_forecast(history, [date(2026, 12, 1), date(2027, 1, 1)])
    # food median(5000, 9000) = 7000; projected 50000 - 27000 = 23000
    # nets 25000, 21000: median 23000, distances 2000, 2000 -> MAD 2000; k*MAD = 3000
    assert [(m.projected_net, m.low, m.high) for m in f.months] == [
        (D(23000), D(20000), D(26000)),
        (D(23000), D(20000), D(26000)),
    ]
    assert f.confidence == "low"


def test_baseline_uses_only_the_last_three_months():
    history = [month(m, "40000", "99999", "0") for m in (5, 6)] + [
        month(m, "50000", "1000", "20000") for m in (7, 8, 9)
    ]
    f = build_forecast(history, [date(2026, 12, 1)])
    assert f.category_baselines["food"] == D(1000)  # May/June ignored


def test_needs_two_months():
    with pytest.raises(ValueError):
        build_forecast([month(10, "1", "0", "0")], [date(2026, 12, 1)])


@pytest.mark.parametrize(
    ("months", "spread", "nets", "expected"),
    [
        (2, D(0), [D(1)], "low"),
        (3, D(0), [D(1)], "medium"),
        (5, D(0), [D(1)], "medium"),
        # 6 months, mean |net| 1000; 25% = 250; MAD 249 -> high; MAD 250 -> medium
        (6, D(249), [D(1000)] * 6, "high"),
        (6, D(250), [D(1000)] * 6, "medium"),
    ],
)
def test_confidence_rules(months: int, spread: Decimal, nets: list[Decimal], expected: str):
    assert confidence(months, spread, nets) == expected


def test_seasonality_with_twelve_months():
    # Nov 2025 .. Oct 2026, food 1000 every month except Dec 2025 = 2200.
    history = []
    for i in range(12):
        year, m = (2025, 11 + i) if i < 2 else (2026, i - 1)
        food = "2200" if (year, m) == (2025, 12) else "1000"
        history.append(MonthData(date(year, m, 1), D(10000), {"food": D(food)}, D(10000) - D(food)))
    f = build_forecast(history, [date(2026, 12, 1), date(2027, 1, 1)])
    # baseline food = median(Aug, Sep, Oct) = 1000; mean of last 12 = (11*1000 + 2200)/12 = 1100
    # Dec: same month last year 2200 / 1100 = 2.0 -> 2000; Jan: 1000 / 1100 = 0.909.. -> 909.09..
    assert f.seasonality_applied
    assert f.months[0].spending == D(2000)
    assert f.months[1].spending.quantize(D("0.01")) == D("909.09")


def test_seasonality_factor_is_capped():
    history = [
        MonthData(
            date(2025 + (10 + i) // 12, (10 + i) % 12 + 1, 1),
            D(10000),
            {"food": D("10000") if i == 1 else D("100")},
            D(0),
        )
        for i in range(12)
    ]
    # Dec 2025 = 10000, mean = (11*100 + 10000)/12 = 925 -> 10.8x, capped to 2.0 -> 200
    assert build_forecast(history, [date(2026, 12, 1)]).months[0].spending == D(200)

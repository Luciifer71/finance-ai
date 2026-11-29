"""M9: forecast (6.10) and insights (6.11) through the API. Clock: 18 Nov 2026.

Expected values are worked out by hand in the comments.
"""

import uuid
from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Category, Transaction
from tests.conftest import ApiUser
from tests.factories import add_account, add_tx


def cat(session: Session, user_id: uuid.UUID, name: str) -> uuid.UUID:
    return session.scalars(
        select(Category.id).where(Category.user_id == user_id, Category.name == name)
    ).one()


def forecast(client: TestClient, user: ApiUser, months: int = 3) -> dict:
    response = client.get(f"/api/v1/forecasts/cashflow?months={months}", headers=user.headers)
    assert response.status_code == 200, response.text
    return response.json()


def add_month(
    session: Session,
    user: ApiUser,
    account,
    year: int,
    month: int,
    income: str,
    food: str,
    rent: str,
) -> None:
    food_id, rent_id = cat(session, user.id, "Food & Dining"), cat(session, user.id, "Rent")
    add_tx(session, user.id, account.id, date(year, month, 1), income, "credit")
    add_tx(session, user.id, account.id, date(year, month, 3), rent, category_id=rent_id)
    add_tx(session, user.id, account.id, date(year, month, 10), food, category_id=food_id)


# --- forecast -----------------------------------------------------------------------------------


def test_no_history_says_insufficient(client: TestClient, user_a: ApiUser):
    body = forecast(client, user_a)
    assert body["status"] == "insufficient_history"
    assert body["missing"] == {
        "days_of_history": 0,
        "days_needed": 60,
        "complete_months": 0,
        "complete_months_needed": 2,
    }
    assert body["forecast"] == [] and body["assumptions"]


def test_one_complete_month_is_not_enough(client: TestClient, user_a: ApiUser, db_session: Session):
    bank = add_account(db_session, user_a.id)
    add_month(db_session, user_a, bank, 2026, 10, "50000", "5000", "20000")
    body = forecast(client, user_a)
    # first transaction 1 Oct: 48 days of history (< 60) and only October is complete
    assert body["status"] == "insufficient_history"
    assert body["missing"]["days_of_history"] == 48
    assert body["missing"]["complete_months"] == 1


def test_two_months_low_confidence_with_mad_range_by_hand(
    client: TestClient, user_a: ApiUser, db_session: Session
):
    bank = add_account(db_session, user_a.id)
    add_month(db_session, user_a, bank, 2026, 9, "50000", "5000", "20000")  # net 25000
    add_month(db_session, user_a, bank, 2026, 10, "50000", "9000", "20000")  # net 21000
    body = forecast(client, user_a)

    # income median 50000; food median(5000, 9000) = 7000; rent 20000; net 50000 - 27000 = 23000
    # nets 25000, 21000 -> median 23000, deviations 2000, 2000 -> MAD 2000; 1.5 x 2000 = 3000
    assert (body["status"], body["confidence"], body["k"], body["mad"]) == (
        "ok",
        "low",
        "1.5",
        "2000.00",
    )
    assert body["seasonality"] == "not_applied_insufficient_history"
    assert body["data_window"]["complete_months"] == ["2026-09", "2026-10"]
    assert [
        (m["month"], m["income"], m["spending"], m["projected_net"], m["low"], m["high"])
        for m in body["forecast"]
    ] == [
        ("2026-12", "50000.00", "27000.00", "23000.00", "20000.00", "26000.00"),
        ("2027-01", "50000.00", "27000.00", "23000.00", "20000.00", "26000.00"),
        ("2027-02", "50000.00", "27000.00", "23000.00", "20000.00", "26000.00"),
    ]
    assert [(c["name"], c["baseline"]) for c in body["category_baselines"]] == [
        ("Rent", "20000.00"),
        ("Food & Dining", "7000.00"),
    ]
    assert any("median" in a for a in body["assumptions"])


def test_three_months_medium_and_six_steady_months_high(
    client: TestClient, user_a: ApiUser, user_b: ApiUser, db_session: Session
):
    a_bank = add_account(db_session, user_a.id)
    for month in (8, 9, 10):
        add_month(db_session, user_a, a_bank, 2026, month, "50000", "6000", "20000")
    assert forecast(client, user_a)["confidence"] == "medium"

    b_bank = add_account(db_session, user_b.id)
    for month in (5, 6, 7, 8, 9, 10):  # identical months: MAD 0 < 25% of 24000 -> high
        add_month(db_session, user_b, b_bank, 2026, month, "50000", "6000", "20000")
    body = forecast(client, user_b, months=6)
    assert (body["confidence"], body["mad"], len(body["forecast"])) == ("high", "0.00", 6)


def test_months_parameter_limits(client: TestClient, user_a: ApiUser):
    for bad in (0, 7):
        response = client.get(f"/api/v1/forecasts/cashflow?months={bad}", headers=user_a.headers)
        assert response.status_code == 422


# --- insights -----------------------------------------------------------------------------------


def insights(client: TestClient, user: ApiUser) -> list[dict]:
    response = client.get("/api/v1/insights", headers=user.headers)
    assert response.status_code == 200, response.text
    return response.json()["items"]


def of_type(items: list[dict], kind: str) -> list[dict]:
    return [i for i in items if i["type"] == kind]


def test_unusual_rule_needs_five_samples_and_spread(
    client: TestClient, user_a: ApiUser, db_session: Session
):
    bank = add_account(db_session, user_a.id)
    shopping, food, fuel = (
        cat(db_session, user_a.id, n) for n in ("Shopping", "Food & Dining", "Fuel")
    )
    for day, amount in zip((5, 8, 11, 14, 17), ("100", "110", "120", "130", "140"), strict=True):
        add_tx(db_session, user_a.id, bank.id, date(2026, 9, day), amount, category_id=shopping)
    for day in (5, 8, 11, 14):  # only 4 earlier samples
        add_tx(db_session, user_a.id, bank.id, date(2026, 9, day), "100", category_id=food)
    for day in (5, 8, 11, 14, 17, 20):  # 6 samples, all equal: MAD 0
        add_tx(db_session, user_a.id, bank.id, date(2026, 9, day), "500", category_id=fuel)
    big = add_tx(db_session, user_a.id, bank.id, date(2026, 11, 10), "5000", category_id=shopping)
    add_tx(db_session, user_a.id, bank.id, date(2026, 11, 10), "5000", category_id=food)
    add_tx(db_session, user_a.id, bank.id, date(2026, 11, 10), "5000", category_id=fuel)

    (flag,) = of_type(insights(client, user_a), "unusual_transaction")
    # Shopping: median 120, MAD 10, threshold 120 + 3 x 10 = 150; 5000 > 150
    assert flag["source_transaction_ids"] == [str(big.id)]
    assert flag["amounts"] == {
        "amount": "5000.00",
        "median": "120.00",
        "mad": "10.00",
        "threshold": "150.00",
    }
    assert "₹5000.00" in flag["explanation"] and "₹150.00" in flag["explanation"]


def test_recurring_subscription_with_one_late_month_is_due_soon(
    client: TestClient, user_a: ApiUser, db_session: Session
):
    bank = add_account(db_session, user_a.id)
    days = [date(2026, 7, 25), date(2026, 8, 25), date(2026, 9, 29), date(2026, 10, 26)]
    rows = [
        add_tx(
            db_session, user_a.id, bank.id, d, "649.00", description=f"UPI/NETFLIX/40270000{i}/SUB"
        )
        for i, d in enumerate(days)
    ]

    (due,) = of_type(insights(client, user_a), "recurring_payment_due")
    # gaps 31, 35 (late), 27 -> median 31; 26 Oct + 31 days = 26 Nov, within 14 days of 18 Nov
    assert due["facts"] == {
        "merchant": "NETFLIX SUB",  # merchant normalization (6.12) keeps "SUB"
        "occurrences": 4,
        "median_gap_days": 31,
        "next_expected": "2026-11-26",
    }
    assert due["amounts"] == {"typical_amount": "649.00"}
    assert set(due["source_transaction_ids"]) == {str(r.id) for r in rows}


def test_budget_at_risk_and_top_categories(
    client: TestClient, user_a: ApiUser, db_session: Session
):
    bank = add_account(db_session, user_a.id)
    food = cat(db_session, user_a.id, "Food & Dining")
    add_tx(db_session, user_a.id, bank.id, date(2026, 10, 12), "400.00", category_id=food)
    november = [
        add_tx(db_session, user_a.id, bank.id, date(2026, 11, d), "300.00", category_id=food)
        for d in (2, 9, 16)
    ]
    client.post(
        "/api/v1/budgets",
        json={"category_id": str(food), "month": "2026-11", "amount": "1000.00"},
        headers=user_a.headers,
    )

    items = insights(client, user_a)
    (risk,) = of_type(items, "budget_at_risk")
    # spent 900 in 18 days -> 900 / 18 x 30 = 1500 >= 1000
    assert risk["amounts"] == {"spent": "900.00", "budget": "1000.00", "projected": "1500.00"}
    assert set(risk["source_transaction_ids"]) == {str(t.id) for t in november}
    (top,) = of_type(items, "top_categories")
    # Food: 900 this month vs 400 last month -> +500, +125.0%
    assert top["facts"]["categories"][0] == {
        "category_id": str(food),
        "name": "Food & Dining",
        "this_month": "900.00",
        "last_month": "400.00",
        "change": "500.00",
        "change_percent": "125.0",
    }
    assert items.index(risk) < items.index(top)


def test_every_insight_cites_only_the_users_own_transactions(
    client: TestClient, user_a: ApiUser, user_b: ApiUser, db_session: Session
):
    bank = add_account(db_session, user_a.id)
    food = cat(db_session, user_a.id, "Food & Dining")
    for d in (2, 9, 16):
        add_tx(db_session, user_a.id, bank.id, date(2026, 11, d), "300.00", category_id=food)
    items = insights(client, user_a)
    assert items
    cited = {i for item in items for i in item["source_transaction_ids"]}
    owners = set(db_session.scalars(select(Transaction.user_id).where(Transaction.id.in_(cited))))
    assert owners == {user_a.id}
    assert all(len(item["source_transaction_ids"]) <= 10 for item in items)
    assert insights(client, user_b) == []

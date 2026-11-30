"""M13: the financial invariants, one clearly named test each (handoff M13, "from the roadmap").

Each expected value is worked out by hand in the comments. Clock: Wednesday 18 Nov 2026,
noon India time, unless a test says otherwise.
"""

import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.clock import FixedClock
from app.database import get_db
from app.jobs import runner
from app.jobs.handlers import HANDLERS
from app.main import create_app
from app.models import Job, Transaction
from tests.conftest import ApiUser
from tests.factories import add_account, add_statement_snapshot, add_tx
from tests.test_jobs import import_clean, scope_for

FIXTURES = Path(__file__).parent / "fixtures" / "statements"


def get(client: TestClient, user: ApiUser, path: str) -> dict:
    response = client.get(path, headers=user.headers)
    assert response.status_code == 200, response.text
    return response.json()


def november(client: TestClient, user: ApiUser) -> dict:
    return get(client, user, "/api/v1/reports/summary?period=month&date=2026-11-01")["totals"]


def category(client: TestClient, user: ApiUser, name: str) -> uuid.UUID:
    items = get(client, user, "/api/v1/categories")["items"]
    return uuid.UUID(next(c["id"] for c in items if c["name"] == name))


ZERO_TOTALS = {
    "gross_spending": "0.00",
    "refunds": "0.00",
    "net_spending": "0.00",
    "income": "0.00",
    "net_cash_flow": "0.00",
}


def test_refund_reduces_spending_and_is_never_income(client, user_a: ApiUser, db_session):
    bank = add_account(db_session, user_a.id)
    shopping = category(client, user_a, "Shopping")
    shoes = add_tx(db_session, user_a.id, bank.id, date(2026, 11, 2), "1000.00",
                   category_id=shopping, category_source="user")  # fmt: skip
    back = add_tx(db_session, user_a.id, bank.id, date(2026, 11, 5), "400.00", "credit")
    linked = client.post(
        "/api/v1/refunds",
        json={"refund_transaction_id": str(back.id), "original_transaction_id": str(shoes.id)},
        headers=user_a.headers,
    )
    assert linked.status_code == 200
    # spent 1000.00, 400.00 came back: net spending 600.00, income stays 0.00
    assert november(client, user_a) == {
        "gross_spending": "1000.00",
        "refunds": "400.00",
        "net_spending": "600.00",
        "income": "0.00",
        "net_cash_flow": "-600.00",
    }
    items = get(client, user_a, "/api/v1/reports/categories?from=2026-11-01&to=2026-11-30")
    assert [(i["name"], i["net_spending"]) for i in items["items"]] == [("Shopping", "600.00")]


def test_bank_transfer_between_own_accounts_is_neither_spending_nor_income(
    client, user_a: ApiUser, db_session
):
    bank = add_account(db_session, user_a.id)
    wallet = add_account(db_session, user_a.id, "Wallet", "wallet")
    out = add_tx(db_session, user_a.id, bank.id, date(2026, 11, 3), "5000.00")
    into = add_tx(db_session, user_a.id, wallet.id, date(2026, 11, 3), "5000.00", "credit")
    paired = client.post(
        "/api/v1/transfers",
        json={"debit_transaction_id": str(out.id), "credit_transaction_id": str(into.id)},
        headers=user_a.headers,
    )
    assert paired.status_code == 201
    assert november(client, user_a) == ZERO_TOTALS
    # the money only moved: -5000.00 + 5000.00 = 0.00 across the two accounts
    bank_balance = get(client, user_a, f"/api/v1/accounts/{bank.id}/balance")["balance"]
    wallet_balance = get(client, user_a, f"/api/v1/accounts/{wallet.id}/balance")["balance"]
    assert (bank_balance, wallet_balance) == ("-5000.00", "5000.00")


def test_cash_withdrawal_moves_money_to_cash_and_is_not_spending(
    client, user_a: ApiUser, db_session
):
    bank = add_account(db_session, user_a.id)
    cash = add_account(db_session, user_a.id, "Cash", "cash")
    atm = add_tx(db_session, user_a.id, bank.id, date(2026, 11, 5), "2000.00",
                 description="ATM CASH WDL MG ROAD")  # fmt: skip
    response = client.post(
        "/api/v1/transfers/cash-withdrawals",
        json={"transaction_id": str(atm.id), "cash_account_id": str(cash.id)},
        headers=user_a.headers,
    )
    assert response.status_code == 201
    assert november(client, user_a) == ZERO_TOTALS
    assert get(client, user_a, f"/api/v1/accounts/{cash.id}/balance")["balance"] == "2000.00"


def test_duplicate_imported_line_is_added_only_once(client, user_a: ApiUser, db_session):
    account = add_account(db_session, user_a.id)
    first = import_clean(client, user_a, account.id)
    assert first["rows_imported"] == 12
    # the same 12 lines again, in a file with different bytes (an extra blank line)
    again = client.post(
        "/api/v1/imports",
        files={"file": ("again.csv", (FIXTURES / "clean_12_rows.csv").read_bytes() + b"\n",
                        "text/csv")},
        data={"account_id": str(account.id), "profile_id": "generic_indian_bank_v1"},
        headers=user_a.headers,
    ).json()  # fmt: skip
    assert (again["counts"]["already_imported"], again["counts"]["valid"]) == (12, 0)
    committed = client.post(f"/api/v1/imports/{again['id']}/commit", headers=user_a.headers)
    assert committed.json()["rows_imported"] == 0
    count = db_session.scalar(
        select(func.count()).select_from(Transaction).where(Transaction.account_id == account.id)
    )
    assert count == 12


def test_day_boundary_follows_india_time_not_utc(
    settings, token_verifier, db_session: Session, make_token
):
    # 00:30 on 1 Nov in India is still 31 Oct (19:00) in UTC: "this month" must be November.
    just_after_midnight = datetime(2026, 10, 31, 19, 0, tzinfo=UTC)
    app = create_app(settings, clock=FixedClock(just_after_midnight), token_verifier=token_verifier)

    def override_get_db() -> Iterator[Session]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {make_token(now=just_after_midnight)}"}
    me = client.get("/api/v1/me", headers=headers).json()
    bank = add_account(db_session, uuid.UUID(me["id"]))
    add_tx(db_session, uuid.UUID(me["id"]), bank.id, date(2026, 10, 31), "100.00")  # Oct 31
    add_tx(db_session, uuid.UUID(me["id"]), bank.id, date(2026, 11, 1), "40.00")  # Nov 1

    summary = client.get("/api/v1/reports/summary?period=month", headers=headers).json()
    assert (summary["start"], summary["end"]) == ("2026-11-01", "2026-11-30")
    # only the row posted on 1 Nov counts; posted_on is the statement's date, never converted
    assert summary["totals"]["gross_spending"] == "40.00"


def test_partial_data_says_insufficient_history_instead_of_guessing(
    client, user_a: ApiUser, db_session
):
    bank = add_account(db_session, user_a.id)
    add_tx(db_session, user_a.id, bank.id, date(2026, 10, 1), "50000.00", "credit")
    add_tx(db_session, user_a.id, bank.id, date(2026, 10, 3), "20000.00")
    # 1 Oct to 18 Nov is 48 days (< 60) and only October is complete (< 2 months)
    forecast = get(client, user_a, "/api/v1/forecasts/cashflow")
    assert (forecast["status"], forecast["forecast"]) == ("insufficient_history", [])
    assert forecast["missing"]["days_of_history"] == 48
    goal = client.post(
        "/api/v1/goals",
        json={"name": "Laptop", "kind": "wishlist", "target_amount": "80000.00"},
        headers=user_a.headers,
    ).json()
    projection = get(client, user_a, f"/api/v1/goals/{goal['id']}/projection")
    assert (projection["status"], projection["projected_date"]) == ("insufficient_history", None)


def test_negative_amounts_are_rejected_everywhere(client, user_a: ApiUser, db_session):
    bank = add_account(db_session, user_a.id)
    manual = client.post(
        "/api/v1/transactions",
        json={"account_id": str(bank.id), "posted_on": "2026-11-05", "amount": "-250.00",
              "direction": "debit"},
        headers=user_a.headers,
    )  # fmt: skip
    assert manual.status_code == 422  # direction says which way; the amount is always positive
    with pytest.raises(IntegrityError, match="positive_amount"), db_session.begin_nested():
        add_tx(db_session, user_a.id, bank.id, date(2026, 11, 5), "-1.00")
    preview = client.post(
        "/api/v1/imports",
        files={"file": ("n.csv", b"date,description,amount\n2026-11-05,Odd,\n", "text/csv")},
        data={"account_id": str(bank.id), "profile_id": "simple_v1"},
        headers=user_a.headers,
    ).json()
    assert preview["rows"][0]["error_code"] == "import.row.no_amount"


def test_money_is_exact_to_the_paisa_and_never_a_float(client, user_a: ApiUser, db_session):
    bank = add_account(db_session, user_a.id)
    for amount in ("0.10", "0.20", "0.30"):
        add_tx(db_session, user_a.id, bank.id, date(2026, 11, 5), amount)
    # with floats 0.1 + 0.2 + 0.3 = 0.6000000000000001; with Decimal it is exactly 0.60
    assert november(client, user_a)["gross_spending"] == "0.60"
    as_float = client.post(
        "/api/v1/transactions",
        json={"account_id": str(bank.id), "posted_on": "2026-11-05", "amount": 0.1,
              "direction": "debit"},
        headers=user_a.headers,
    )  # fmt: skip
    assert as_float.status_code == 422  # money must arrive as a string
    three_decimals = client.post(
        "/api/v1/transactions",
        json={"account_id": str(bank.id), "posted_on": "2026-11-05", "amount": "1.005",
              "direction": "debit"},
        headers=user_a.headers,
    )  # fmt: skip
    assert three_decimals.status_code == 422  # never silently rounded


def test_missing_closing_balance_means_the_balance_is_an_estimate(
    client, user_a: ApiUser, db_session
):
    bank = add_account(db_session, user_a.id)
    preview = client.post(
        "/api/v1/imports",
        files={"file": ("s.csv", b"date,description,amount\n2026-11-05,Salary,50000.00\n"
                        b"2026-11-06,Rent,-20000.00\n", "text/csv")},
        data={"account_id": str(bank.id), "profile_id": "simple_v1"},
        headers=user_a.headers,
    ).json()  # fmt: skip
    client.post(f"/api/v1/imports/{preview['id']}/commit", headers=user_a.headers)
    balance = get(client, user_a, f"/api/v1/accounts/{bank.id}/balance")
    # no balance column, no opening balance: 50000.00 - 20000.00 = 30000.00, but only estimated
    assert (balance["balance"], balance["status"], balance["reason"]) == (
        "30000.00",
        "estimated",
        "no_anchor",
    )
    # with a statement closing balance and nothing after it, the same account becomes verified
    add_statement_snapshot(db_session, user_a.id, bank.id, date(2026, 11, 6), "30000.00")
    assert get(client, user_a, f"/api/v1/accounts/{bank.id}/balance")["status"] == "verified"


def test_failed_categorizer_never_changes_the_ledger(
    client, user_a: ApiUser, db_session: Session, clock: FixedClock
):
    def broken(session: Session, job: Job) -> None:
        raise RuntimeError("categorizer outage")

    account = add_account(db_session, user_a.id)
    result = import_clean(client, user_a, account.id)
    now = clock.now()
    for _ in range(5):  # every attempt fails; the job ends dead
        runner.run_one(scope_for(db_session), {**HANDLERS, "categorize_import": broken}, "w",
                       FixedClock(now))  # fmt: skip
        now += timedelta(minutes=16)
    assert db_session.get(Job, uuid.UUID(result["categorize_job_id"])).status == "dead"
    # all 12 rows are there, uncategorized (not guessed), and the balance is still verified
    rows = get(client, user_a, "/api/v1/transactions?limit=50")["items"]
    assert len(rows) == 12
    assert {r["category_source"] for r in rows} == {"none"}
    balance = get(client, user_a, f"/api/v1/accounts/{account.id}/balance")
    assert (balance["balance"], balance["status"]) == ("34125.00", "verified")

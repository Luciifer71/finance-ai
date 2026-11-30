"""Performance check (handoff M11): one user with 50,000 transactions.

    python scripts/dev.py perf

``dev.py`` creates a scratch database, migrates it, runs this module against it
(``PERF_DATABASE_URL``) and drops it afterwards. Synthetic data only; nothing is
written to your dev database.

Each read is called once to warm up, then 5 times; the table shows the median time
through the whole HTTP stack (routing, auth, SQL, JSON). The target is under 1 s
locally for the transaction list, the reports and committing a 5,000-row import.
"""

import io
import os
import random
import statistics
import sys
import tempfile
import time
import uuid
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from app.core.clock import SystemClock
from app.core.config import Settings
from app.core.security import (
    StaticKeyProvider,
    TokenVerifier,
    dev_subject_for,
    key_id_for,
    load_or_create_dev_key,
    mint_token,
)
from app.models import Category, Transaction

LEDGER_ROWS = 50_000
IMPORT_ROWS = 5_000
TARGET_MS = 1000.0
RUNS = 5
FIRST_DAY = date(2024, 1, 1)
MERCHANTS = ["SWIGGY", "ZOMATO", "BLINKIT", "UBER", "OLA", "AMAZON", "FLIPKART", "NETFLIX"]


def seed_ledger(session: Session, user_id: uuid.UUID, account_id: uuid.UUID) -> None:
    """50,000 rows from 1 Jan 2024 onwards (about 48 a day): mostly expenses, some income
    and refunds, three categories in four left uncategorized... all synthetic."""
    rng = random.Random(42)  # noqa: S311 - synthetic data, not security
    categories = list(
        session.scalars(
            select(Category.id).where(Category.user_id == user_id, Category.kind == "expense")
        )
    )
    rows: list[dict[str, Any]] = []
    for n in range(LEDGER_ROWS):
        roll = rng.random()
        kind = "income" if roll < 0.03 else "refund" if roll < 0.05 else "expense"
        merchant = rng.choice(MERCHANTS)
        rows.append(
            {
                "id": uuid.uuid4(),
                "user_id": user_id,
                "account_id": account_id,
                "amount": Decimal(rng.randint(100, 500_000)) / 100,
                "direction": "debit" if kind == "expense" else "credit",
                "transaction_type": kind,
                "description": f"UPI/{merchant}/{rng.randint(10**11, 10**12 - 1)}/SYNTHETIC",
                "source": "perf",
                "fingerprint": f"perf{n:059d}",
                "posted_on": FIRST_DAY + timedelta(days=n * 1050 // LEDGER_ROWS),
                "category_id": rng.choice(categories) if rng.random() < 0.75 else None,
                "category_source": "user",
            }
        )
    for start in range(0, len(rows), 5000):
        session.execute(insert(Transaction), rows[start : start + 5000])
    session.commit()


def statement_csv(rows: int) -> bytes:
    """A generic_indian_bank_v1 statement with ``rows`` lines during 2025."""
    out = io.StringIO()
    out.write("Date,Narration,Chq./Ref.No.,Value Dt,Withdrawal Amt.,Deposit Amt.,Closing Balance\n")
    balance = Decimal("1000000.00")
    for n in range(rows):
        day = (date(2025, 1, 1) + timedelta(days=n * 365 // rows)).strftime("%d/%m/%y")
        amount = Decimal(100 + n % 900) + Decimal("0.50")
        balance -= amount
        merchant = MERCHANTS[n % len(MERCHANTS)]
        out.write(f"{day},UPI/{merchant}/ORDER {n},0000000000,{day},{amount},,{balance}\n")
    return out.getvalue().encode()


def timed(client: TestClient, method: str, url: str, headers: dict[str, str]) -> list[float]:
    client.request(method, url, headers=headers)  # warm up
    samples = []
    for _ in range(RUNS):
        started = time.perf_counter()
        response = client.request(method, url, headers=headers)
        samples.append((time.perf_counter() - started) * 1000)
        if response.status_code != 200:
            raise RuntimeError(f"{url} -> {response.status_code}")
    return samples


def run(client: TestClient, headers: dict[str, str], session: Session) -> list[tuple[str, float]]:
    me = client.get("/api/v1/me", headers=headers).json()
    user_id = uuid.UUID(me["id"])
    account = client.post(
        "/api/v1/accounts", json={"name": "Perf Bank", "account_type": "bank"}, headers=headers
    ).json()
    seed_ledger(session, user_id, uuid.UUID(account["id"]))
    food = session.scalar(
        select(Category.id).where(Category.user_id == user_id, Category.name == "Food & Dining")
    )
    first_page = client.get("/api/v1/transactions?limit=50", headers=headers).json()
    reads = {
        "transactions: first page (50)": "/api/v1/transactions?limit=50",
        "transactions: next page": (
            f"/api/v1/transactions?limit=50&cursor={first_page['next_cursor']}"
        ),
        "transactions: search 'swiggy'": "/api/v1/transactions?limit=50&q=swiggy",
        "transactions: category + 2025": (
            f"/api/v1/transactions?limit=50&category_id={food}&from=2025-01-01&to=2025-12-31"
        ),
        "reports: summary, year 2025": "/api/v1/reports/summary?period=year&date=2025-06-01",
        "reports: monthly series, 3 years": (
            "/api/v1/reports/timeseries?granularity=month&from=2024-01-01&to=2026-11-30"
        ),
        "reports: categories, 2025": "/api/v1/reports/categories?from=2025-01-01&to=2025-12-31",
        "accounts with balances": "/api/v1/accounts",
        "budgets status": "/api/v1/budgets/status",
        "forecast": "/api/v1/forecasts/cashflow?months=3",
        "insights": "/api/v1/insights",
    }
    results = [
        (name, statistics.median(timed(client, "GET", url, headers))) for name, url in reads.items()
    ]

    other = client.post(
        "/api/v1/accounts", json={"name": "Import Bank", "account_type": "bank"}, headers=headers
    ).json()
    started = time.perf_counter()
    preview = client.post(
        "/api/v1/imports",
        files={"file": ("statement.csv", statement_csv(IMPORT_ROWS), "text/csv")},
        data={"account_id": other["id"], "profile_id": "generic_indian_bank_v1"},
        headers=headers,
    )
    results.append((f"import: upload + preview ({IMPORT_ROWS} rows)", _ms(started)))
    if preview.status_code != 201:
        raise RuntimeError(f"upload -> {preview.status_code}")
    started = time.perf_counter()
    commit = client.post(f"/api/v1/imports/{preview.json()['id']}/commit", headers=headers)
    results.append((f"import: commit ({IMPORT_ROWS} rows)", _ms(started)))
    if commit.status_code != 200 or commit.json()["status"] != "completed":
        raise RuntimeError(f"commit -> {commit.status_code}")
    question = {"question": "Why did I spend more this month than last month?"}
    samples = []
    for _ in range(RUNS):
        started = time.perf_counter()
        client.post("/api/v1/assistant/ask", json=question, headers=headers)
        samples.append(_ms(started))
    results.append(("assistant: compare periods", statistics.median(samples)))
    return results


def _ms(started: float) -> float:
    return (time.perf_counter() - started) * 1000


def main() -> int:
    from app.main import create_app

    database_url = os.environ.get("PERF_DATABASE_URL")
    if not database_url:
        print("Run this through `python scripts/dev.py perf`.", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory() as keys:
        key = load_or_create_dev_key(Path(keys))
        settings = Settings(
            app_env="test", database_url=database_url, rate_limit_enabled=False, log_level="WARNING"
        )
        verifier = TokenVerifier(
            StaticKeyProvider({key_id_for(key.public_key()): (key.public_key(), "ES256")}),
            issuer="finance-ai-perf",
            audience="authenticated",
            algorithms=["ES256"],
        )
        app = create_app(settings, token_verifier=verifier)
        email = "perf.user@example.test"
        token = mint_token(
            key,
            subject=dev_subject_for(email),
            email=email,
            issuer="finance-ai-perf",
            audience="authenticated",
            now=SystemClock().now(),
            lifetime=timedelta(hours=1),
        )
        try:
            with app.state.session_factory() as session:
                results = run(TestClient(app), {"Authorization": f"Bearer {token}"}, session)
        finally:
            app.state.engine.dispose()
    width = max(len(name) for name, _ in results)
    print(f"\nOne user, {LEDGER_ROWS} transactions. Median of {RUNS} runs, target < 1 s.")
    for name, ms in results:
        print(f"  {'PASS' if ms < TARGET_MS else 'SLOW'}  {name.ljust(width)}  {ms:8.1f} ms")
    return 0 if all(ms < TARGET_MS for _, ms in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())

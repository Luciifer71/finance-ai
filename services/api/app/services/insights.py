"""Explainable insights (handoff 6.11). Every insight cites the transactions it is based on
(up to the 10 largest, Krishay's choice) and explains itself with its numbers."""

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.insights import Payment, recurring, top_category_changes, unusual
from app.domain.merchant import normalize_merchant
from app.domain.money import format_money, percent_1dp
from app.domain.periods import period_bounds
from app.models import Category
from app.repositories import reports as report_repo
from app.repositories.reports import ExpenseRow
from app.services import budgets as budget_service

MAX_SOURCES = 10
UNUSUAL_LOOKBACK_DAYS = 30  # expenses checked (Krishay's choice)
UNUSUAL_HISTORY_DAYS = 90
RECURRING_HISTORY_DAYS = 400
DUE_WITHIN_DAYS = 14

CategoryOf = Callable[[ExpenseRow], UUID | None]
InsightType = Literal[
    "budget_at_risk", "unusual_transaction", "recurring_payment_due", "top_categories"
]


@dataclass
class Insight:
    type: InsightType
    title: str
    explanation: str
    amounts: dict[str, Decimal] = field(default_factory=dict)
    facts: dict[str, Any] = field(default_factory=dict)
    source_transaction_ids: list[UUID] = field(default_factory=list)


def rupees(value: Decimal) -> str:
    return f"₹{format_money(value)}"


def largest(rows: list[ExpenseRow]) -> list[UUID]:
    """Up to 10 transactions, biggest first (newest first on ties)."""
    ranked = sorted(rows, key=lambda r: (r.amount, r.posted_on, r.id), reverse=True)
    return [r.id for r in ranked[:MAX_SOURCES]]


def generate(session: Session, user_id: UUID, today: date) -> list[Insight]:
    uncategorized = session.scalar(
        select(Category.id).where(Category.user_id == user_id, Category.name == "Uncategorized")
    )
    names: dict[UUID, str] = {
        row.id: row.name
        for row in session.execute(
            select(Category.id, Category.name).where(Category.user_id == user_id)
        )
    }

    def category_of(row: ExpenseRow) -> UUID | None:
        return row.category_id if row.category_id is not None else uncategorized

    this_month = report_repo.expenses_between(session, user_id, today.replace(day=1), today)
    return [
        *_budgets_at_risk(session, user_id, today, this_month, category_of),
        *_unusual(session, user_id, today, category_of, names),
        *_recurring_due(session, user_id, today),
        *_top_categories(session, user_id, today, this_month, category_of),
    ]


def _budgets_at_risk(
    session: Session,
    user_id: UUID,
    today: date,
    this_month: list[ExpenseRow],
    category_of: CategoryOf,
) -> list[Insight]:
    found = []
    for entry in budget_service.status_for_month(session, user_id, today.replace(day=1), today):
        projection = entry.evaluation.projection
        if not projection.may_exceed or projection.projected is None:
            continue
        budget = entry.budget
        name = entry.category_name or "all spending"
        rows = [
            r
            for r in this_month
            if budget.category_id is None or category_of(r) == budget.category_id
        ]
        found.append(
            Insight(
                type="budget_at_risk",
                title=f"Budget for {name} may be exceeded",
                explanation=(
                    f"You have spent {rupees(entry.evaluation.spent)} of your "
                    f"{rupees(budget.amount)} {name} budget in {projection.days_elapsed} days; "
                    f"at this pace the month ends near {rupees(projection.projected)}."
                ),
                amounts={
                    "spent": entry.evaluation.spent,
                    "budget": budget.amount,
                    "projected": projection.projected,
                },
                facts={
                    "budget_id": str(budget.id),
                    "days_elapsed": projection.days_elapsed,
                    "days_in_month": projection.days_in_month,
                },
                source_transaction_ids=largest(rows),
            )
        )
    return found


def _unusual(
    session: Session,
    user_id: UUID,
    today: date,
    category_of: CategoryOf,
    names: dict[UUID, str],
) -> list[Insight]:
    recent_from = today - timedelta(days=UNUSUAL_LOOKBACK_DAYS - 1)
    rows = report_repo.expenses_between(
        session, user_id, recent_from - timedelta(days=UNUSUAL_HISTORY_DAYS), today
    )
    by_category: dict[UUID | None, list[ExpenseRow]] = defaultdict(list)
    for row in rows:
        by_category[category_of(row)].append(row)

    found = []
    for row in rows:
        if row.posted_on < recent_from:
            continue
        window_start = row.posted_on - timedelta(days=UNUSUAL_HISTORY_DAYS)
        earlier = [
            r.amount
            for r in by_category[category_of(row)]
            if window_start <= r.posted_on < row.posted_on
        ]
        rule = unusual(row.amount, earlier)
        if rule is None:
            continue
        key = category_of(row)
        category = names.get(key, "Uncategorized") if key is not None else "Uncategorized"
        found.append(
            Insight(
                type="unusual_transaction",
                title=f"Unusually large {category} expense",
                explanation=(
                    f"{rupees(row.amount)} on {row.posted_on.isoformat()} is far above your usual "
                    f"{category} expense: the median of the {rule.samples} before it in 90 days "
                    f"was {rupees(rule.median)}, and anything over {rupees(rule.threshold)} is "
                    f"flagged (median + 3 x {rupees(rule.mad)})."
                ),
                amounts={
                    "amount": row.amount,
                    "median": rule.median,
                    "mad": rule.mad,
                    "threshold": rule.threshold,
                },
                facts={"posted_on": row.posted_on.isoformat(), "samples": rule.samples},
                source_transaction_ids=[row.id],
            )
        )
    return found


def _recurring_due(session: Session, user_id: UUID, today: date) -> list[Insight]:
    rows = report_repo.expenses_between(
        session, user_id, today - timedelta(days=RECURRING_HISTORY_DAYS), today
    )
    by_merchant: dict[str, list[ExpenseRow]] = defaultdict(list)
    for row in rows:
        merchant = normalize_merchant(row.description)
        if merchant:
            by_merchant[merchant].append(row)

    found = []
    for merchant, merchant_rows in sorted(by_merchant.items()):
        pattern = recurring([Payment(r.posted_on, r.amount, r) for r in merchant_rows])
        if pattern is None or not today <= pattern.next_expected <= today + timedelta(
            days=DUE_WITHIN_DAYS
        ):
            continue
        found.append(
            Insight(
                type="recurring_payment_due",
                title=f"{merchant} payment expected soon",
                explanation=(
                    f"{merchant} has been paid {len(pattern.payments)} times, about every "
                    f"{pattern.median_gap_days} days, usually {rupees(pattern.typical_amount)}; "
                    f"the next payment is expected around {pattern.next_expected.isoformat()}."
                ),
                amounts={"typical_amount": pattern.typical_amount},
                facts={
                    "merchant": merchant,
                    "occurrences": len(pattern.payments),
                    "median_gap_days": pattern.median_gap_days,
                    "next_expected": pattern.next_expected.isoformat(),
                },
                source_transaction_ids=largest([p.ref for p in pattern.payments]),
            )
        )
    return found


def _top_categories(
    session: Session,
    user_id: UUID,
    today: date,
    this_month: list[ExpenseRow],
    category_of: CategoryOf,
) -> list[Insight]:
    current = report_repo.spending_by_category(session, user_id, today.replace(day=1), today)
    if not current:
        return []
    last_start, last_end = period_bounds("month", today.replace(day=1) - timedelta(days=1))
    previous = report_repo.spending_by_category(session, user_id, last_start, last_end)
    names: dict[object, str] = {row.category_id: row.name for row in [*previous, *current]}
    changes = top_category_changes(
        {row.category_id: row.net_spending for row in current},
        {row.category_id: row.net_spending for row in previous},
    )
    if not changes:
        return []
    top = changes[0]
    items = [
        {
            "category_id": str(c.key) if c.key else None,
            "name": names.get(c.key, "Uncategorized"),
            "this_month": format_money(c.this_month),
            "last_month": format_money(c.last_month),
            "change": format_money(c.change),
            "change_percent": percent_1dp(c.change, c.last_month),
        }
        for c in changes
    ]
    keys = {c.key for c in changes}
    rows = [r for r in this_month if category_of(r) in keys]
    top_name = items[0]["name"]
    direction = "more" if top.change >= 0 else "less"
    return [
        Insight(
            type="top_categories",
            title="Where your money went this month",
            explanation=(
                f"Your biggest category this month is {top_name} at {rupees(top.this_month)}, "
                f"{rupees(abs(top.change))} {direction} than last month."
            ),
            amounts={"top_this_month": top.this_month, "top_last_month": top.last_month},
            facts={"categories": items},
            source_transaction_ids=largest(rows),
        )
    ]

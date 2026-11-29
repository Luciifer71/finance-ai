"""The read-only assistant (handoff section 11).

``ask`` reads the question with the pure parser in ``app.domain.assistant`` and answers with
the same services and queries the REST endpoints use, filling a fixed sentence template with
their numbers. It never writes: the API runs it in a read-only database transaction.

Every answer carries:
- ``data``: the numbers (money as strings), the same values the REST endpoint returns;
- ``citations``: the REST endpoint that gives the same numbers, and the transactions behind it;
- ``limitations``: what the answer does not cover or assumes.
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.assistant import (
    EXAMPLES,
    DeclineReason,
    Intent,
    Named,
    Parsed,
    Period,
    Vocabulary,
    parse,
)
from app.domain.goals import add_months, project
from app.domain.merchant import normalize_merchant
from app.domain.money import format_money, percent_1dp
from app.domain.periods import month_label, period_bounds
from app.domain.reports import PeriodTotals
from app.models import Category, Goal
from app.repositories import accounts as account_repo
from app.repositories import reports as report_repo
from app.repositories import transactions as transaction_repo
from app.repositories.reports import CategoryRow, ExpenseRow
from app.services import accounts as account_service
from app.services import budgets as budget_service
from app.services import forecast as forecast_service
from app.services import goals as goal_service
from app.services import scenarios as scenario_service

MAX_CITED = 10
MAX_LISTED = 20  # find_transactions (Krishay's choice)
TOP_MERCHANTS = 5
COMPARE_TOP = 3
SPENDABLE_TYPES = ("bank", "cash", "wallet")  # affordability total (Krishay's choice)

DECLINE_ANSWERS: dict[DeclineReason, str] = {
    "not_allowed": (
        "I can't do that. I only answer questions about your own money, using fixed rules."
    ),
    "mutation": (
        "I can only read your data. I can't create, change, delete, move, pay or transfer "
        "anything; please use the app's screens for that."
    ),
    "other_people": "I can only answer questions about your own data.",
    "two_questions": "Please ask one thing at a time. You could ask these separately:",
    "needs_period": "Which period do you mean? For example 'this month' or 'last month'.",
    "needs_amount": (
        "How much is it? Please write the full amount, for example 'Can I afford ₹45,000?'."
    ),
    "unsupported": (
        "I can't use the number in your question yet (amount filters and 'last 30 days' are "
        "not supported). Try a period like 'this month' or 'in October'."
    ),
    "unparseable": "Sorry, I didn't understand that. You can ask things like:",
}


@dataclass(frozen=True)
class Citation:
    type: Literal["endpoint", "transaction"]
    ref: str


@dataclass
class Answer:
    answer: str
    intent: Intent | None
    declined: bool = False
    decline_reason: DeclineReason | None = None
    data: dict[str, Any] = field(default_factory=dict)
    citations: list[Citation] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)


def rupees(value: Decimal) -> str:
    return f"₹{format_money(value)}"


def _period_data(period: Period) -> dict[str, str]:
    return {"label": period.label, "from": period.start.isoformat(), "to": period.end.isoformat()}


def _endpoint(path: str) -> Citation:
    return Citation("endpoint", path)


def _transactions(ids: Sequence[UUID]) -> list[Citation]:
    return [Citation("transaction", str(i)) for i in ids]


def _largest(rows: Sequence[ExpenseRow]) -> list[UUID]:
    ranked = sorted(rows, key=lambda r: (r.amount, r.posted_on, r.id), reverse=True)
    return [r.id for r in ranked[:MAX_CITED]]


def _not_finished(period: Period, today: date) -> list[str]:
    if period.start <= today < period.end:
        return [f"{period.label} is not over yet: this covers up to {today.isoformat()}."]
    return []


def vocabulary(session: Session, user_id: UUID) -> Vocabulary:
    categories = session.execute(
        select(Category.id, Category.name).where(
            Category.user_id == user_id, Category.kind == "expense", Category.is_archived.is_(False)
        )
    ).all()
    accounts = account_repo.list_accounts(session, user_id, include_archived=False)
    goals = session.execute(select(Goal.id, Goal.name).where(Goal.user_id == user_id)).all()
    return Vocabulary(
        categories=[Named(row.id, row.name) for row in categories],
        accounts=[
            Named(a.id, a.name, tuple(p for p in (a.institution, a.last4) if p)) for a in accounts
        ],
        goals=[Named(row.id, row.name) for row in goals],
    )


def ask(session: Session, user_id: UUID, question: str, today: date) -> Answer:
    parsed = parse(question, today, vocabulary(session, user_id))
    if parsed.decline is not None or parsed.intent is None:
        return declined(parsed, parsed.decline or "unparseable")
    handlers = {
        "spending_summary": _spending_summary,
        "category_breakdown": _category_breakdown,
        "compare_periods": _compare_periods,
        "budget_status": _budget_status,
        "goal_status": _goal_status,
        "affordability": _affordability,
        "forecast": _forecast,
        "top_merchants": _top_merchants,
        "find_transactions": _find_transactions,
        "balance": _balance,
    }
    return handlers[parsed.intent](session, user_id, parsed, today)


def declined(parsed: Parsed, reason: DeclineReason) -> Answer:
    return Answer(
        answer=DECLINE_ANSWERS[reason],
        intent=parsed.intent,
        declined=True,
        decline_reason=reason,
        suggestions=parsed.suggestions or EXAMPLES,
    )


# --- spending ----------------------------------------------------------------------------


def _totals_data(totals: PeriodTotals) -> dict[str, str]:
    return {
        "gross_spending": format_money(totals.gross_spending),
        "refunds": format_money(totals.refunds),
        "net_spending": format_money(totals.net_spending),
        "income": format_money(totals.income),
        "net_cash_flow": format_money(totals.net_cash_flow),
    }


def _summary_endpoint(period: Period) -> Citation:
    return _endpoint(
        f"/api/v1/reports/summary?period={period.granularity}&date={period.start.isoformat()}"
    )


def _categories_endpoint(period: Period) -> Citation:
    return _endpoint(
        f"/api/v1/reports/categories?from={period.start.isoformat()}&to={period.end.isoformat()}"
    )


def _in_category(
    session: Session, user_id: UUID, rows: Sequence[ExpenseRow], category_ids: set[UUID | None]
) -> list[ExpenseRow]:
    """The rows whose report category is one of ``category_ids`` (no category = Uncategorized)."""
    uncategorized = session.scalar(
        select(Category.id).where(Category.user_id == user_id, Category.name == "Uncategorized")
    )
    return [
        r
        for r in rows
        if (r.category_id if r.category_id is not None else uncategorized) in category_ids
    ]


def _spending_summary(session: Session, user_id: UUID, parsed: Parsed, today: date) -> Answer:
    period = parsed.periods[0]
    expenses = report_repo.expenses_between(session, user_id, period.start, period.end)
    if parsed.categories:
        category = parsed.categories[0]
        rows = report_repo.spending_by_category(session, user_id, period.start, period.end)
        row = next((r for r in rows if r.category_id == category.id), None)
        gross = row.gross_spending if row else Decimal("0.00")
        back = row.refunds if row else Decimal("0.00")
        cited = _largest(_in_category(session, user_id, expenses, {category.id}))
        return Answer(
            answer=(
                f"In {period.label} you spent {rupees(gross - back)} on {category.name} "
                f"({rupees(gross)} spent, {rupees(back)} refunded)."
            ),
            intent="spending_summary",
            data={
                "period": _period_data(period),
                "category": {"id": str(category.id), "name": category.name},
                "gross_spending": format_money(gross),
                "refunds": format_money(back),
                "net_spending": format_money(gross - back),
            },
            citations=[_categories_endpoint(period), *_transactions(cited)],
            limitations=[
                "Transfers between your own accounts and excluded transactions are not counted.",
                *_not_finished(period, today),
            ],
        )
    totals = report_repo.period_totals(session, user_id, period.start, period.end)
    return Answer(
        answer=(
            f"In {period.label} you spent {rupees(totals.net_spending)} "
            f"({rupees(totals.gross_spending)} spent minus {rupees(totals.refunds)} refunds) and "
            f"received {rupees(totals.income)} income, so your net cash flow was "
            f"{rupees(totals.net_cash_flow)}."
        ),
        intent="spending_summary",
        data={"period": _period_data(period), "totals": _totals_data(totals)},
        citations=[_summary_endpoint(period), *_transactions(_largest(expenses))],
        limitations=[
            "Transfers between your own accounts and excluded transactions are not counted.",
            *_not_finished(period, today),
        ],
    )


def _category_items(rows: Sequence[CategoryRow], total: Decimal) -> list[dict[str, Any]]:
    return [
        {
            "category_id": str(r.category_id) if r.category_id else None,
            "name": r.name,
            "net_spending": format_money(r.net_spending),
            "share_percent": percent_1dp(r.net_spending, total) if total > 0 else None,
        }
        for r in rows
    ]


def _category_breakdown(session: Session, user_id: UUID, parsed: Parsed, today: date) -> Answer:
    period = parsed.periods[0]
    rows = report_repo.spending_by_category(session, user_id, period.start, period.end)
    total = sum((r.net_spending for r in rows), Decimal("0.00"))
    items = _category_items(rows, total)
    if items:
        top = ", ".join(
            f"{i['name']} ₹{i['net_spending']} ({i['share_percent'] or '0.0'}%)" for i in items[:3]
        )
        text = f"In {period.label} you spent {rupees(total)} in total. Biggest: {top}."
    else:
        text = f"You have no spending in {period.label}."
    expenses = report_repo.expenses_between(session, user_id, period.start, period.end)
    return Answer(
        answer=text,
        intent="category_breakdown",
        data={
            "period": _period_data(period),
            "total_net_spending": format_money(total),
            "items": items,
        },
        citations=[_categories_endpoint(period), *_transactions(_largest(expenses))],
        limitations=[
            "A refund linked to a purchase reduces that purchase's category.",
            *_not_finished(period, today),
        ],
    )


def _previous(period: Period) -> Period:
    if period.granularity == "month":
        start, end = period_bounds("month", add_months(period.start, -1))
        return Period(start, end, "month", start.strftime("%B %Y"))
    if period.granularity == "year":
        start, end = date(period.start.year - 1, 1, 1), date(period.start.year - 1, 12, 31)
        return Period(start, end, "year", str(start.year))
    length = period.end - period.start
    end = period.start - timedelta(days=1)
    start = end - length
    label = "the day before" if period.granularity == "day" else "the week before"
    return Period(start, end, period.granularity, f"{label} ({start.isoformat()})")


def _compare_periods(session: Session, user_id: UUID, parsed: Parsed, today: date) -> Answer:
    first, second = [*parsed.periods, _previous(parsed.periods[0])][:2]
    current, earlier = (first, second) if first.start >= second.start else (second, first)
    now = report_repo.period_totals(session, user_id, current.start, current.end)
    before = report_repo.period_totals(session, user_id, earlier.start, earlier.end)
    change = now.net_spending - before.net_spending

    rows_now = report_repo.spending_by_category(session, user_id, current.start, current.end)
    rows_before = report_repo.spending_by_category(session, user_id, earlier.start, earlier.end)
    names = {r.category_id: r.name for r in [*rows_before, *rows_now]}
    amount_now = {r.category_id: r.net_spending for r in rows_now}
    amount_before = {r.category_id: r.net_spending for r in rows_before}
    changes = [
        (key, amount_now.get(key, Decimal("0.00")), amount_before.get(key, Decimal("0.00")))
        for key in names
    ]
    changes = [c for c in changes if c[1] != c[2]]
    # The categories that moved most in the same direction as the total.
    more = change >= 0
    changes.sort(key=lambda c: (-(c[1] - c[2]) if more else c[1] - c[2], names[c[0]]))
    top = [c for c in changes if (c[1] > c[2]) == more][:COMPARE_TOP]

    cited_period = current if more else earlier
    expenses = report_repo.expenses_between(session, user_id, cited_period.start, cited_period.end)
    cited = _largest(_in_category(session, user_id, expenses, {c[0] for c in top}))

    direction = "more" if change > 0 else "less" if change < 0 else "the same"
    text = (
        f"You spent {rupees(now.net_spending)} in {current.label} and "
        f"{rupees(before.net_spending)} in {earlier.label}: "
        + (f"{rupees(abs(change))} {direction}." if change else "the same amount.")
    )
    if top:
        parts = ", ".join(
            f"{names[key]} {'+' if a > b else '-'}{rupees(abs(a - b))}" for key, a, b in top
        )
        text += f" The biggest changes: {parts}."
    return Answer(
        answer=text,
        intent="compare_periods",
        data={
            "current": {"period": _period_data(current), "totals": _totals_data(now)},
            "previous": {"period": _period_data(earlier), "totals": _totals_data(before)},
            "net_spending_change": format_money(change),
            "change_percent": percent_1dp(change, before.net_spending),
            "top_changes": [
                {
                    "category_id": str(key) if key else None,
                    "name": names[key],
                    "current": format_money(a),
                    "previous": format_money(b),
                    "change": format_money(a - b),
                }
                for key, a, b in top
            ],
        },
        citations=[
            _summary_endpoint(current),
            _summary_endpoint(earlier),
            _categories_endpoint(current),
            _categories_endpoint(earlier),
            *_transactions(cited),
        ],
        limitations=[
            "Spending is net of refunds; transfers and excluded transactions are not counted.",
            *_not_finished(current, today),
        ],
    )


# --- budgets, goals, affordability --------------------------------------------------------


def _budget_status(session: Session, user_id: UUID, parsed: Parsed, today: date) -> Answer:
    month = parsed.periods[0].start if parsed.periods else today.replace(day=1)
    label = month.strftime("%B %Y")
    entries = budget_service.status_for_month(session, user_id, month, today)
    if parsed.categories:
        wanted = {c.id for c in parsed.categories}
        entries = [e for e in entries if e.budget.category_id in wanted]
    items = []
    lines = []
    for entry in entries:
        ev = entry.evaluation
        name = entry.category_name or "All spending"
        items.append(
            {
                "budget_id": str(entry.budget.id),
                "category_id": str(entry.budget.category_id) if entry.budget.category_id else None,
                "category_name": entry.category_name,
                "amount": format_money(ev.amount),
                "spent": format_money(ev.spent),
                "remaining": format_money(ev.remaining),
                "percent_used": percent_1dp(ev.spent, ev.amount) or "0.0",
                "status": ev.status,
                "projected_spending": format_money(ev.projection.projected)
                if ev.projection.projected is not None
                else None,
                "may_exceed": ev.projection.may_exceed,
            }
        )
        used = items[-1]["percent_used"]
        line = f"{name}: {rupees(ev.spent)} of {rupees(ev.amount)} ({used}%), {ev.status}"
        if ev.projection.projected is not None:
            line += f"; at this pace about {rupees(ev.projection.projected)} by month end"
        lines.append(line + ".")
    if lines:
        text = f"Your budgets for {label}: " + " ".join(lines)
    elif parsed.categories:
        text = f"You have no budget for {parsed.categories[0].name} in {label}."
    else:
        text = f"You have no budgets for {label}."
    return Answer(
        answer=text,
        intent="budget_status",
        data={"month": month_label(month), "items": items},
        citations=[_endpoint(f"/api/v1/budgets/status?month={month_label(month)}")],
        limitations=["A month-end projection is only made for the current month, from day 7."],
    )


def _goal_status(session: Session, user_id: UUID, parsed: Parsed, today: date) -> Answer:
    if parsed.goals:
        wanted = {g.id for g in parsed.goals}
        goals = [g for g in goal_service.list_goals(session, user_id, None) if g.id in wanted]
    else:
        goals = goal_service.list_goals(session, user_id, "active")
    saved = goal_service.saved_amounts(session, user_id, [g.id for g in goals])
    rate = goal_service.default_saving(session, user_id, today)
    items = []
    lines = []
    for goal in goals:
        item: dict[str, Any] = {
            "goal_id": str(goal.id),
            "name": goal.name,
            "status": goal.status,
            "target_amount": format_money(goal.target_amount),
            "saved": format_money(saved[goal.id]),
            "remaining": format_money(max(goal.target_amount - saved[goal.id], Decimal("0.00"))),
            "months_needed": None,
            "projected_date": None,
            "on_track": None,
        }
        line = f"{goal.name}: {rupees(saved[goal.id])} saved of {rupees(goal.target_amount)}"
        if rate is not None and goal.status == "active":
            p = project(
                target=goal.target_amount,
                saved=saved[goal.id],
                monthly_saving=rate,
                today=today,
                target_date=goal.target_date,
            )
            item.update(
                months_needed=p.months_needed,
                projected_date=p.projected_date.isoformat(),
                on_track=p.on_track,
            )
            line += f"; about {p.months_needed} more months, around {p.projected_date.isoformat()}"
        items.append(item)
        lines.append(line + ".")
    text = " ".join(lines) if lines else "You have no active goals."
    limitations = [
        "Goals are reached with contributions you record; account balances are not used."
    ]
    if rate is None:
        limitations.append(
            "Not enough history to estimate how much you save each month, so no dates."
        )
    else:
        limitations.append(
            f"Dates assume you save {rupees(rate)} a month (median net cash flow of your last "
            "complete months, up to 3)."
        )
    return Answer(
        answer=text,
        intent="goal_status",
        data={
            "monthly_saving": format_money(rate) if rate is not None else None,
            "goals": items,
        },
        citations=[_endpoint(f"/api/v1/goals/{g.id}/projection") for g in goals],
        limitations=limitations,
    )


def _affordability(session: Session, user_id: UUID, parsed: Parsed, today: date) -> Answer:
    amount = parsed.amount
    if amount is None:  # parse() always sets one for this intent
        return declined(parsed, "needs_amount")
    account = parsed.accounts[0] if parsed.accounts else None
    category = parsed.categories[0] if parsed.categories else None
    scenario = scenario_service.purchase(
        session,
        user_id,
        amount=amount,
        account_id=account.id if account else None,
        category_id=category.id if category else None,
        today=today,
    )
    limitations = [
        "The purchase is treated as one payment today.",
        "Goal delays treat the amount as money that would otherwise have been saved.",
    ]
    if account and scenario.balance_before is not None:
        available = scenario.balance_before.amount
        estimated = scenario.balance_before.status == "estimated"
        source = f"your {account.name} balance"
        accounts_used = [account.name]
    else:
        accounts = [
            a
            for a in account_repo.list_accounts(session, user_id, include_archived=False)
            if a.account_type in SPENDABLE_TYPES
        ]
        balances = [account_service.balance_of(session, user_id, a, today) for a in accounts]
        available = sum((b.amount for b in balances), Decimal("0.00"))
        estimated = any(b.status == "estimated" for b in balances)
        source = "your bank, cash and wallet balances add up to"
        accounts_used = [a.name for a in accounts]
        limitations.append("Credit card accounts are not counted.")
    if estimated:
        limitations.append("At least one balance is an estimate, so this answer is too.")
    after = available - amount
    word = "estimated " if estimated else ""
    if account:
        text = f"{source[0].upper()}{source[1:]} is {word}{rupees(available)}."
    else:
        text = f"{source[0].upper()}{source[1:]} {word}{rupees(available)}."
    text += (
        f" After {rupees(amount)} you would have {rupees(after)}."
        if after >= 0
        else f" {rupees(amount)} is {rupees(-after)} more than that."
    )
    for b in scenario.budgets:
        if b.after.status != b.before.status:
            name = b.category_name or "all-spending"
            text += f" Your {name} budget would go from {b.before.status} to {b.after.status}."
    for g in scenario.goals:
        if g.delay_months:
            text += f" {g.goal.name} would be reached about {g.delay_months} months later."
    if scenario.monthly_saving is None:
        limitations.append("Not enough history to estimate monthly saving: no goal delays.")
    return Answer(
        answer=text,
        intent="affordability",
        data={
            "amount": format_money(amount),
            "available": format_money(available),
            "available_status": "estimated" if estimated else "verified",
            "accounts": accounts_used,
            "after": format_money(after),
            "enough": after >= 0,
            "month_net_spending_before": format_money(scenario.month_net_spending_before),
            "month_net_spending_after": format_money(scenario.month_net_spending_before + amount),
            "budgets": [
                {
                    "budget_id": str(b.budget_id),
                    "category_name": b.category_name,
                    "status_before": b.before.status,
                    "status_after": b.after.status,
                }
                for b in scenario.budgets
            ],
            "goals": [
                {"goal_id": str(g.goal.id), "name": g.goal.name, "delay_months": g.delay_months}
                for g in scenario.goals
            ],
        },
        citations=[_endpoint("/api/v1/scenarios/purchase"), _endpoint("/api/v1/accounts")],
        limitations=limitations,
    )


# --- forecast, merchants, transactions, balance -------------------------------------------


def _forecast(session: Session, user_id: UUID, parsed: Parsed, today: date) -> Answer:
    months = parsed.months_ahead
    result = forecast_service.cashflow(session, user_id, today, months)
    citation = _endpoint(f"/api/v1/forecasts/cashflow?months={months}")
    forecast = result.forecast
    if forecast is None:
        return Answer(
            answer=(
                "There isn't enough history for a forecast yet: it needs at least "
                f"{forecast_service.MIN_DAYS} days of transactions covering "
                f"{forecast_service.MIN_COMPLETE_MONTHS} complete months "
                f"(you have {result.days_of_history} days and "
                f"{len(result.complete_months)} complete months)."
            ),
            intent="forecast",
            data={"status": "insufficient_history", "months_requested": months},
            citations=[citation],
            limitations=["Import older statements to get a forecast."],
        )
    first = forecast.months[0]
    text = (
        f"For {first.month.strftime('%B %Y')} your net cash flow is likely about "
        f"{rupees(first.projected_net)} (between {rupees(first.low)} and {rupees(first.high)}), "
        f"confidence {forecast.confidence}."
    )
    if len(forecast.months) > 1:
        text += f" The same baseline is used for the next {len(forecast.months)} months."
    return Answer(
        answer=text,
        intent="forecast",
        data={
            "status": "ok",
            "months_requested": months,
            "confidence": forecast.confidence,
            "forecast": [
                {
                    "month": month_label(m.month),
                    "income": format_money(m.income),
                    "spending": format_money(m.spending),
                    "projected_net": format_money(m.projected_net),
                    "low": format_money(m.low),
                    "high": format_money(m.high),
                }
                for m in forecast.months
            ],
        },
        citations=[citation],
        limitations=[
            "Income and spending are the median of your last complete months (up to 3).",
            "It is an estimate from your history, not a promise.",
        ],
    )


def _top_merchants(session: Session, user_id: UUID, parsed: Parsed, today: date) -> Answer:
    period = parsed.periods[0]
    rows = report_repo.expenses_between(session, user_id, period.start, period.end)
    if parsed.categories:
        rows = _in_category(session, user_id, rows, {parsed.categories[0].id})
    by_merchant: dict[str, list[ExpenseRow]] = defaultdict(list)
    unnamed = 0
    for row in rows:
        merchant = normalize_merchant(row.description)
        if merchant:
            by_merchant[merchant].append(row)
        else:
            unnamed += 1
    ranked = sorted(by_merchant.items(), key=lambda kv: (-sum(r.amount for r in kv[1]), kv[0]))[
        :TOP_MERCHANTS
    ]
    items = [
        {
            "merchant": name,
            "total": format_money(sum((r.amount for r in group), Decimal("0.00"))),
            "count": len(group),
        }
        for name, group in ranked
    ]
    if items:
        text = (
            f"Your top merchants in {period.label}: "
            + ", ".join(f"{i['merchant']} ₹{i['total']} ({i['count']} payments)" for i in items)
            + "."
        )
    else:
        text = f"You have no expenses with a merchant name in {period.label}."
    limitations = [
        "Totals are expenses before refunds; transfers and excluded transactions are not counted."
    ]
    if unnamed:
        limitations.append(f"{unnamed} expenses had no recognisable merchant name.")
    return Answer(
        answer=text,
        intent="top_merchants",
        data={"period": _period_data(period), "items": items},
        citations=_transactions(_largest([r for _, group in ranked for r in group])),
        limitations=[*limitations, *_not_finished(period, today)],
    )


def _find_transactions(session: Session, user_id: UUID, parsed: Parsed, today: date) -> Answer:
    period = parsed.periods[0]
    category = parsed.categories[0] if parsed.categories else None
    filters = transaction_repo.TransactionFilters(
        category_id=category.id if category else None,
        date_from=period.start,
        date_to=period.end,
        query=parsed.search,
    )
    rows = transaction_repo.list_page(session, user_id, filters, limit=MAX_LISTED, after=None)
    rows = rows[:MAX_LISTED]
    totals = transaction_repo.match_totals(session, user_id, filters)
    what = " ".join(
        part
        for part in (
            f"matching '{parsed.search}'" if parsed.search else "",
            f"in {category.name}" if category else "",
        )
        if part
    )
    what = f" {what}" if what else ""
    text = (
        f"I found {totals.count} transactions{what} in {period.label}: "
        f"{rupees(totals.expenses)} spent and {rupees(totals.money_in)} received."
    )
    if totals.count > MAX_LISTED:
        text += f" Showing the {MAX_LISTED} newest."
    query = f"from={period.start.isoformat()}&to={period.end.isoformat()}"
    if parsed.search:
        query += f"&q={parsed.search}"
    if category:
        query += f"&category_id={category.id}"
    return Answer(
        answer=text,
        intent="find_transactions",
        data={
            "period": _period_data(period),
            "search": parsed.search,
            "category": category.name if category else None,
            "total_count": totals.count,
            "expenses_total": format_money(totals.expenses),
            "money_in_total": format_money(totals.money_in),
            "items": [
                {
                    "id": str(t.id),
                    "posted_on": t.posted_on.isoformat(),
                    "description": t.description,
                    "amount": format_money(t.amount),
                    "transaction_type": t.transaction_type,
                }
                for t in rows
            ],
        },
        citations=[
            _endpoint(f"/api/v1/transactions?{query}"),
            *_transactions([t.id for t in rows]),
        ],
        limitations=[
            "Searches the description text; excluded transactions are not included.",
            "'Received' is income and refunds; transfers are counted but not added up.",
        ],
    )


def _balance(session: Session, user_id: UUID, parsed: Parsed, today: date) -> Answer:
    on = min(parsed.periods[0].end, today) if parsed.periods else today
    accounts = account_repo.list_accounts(session, user_id, include_archived=False)
    if parsed.accounts:
        wanted = {a.id for a in parsed.accounts}
        accounts = [a for a in accounts if a.id in wanted]
    items = []
    lines = []
    spendable = []
    for account in accounts:
        balance = account_service.balance_of(session, user_id, account, on)
        if account.account_type in SPENDABLE_TYPES:
            spendable.append(balance)
        items.append(
            {
                "account_id": str(account.id),
                "name": account.name,
                "account_type": account.account_type,
                "balance": format_money(balance.amount),
                "status": balance.status,
                "reason": balance.reason,
                "verified_as_of": balance.verified_as_of.isoformat()
                if balance.verified_as_of
                else None,
            }
        )
        if balance.status == "verified":
            lines.append(f"{account.name}: {rupees(balance.amount)} (verified).")
        else:
            lines.append(f"{account.name}: about {rupees(balance.amount)} (an estimate).")
    data: dict[str, Any] = {"as_of": on.isoformat(), "accounts": items}
    if not accounts:
        text = "You have no accounts yet."
    else:
        text = f"Your balances on {on.isoformat()}: " + " ".join(lines)
    limitations = ["An estimated balance is not confirmed by a bank statement."]
    if len(accounts) > 1:
        total = sum((b.amount for b in spendable), Decimal("0.00"))
        total_status = (
            "estimated" if any(b.status == "estimated" for b in spendable) else "verified"
        )
        data["spendable_total"] = {"amount": format_money(total), "status": total_status}
        text += f" Bank, cash and wallet together: {rupees(total)}" + (
            " (an estimate)." if total_status == "estimated" else "."
        )
        limitations.append("The total leaves out credit card accounts.")
    return Answer(
        answer=text,
        intent="balance",
        data=data,
        citations=[
            _endpoint(f"/api/v1/accounts/{a.id}/balance?as_of={on.isoformat()}") for a in accounts
        ],
        limitations=limitations,
    )

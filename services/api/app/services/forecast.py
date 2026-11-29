"""Cash-flow forecast for the next months (handoff 6.10), from the user's complete months."""

from dataclasses import dataclass
from datetime import date
from uuid import UUID

from sqlalchemy.orm import Session

from app.domain.forecast import Forecast, MonthData, build_forecast
from app.domain.goals import add_months
from app.domain.periods import period_bounds
from app.repositories import reports as report_repo
from app.services import goals as goal_service

MIN_DAYS = 60
MIN_COMPLETE_MONTHS = 2
HISTORY_MONTHS = 12  # enough for baselines (3), the spread (12) and seasonality (12)


@dataclass(frozen=True)
class ForecastResult:
    status: str  # "ok" | "insufficient_history"
    days_of_history: int
    complete_months: list[date]
    forecast: Forecast | None
    category_names: dict[UUID | None, str]


def cashflow(session: Session, user_id: UUID, today: date, months: int) -> ForecastResult:
    first = goal_service.first_transaction_date(session, user_id)
    days = (today - first).days if first else 0
    complete = goal_service.complete_months(session, user_id, today)[-HISTORY_MONTHS:]
    if days < MIN_DAYS or len(complete) < MIN_COMPLETE_MONTHS:
        return ForecastResult("insufficient_history", days, complete, None, {})

    names: dict[UUID | None, str] = {}
    history = []
    for month in complete:
        start, end = period_bounds("month", month)
        totals = report_repo.period_totals(session, user_id, start, end)
        categories = report_repo.spending_by_category(session, user_id, start, end)
        names.update({row.category_id: row.name for row in categories})
        history.append(
            MonthData(
                month=month,
                income=totals.income,
                spending={row.category_id: row.net_spending for row in categories},
                net_cash_flow=totals.net_cash_flow,
            )
        )
    first_target = add_months(today.replace(day=1), 1)
    targets = [add_months(first_target, i) for i in range(months)]
    return ForecastResult("ok", days, complete, build_forecast(history, targets), names)

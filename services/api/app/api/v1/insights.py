"""Cash-flow forecast and explainable insights (handoff 6.10, 6.11)."""

from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.api.deps import CurrentUser, DbSession
from app.core.clock import Clock
from app.core.dependencies import get_clock
from app.domain.forecast import K
from app.domain.periods import month_label
from app.schemas.insights import (
    CategoryBaselineOut,
    DataWindowOut,
    ForecastMonthOut,
    ForecastOut,
    InsightList,
    InsightOut,
    MissingHistoryOut,
)
from app.services import forecast as forecast_service
from app.services import insights as insight_service

router = APIRouter(tags=["insights"])
ClockDep = Annotated[Clock, Depends(get_clock)]


@router.get("/forecasts/cashflow", response_model=ForecastOut)
def cashflow_forecast(
    user: CurrentUser,
    session: DbSession,
    clock: ClockDep,
    months: Annotated[int, Query(ge=1, le=6)] = 3,
) -> ForecastOut:
    """Next months' income, spending and net, with a likely range and its assumptions."""
    result = forecast_service.cashflow(session, user.id, clock.today(), months)
    window = DataWindowOut(
        first_transaction_days_ago=result.days_of_history,
        complete_months=[month_label(m) for m in result.complete_months],
    )
    forecast = result.forecast
    if forecast is None:
        return ForecastOut(
            status="insufficient_history",
            months_requested=months,
            data_window=window,
            missing=MissingHistoryOut(
                days_of_history=result.days_of_history,
                days_needed=forecast_service.MIN_DAYS,
                complete_months=len(result.complete_months),
                complete_months_needed=forecast_service.MIN_COMPLETE_MONTHS,
            ),
            confidence=None,
            k=None,
            mad=None,
            seasonality=None,
            income_baseline=None,
            category_baselines=[],
            forecast=[],
            first_forecast_month=None,
            assumptions=[
                "A forecast needs at least 60 days of transactions covering at least 2 complete "
                "calendar months. Import older statements to get one."
            ],
        )
    window_months = len(result.complete_months)
    used = min(window_months, 3)
    return ForecastOut(
        status="ok",
        months_requested=months,
        data_window=window,
        missing=None,
        confidence=forecast.confidence,
        k=str(K),
        mad=forecast.mad,
        seasonality="applied"
        if forecast.seasonality_applied
        else "not_applied_insufficient_history",
        income_baseline=forecast.income_baseline,
        category_baselines=[
            CategoryBaselineOut(
                category_id=cast(UUID | None, key),  # baselines are keyed by category id
                name=result.category_names.get(cast(UUID | None, key), "Uncategorized"),
                baseline=value,
            )
            for key, value in sorted(forecast.category_baselines.items(), key=lambda kv: -kv[1])
        ],
        forecast=[
            ForecastMonthOut(
                month=month_label(m.month),
                income=m.income,
                spending=m.spending,
                projected_net=m.projected_net,
                low=m.low,
                high=m.high,
            )
            for m in forecast.months
        ],
        first_forecast_month=forecast.months[0].month,
        assumptions=[
            f"Income and each category's spending are the median of your last {used} complete "
            "months.",
            "Transfers between your own accounts and excluded transactions are not counted.",
            f"The range is projected net -/+ {K} x MAD, where MAD ({forecast.mad:.2f}) is the "
            f"median absolute deviation of your last {min(window_months, 12)} complete months' "
            "net cash flow.",
            "Seasonality applied (12+ complete months)."
            if forecast.seasonality_applied
            else "Seasonality not applied: it needs 12 complete months.",
            "The current month is not forecast; the forecast starts next month.",
        ],
    )


@router.get("/insights", response_model=InsightList)
def list_insights(user: CurrentUser, session: DbSession, clock: ClockDep) -> InsightList:
    """Budgets at risk, unusual expenses, recurring payments due soon and top categories."""
    now = clock.now()
    items = insight_service.generate(session, user.id, clock.today())
    return InsightList(
        generated_at=now,
        items=[
            InsightOut(
                type=i.type,
                title=i.title,
                explanation=i.explanation,
                amounts=i.amounts,
                facts=i.facts,
                source_transaction_ids=i.source_transaction_ids,
                generated_at=now,
            )
            for i in items
        ],
    )

from datetime import date
from typing import Any, Literal
from uuid import UUID

from pydantic import Field

from app.schemas.common import ApiModel, MoneyOut, UtcDatetime


class InsightOut(ApiModel):
    type: Literal[
        "budget_at_risk", "unusual_transaction", "recurring_payment_due", "top_categories"
    ]
    title: str
    explanation: str = Field(description="A plain sentence with the numbers behind the insight")
    amounts: dict[str, MoneyOut]
    facts: dict[str, Any]
    source_transaction_ids: list[UUID] = Field(description="Up to the 10 largest transactions")
    generated_at: UtcDatetime


class InsightList(ApiModel):
    generated_at: UtcDatetime
    items: list[InsightOut]


class ForecastMonthOut(ApiModel):
    month: str = Field(examples=["2026-12"])
    income: MoneyOut
    spending: MoneyOut
    projected_net: MoneyOut
    low: MoneyOut
    high: MoneyOut


class CategoryBaselineOut(ApiModel):
    category_id: UUID | None
    name: str
    baseline: MoneyOut


class DataWindowOut(ApiModel):
    first_transaction_days_ago: int
    complete_months: list[str]


class MissingHistoryOut(ApiModel):
    days_of_history: int
    days_needed: int
    complete_months: int
    complete_months_needed: int


class ForecastOut(ApiModel):
    status: Literal["ok", "insufficient_history"]
    months_requested: int
    data_window: DataWindowOut
    missing: MissingHistoryOut | None
    confidence: Literal["low", "medium", "high"] | None
    k: str | None
    mad: MoneyOut | None
    seasonality: Literal["applied", "not_applied_insufficient_history"] | None
    income_baseline: MoneyOut | None
    category_baselines: list[CategoryBaselineOut]
    forecast: list[ForecastMonthOut]
    assumptions: list[str]
    first_forecast_month: date | None

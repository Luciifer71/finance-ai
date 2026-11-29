from typing import Any, Literal

from pydantic import Field

from app.domain.assistant import DeclineReason, Intent
from app.schemas.common import ApiModel


class AskIn(ApiModel):
    question: str = Field(
        min_length=1, max_length=500, examples=["How much did I spend this month?"]
    )


class CitationOut(ApiModel):
    type: Literal["endpoint", "transaction"]
    ref: str = Field(description="A REST path that returns the same numbers, or a transaction id")


class AskOut(ApiModel):
    answer: str = Field(description="A sentence built from the numbers in `data`")
    intent: Intent | None
    declined: bool
    decline_reason: DeclineReason | None
    data: dict[str, Any] = Field(description="The numbers behind the answer; money as strings")
    citations: list[CitationOut]
    limitations: list[str]
    suggestions: list[str] = Field(description="Questions to ask instead (when declined)")

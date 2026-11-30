"""Read-only assistant: answers questions with the same numbers as the REST endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import text

from app.api.deps import CurrentUser, DbSession
from app.api.limits import limit_per_user
from app.core.clock import Clock
from app.core.dependencies import get_clock
from app.schemas.assistant import AskIn, AskOut, CitationOut
from app.services import assistant as service

router = APIRouter(prefix="/assistant", tags=["assistant"])
ClockDep = Annotated[Clock, Depends(get_clock)]


@router.post("/ask", response_model=AskOut, dependencies=[Depends(limit_per_user("assistant"))])
def ask(body: AskIn, user: CurrentUser, session: DbSession, clock: ClockDep) -> AskOut:
    """Answer one question about your own money. Never changes anything: the database
    itself refuses writes for the rest of this request."""
    session.execute(text("SET TRANSACTION READ ONLY"))
    answer = service.ask(session, user.id, body.question, clock.today())
    session.rollback()
    return AskOut(
        answer=answer.answer,
        intent=answer.intent,
        declined=answer.declined,
        decline_reason=answer.decline_reason,
        data=answer.data,
        citations=[CitationOut(type=c.type, ref=c.ref) for c in answer.citations],
        limitations=answer.limitations,
        suggestions=answer.suggestions,
    )

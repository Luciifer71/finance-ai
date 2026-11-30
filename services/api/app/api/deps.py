"""Authentication dependency shared by every /api/v1 route."""

import hashlib
import logging
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.api.limits import address_of, check, limit_by_address
from app.core.errors import ProblemError
from app.core.logging import set_user_hash
from app.core.security import InvalidTokenError, KeysUnavailableError, TokenVerifier
from app.database import get_db
from app.models import User
from app.services import audit
from app.services.users import get_or_provision_user

logger = logging.getLogger(__name__)


def _unauthorized() -> ProblemError:
    # One generic answer for every reason, so a rejected token reveals nothing.
    return ProblemError(
        401,
        "auth.unauthorized",
        "Not authenticated",
        "A valid access token is required.",
        headers={"WWW-Authenticate": "Bearer"},
    )


# Declares "Authorization: Bearer <JWT>" in the OpenAPI contract. auto_error=False so a
# missing header gets our own problem response instead of FastAPI's default.
bearer_scheme = HTTPBearer(auto_error=False)


def user_hash(user_id: object) -> str:
    """A short, non-reversible id for logs, so log lines never carry the real user id."""
    return hashlib.sha256(str(user_id).encode()).hexdigest()[:16]


def _rejected(request: Request, session: Session) -> ProblemError:
    """Count a failed sign-in: the address's public limit (429 when exceeded), and one
    access_audit row when the same address fails 5 times in 15 minutes."""
    limit_by_address(request)
    address_hash = request.app.state.address_hasher(address_of(request))
    if request.app.state.failed_sign_ins.failed(address_hash):
        logger.warning("auth_failed_repeatedly", extra={"address_hash": address_hash})
        settings = request.app.state.settings
        audit.record(
            session,
            user_id=None,
            action="auth_failed_repeatedly",
            details={
                "address_hash": address_hash,
                "failures": settings.auth_failure_threshold,
                "window_minutes": settings.auth_failure_window_minutes,
            },
        )
        session.commit()
    return _unauthorized()


def get_current_user(
    request: Request,
    session: Annotated[Session, Depends(get_db)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> User:
    verifier: TokenVerifier | None = request.app.state.token_verifier
    token = credentials.credentials.strip() if credentials else ""
    if not token:
        raise _rejected(request, session)
    if verifier is None:
        raise ProblemError(503, "auth.not_configured", "Authentication not configured")
    try:
        claims = verifier.verify(token, request.app.state.clock.now())
    except InvalidTokenError as exc:
        # The reason is a fixed internal label (e.g. "ExpiredSignatureError"), never token data.
        logger.info("auth_rejected", extra={"reason": str(exc)})
        raise _rejected(request, session) from None
    except KeysUnavailableError:
        logger.warning("auth_keys_unavailable")
        raise ProblemError(
            503, "auth.keys_unavailable", "Authentication temporarily unavailable"
        ) from None

    check(request, "general", claims.subject)  # before any database work
    user = get_or_provision_user(session, claims)
    set_user_hash(user_hash(user.id))
    request.state.user_id = user.id
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]
DbSession = Annotated[Session, Depends(get_db)]

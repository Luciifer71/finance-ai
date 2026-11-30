"""Rate-limit dependencies (handoff section 12): per user after sign-in, per network
address before it. Limits live in ``app.core.ratelimit``; here they meet HTTP."""

from collections.abc import Callable

from fastapi import Request

from app.core.errors import ProblemError
from app.core.ratelimit import RateLimiter, client_address


def _too_many(retry_after: int) -> ProblemError:
    return ProblemError(
        429,
        "rate_limit.exceeded",
        "Too many requests",
        f"Please wait {retry_after} seconds and try again.",
        headers={"Retry-After": str(retry_after)},
    )


def check(request: Request, name: str, key: str) -> None:
    """Take one request from bucket ``name`` for ``key``; 429 when it is empty."""
    limiter: RateLimiter | None = request.app.state.rate_limiter
    if limiter is None:  # RATE_LIMIT_ENABLED=false
        return
    retry_after = limiter.hit(name, key)
    if retry_after is not None:
        raise _too_many(retry_after)


def address_of(request: Request) -> str:
    return client_address(request, request.app.state.settings.trust_proxy_headers)


def limit_by_address(request: Request) -> None:
    """For routes without sign-in (health checks) and for failed sign-ins."""
    check(request, "public", request.app.state.address_hasher(address_of(request)))


def limit_per_user(name: str) -> Callable[[Request], None]:
    """A route dependency for an extra per-user limit (imports, exports, assistant). Every
    attempt counts, also rejected ones (Krishay's choice). Runs after authentication."""

    def dependency(request: Request) -> None:
        check(request, name, str(request.state.user_id))

    return dependency

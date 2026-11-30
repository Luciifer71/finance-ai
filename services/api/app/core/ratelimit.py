"""In-process rate limits and failed sign-in tracking (handoff section 12).

Single instance only: each API process keeps its own counters in memory, so two
processes would allow twice as many requests, and a restart forgets them.

Token bucket: a bucket holds up to ``capacity`` tokens and refills evenly over
``per_seconds`` (120 per minute = one new token every half second). Every request
takes one token; an empty bucket means "429 Too Many Requests, retry after N s".
"""

import hashlib
import hmac
import math
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import Request

from app.core.config import Settings

MAX_BUCKETS = 10_000  # forget full buckets beyond this, so memory stays bounded


@dataclass(frozen=True)
class Limit:
    capacity: int
    per_seconds: float


def limits_from(settings: Settings) -> dict[str, Limit]:
    return {
        "general": Limit(settings.rate_limit_general_per_minute, 60),
        "imports": Limit(settings.rate_limit_imports_per_hour, 3600),
        "exports": Limit(settings.rate_limit_exports_per_hour, 3600),
        "assistant": Limit(settings.rate_limit_assistant_per_hour, 3600),
        "detect": Limit(settings.rate_limit_detect_per_hour, 3600),
        "public": Limit(settings.rate_limit_public_per_minute, 60),
    }


class RateLimiter:
    def __init__(self, limits: dict[str, Limit], now: Callable[[], float] = time.monotonic):
        self.limits = limits
        self._now = now
        self._buckets: dict[tuple[str, str], tuple[float, float]] = {}  # tokens, last update
        self._lock = threading.Lock()  # sync endpoints run in a thread pool

    def hit(self, name: str, key: str) -> int | None:
        """Take one token. None if allowed, else the whole seconds until one is available."""
        limit = self.limits[name]
        rate = limit.capacity / limit.per_seconds  # tokens per second
        with self._lock:
            now = self._now()
            tokens, last = self._buckets.get((name, key), (float(limit.capacity), now))
            tokens = min(float(limit.capacity), tokens + (now - last) * rate)
            if tokens >= 1:
                self._buckets[(name, key)] = (tokens - 1, now)
                if len(self._buckets) > MAX_BUCKETS:
                    self._forget_full(now)
                return None
            self._buckets[(name, key)] = (tokens, now)
            return max(1, math.ceil((1 - tokens) / rate))

    def _forget_full(self, now: float) -> None:
        for (name, key), (tokens, last) in list(self._buckets.items()):
            limit = self.limits[name]
            if tokens + (now - last) * limit.capacity / limit.per_seconds >= limit.capacity:
                del self._buckets[(name, key)]


class FailedSignIns:
    """Counts failed sign-ins per (hashed) network address. ``failed`` returns True on the
    failure that reaches the threshold within the window, then starts counting again,
    so a burst of failures gives one audit record, not one per failure."""

    def __init__(
        self, threshold: int, window_seconds: float, now: Callable[[], float] = time.monotonic
    ):
        self.threshold = threshold
        self.window_seconds = window_seconds
        self._now = now
        self._failures: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def failed(self, address_hash: str) -> bool:
        with self._lock:
            now = self._now()
            if len(self._failures) > MAX_BUCKETS:
                self._failures = {
                    k: v for k, v in self._failures.items() if now - v[-1] < self.window_seconds
                }
            recent = [
                t for t in self._failures.get(address_hash, []) if now - t < self.window_seconds
            ]
            recent.append(now)
            if len(recent) >= self.threshold:
                self._failures.pop(address_hash, None)
                return True
            self._failures[address_hash] = recent
            return False


class AddressHasher:
    """A keyed hash (HMAC-SHA256) of a network address, Krishay's choice: repeats can be
    told apart but the address cannot be recovered, not even by trying all 4 billion IPv4
    addresses, because the key is random and only in memory (a restart changes it)."""

    def __init__(self, key: bytes | None = None) -> None:
        self._key = key or secrets.token_bytes(32)

    def __call__(self, address: str) -> str:
        return hmac.new(self._key, address.encode(), hashlib.sha256).hexdigest()[:16]


def client_address(request: Request, trust_proxy_headers: bool) -> str:
    """The caller's address. ``X-Forwarded-For`` can be faked by anyone, so it is only used
    when ``TRUST_PROXY_HEADERS`` is on (hosting behind a known proxy); then the last entry,
    the one our proxy added, is the caller."""
    if trust_proxy_headers:
        forwarded = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",")]
        forwarded = [p for p in forwarded if p]
        if forwarded:
            return forwarded[-1]
    return request.client.host if request.client else "unknown"

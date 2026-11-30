"""M11: rate limits, failed sign-in auditing and blocked anonymous access (handoff section 12).

The module's own ``settings`` and ``app`` fixtures switch rate limiting on with small limits
and a fake monotonic clock, so tests never sleep.
"""

import hashlib
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.ratelimit import AddressHasher, FailedSignIns, Limit, RateLimiter, limits_from
from app.database import get_db
from app.main import create_app
from app.models import AccessAudit
from tests.conftest import ApiUser


class FakeTime:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def fake_time() -> FakeTime:
    return FakeTime()


@pytest.fixture
def settings(settings: Settings) -> Settings:
    return settings.model_copy(
        update={
            "rate_limit_enabled": True,
            "rate_limit_general_per_minute": 6,
            "rate_limit_imports_per_hour": 2,
            "rate_limit_exports_per_hour": 1,
            "rate_limit_assistant_per_hour": 2,
            "rate_limit_public_per_minute": 10,
        }
    )


@pytest.fixture
def app(settings, clock, token_verifier, db_session: Session, fake_time: FakeTime) -> FastAPI:
    application = create_app(
        settings,
        clock=clock,
        token_verifier=token_verifier,
        rate_limiter=RateLimiter(limits_from(settings), now=fake_time),
        failed_sign_ins=FailedSignIns(5, 15 * 60, now=fake_time),
    )

    def override_get_db() -> Iterator[Session]:
        yield db_session

    application.dependency_overrides[get_db] = override_get_db
    return application


def audit_rows(session: Session) -> list[AccessAudit]:
    return list(
        session.scalars(select(AccessAudit).where(AccessAudit.action == "auth_failed_repeatedly"))
    )


# --- general per-user limit -------------------------------------------------------------


def test_general_limit_per_user_with_retry_after(client: TestClient, user_a: ApiUser, fake_time):
    # 6 per minute; signing in used 1 -> 5 more allowed
    for _ in range(5):
        assert client.get("/api/v1/me", headers=user_a.headers).status_code == 200
    response = client.get("/api/v1/me", headers=user_a.headers)
    assert response.status_code == 429
    # one token every 10 s (6 per 60 s); the bucket is empty -> 10 s
    assert response.headers["Retry-After"] == "10"
    body = response.json()
    assert (body["code"], body["status"]) == ("rate_limit.exceeded", 429)
    fake_time.now += 10
    assert client.get("/api/v1/me", headers=user_a.headers).status_code == 200


def test_one_users_limit_does_not_affect_another(client, user_a: ApiUser, user_b: ApiUser):
    while client.get("/api/v1/me", headers=user_a.headers).status_code == 200:
        pass
    assert client.get("/api/v1/me", headers=user_b.headers).status_code == 200


# --- imports, exports, assistant ------------------------------------------------------------


def test_every_import_attempt_counts_even_rejected_files(client, user_a: ApiUser):
    bad = {"file": ("x.csv", b"not,a,statement\n", "text/csv")}
    form = {"account_id": "00000000-0000-0000-0000-000000000000", "profile_id": "nope"}
    statuses = [
        client.post("/api/v1/imports", files=bad, data=form, headers=user_a.headers).status_code
        for _ in range(3)
    ]
    assert 429 not in statuses[:2] and statuses[2] == 429  # 2 per hour


def test_export_limit(client, user_a: ApiUser):
    assert client.get("/api/v1/export", headers=user_a.headers).status_code == 200
    response = client.get("/api/v1/export", headers=user_a.headers)
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "3600"  # 1 per hour


def test_assistant_limit(client, user_a: ApiUser):
    body = {"question": "What is my balance?"}
    for _ in range(2):
        response = client.post("/api/v1/assistant/ask", json=body, headers=user_a.headers)
        assert response.status_code == 200
    response = client.post("/api/v1/assistant/ask", json=body, headers=user_a.headers)
    assert response.status_code == 429


# --- before sign-in: per address ---------------------------------------------------------


def test_public_routes_are_limited_per_address(client: TestClient):
    for _ in range(10):
        assert client.get("/health").status_code == 200
    response = client.get("/health")
    assert response.status_code == 429 and response.headers["Retry-After"] == "6"


def test_forwarded_header_is_ignored_unless_trusted(client: TestClient):
    for i in range(10):
        client.get("/health", headers={"X-Forwarded-For": f"203.0.113.{i}"})
    # faking a new address does not give a fresh limit
    assert client.get("/health", headers={"X-Forwarded-For": "198.51.100.7"}).status_code == 429


def test_forwarded_header_is_used_when_trusted(settings, clock, token_verifier, fake_time):
    trusted = settings.model_copy(update={"trust_proxy_headers": True})
    client = TestClient(
        create_app(
            trusted,
            clock=clock,
            token_verifier=token_verifier,
            rate_limiter=RateLimiter(limits_from(trusted), now=fake_time),
        )
    )
    for _ in range(10):
        client.get("/health", headers={"X-Forwarded-For": "203.0.113.1, 198.51.100.1"})
    # the proxy appends the caller last: 198.51.100.1 is used up, 198.51.100.2 is not
    assert client.get("/health", headers={"X-Forwarded-For": "198.51.100.1"}).status_code == 429
    assert client.get("/health", headers={"X-Forwarded-For": "198.51.100.2"}).status_code == 200


# --- failed sign-ins -------------------------------------------------------------------------


def test_five_failed_sign_ins_in_15_minutes_write_one_audit_row(
    client: TestClient, db_session: Session, fake_time
):
    bad = {"Authorization": "Bearer not-a-real-token"}
    for _ in range(4):
        assert client.get("/api/v1/me", headers=bad).status_code == 401
    assert audit_rows(db_session) == []
    assert client.get("/api/v1/me").status_code == 401  # a missing token counts too
    (row,) = audit_rows(db_session)
    assert row.user_id is None
    assert set(row.details) == {"address_hash", "failures", "window_minutes"}
    assert (row.details["failures"], row.details["window_minutes"]) == (5, 15)
    assert len(row.details["address_hash"]) == 16
    assert "testclient" not in str(row.details)  # the address itself is never stored
    assert "not-a-real-token" not in str(row.details)
    # counting starts again: the next 4 failures write nothing more
    for _ in range(4):
        client.get("/api/v1/me", headers=bad)
    assert len(audit_rows(db_session)) == 1


def test_failures_spread_over_more_than_15_minutes_are_not_reported(
    client: TestClient, db_session: Session, fake_time
):
    for _ in range(5):
        client.get("/api/v1/me")
        fake_time.now += 4 * 60  # 5 failures over 16 minutes: never 5 within 15
    assert audit_rows(db_session) == []


def test_repeated_failures_also_hit_the_address_limit(client: TestClient):
    statuses = [client.get("/api/v1/me").status_code for _ in range(11)]
    assert statuses[:10] == [401] * 10 and statuses[10] == 429


# --- anonymous access ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path"),
    [("POST", "/api/v1/imports"), ("GET", "/api/v1/export"), ("POST", "/api/v1/assistant/ask")],
)
def test_import_export_and_assistant_need_sign_in(client: TestClient, method: str, path: str):
    assert client.request(method, path).status_code == 401


# --- the building blocks ---------------------------------------------------------------------


def test_token_bucket_refills_evenly_and_caps_at_capacity():
    time = FakeTime()
    limiter = RateLimiter({"x": Limit(2, 60)}, now=time)  # one token every 30 s
    assert [limiter.hit("x", "k") for _ in range(3)] == [None, None, 30]
    time.now += 15
    assert limiter.hit("x", "k") == 15  # half a token: 15 s to go
    time.now += 3600  # a long pause refills to 2, not more
    assert [limiter.hit("x", "k") for _ in range(3)] == [None, None, 30]


def test_full_buckets_are_forgotten_when_there_are_too_many(monkeypatch):
    monkeypatch.setattr("app.core.ratelimit.MAX_BUCKETS", 3)
    time = FakeTime()
    limiter = RateLimiter({"x": Limit(1, 1)}, now=time)
    for key in "abc":
        limiter.hit("x", key)
    time.now += 10  # a, b and c are full again
    limiter.hit("x", "d")
    assert limiter._buckets.keys() == {("x", "d")}


def test_address_hash_is_keyed_and_stable():
    hasher = AddressHasher(b"k" * 32)
    assert hasher("203.0.113.1") == hasher("203.0.113.1") != hasher("203.0.113.2")
    # not a plain hash anyone could recompute
    assert hasher("203.0.113.1") != hashlib.sha256(b"203.0.113.1").hexdigest()[:16]
    assert AddressHasher()("203.0.113.1") != AddressHasher()("203.0.113.1")  # random keys


# --- the session-wide log check (tests/conftest.py) ------------------------------------


def test_the_log_check_sees_every_request_and_would_catch_a_leak(client: TestClient):
    from app.core.logging import redact_text
    from tests.conftest import FORBIDDEN_IN_LOGS, LOG_CAPTURE

    seen = len(LOG_CAPTURE.lines)
    client.get("/health")
    assert len(LOG_CAPTURE.lines) > seen  # the access log line was captured

    jwt = "eyJhbGciOiJFUzI1NiJ9" + ".eyJzdWIiOiJ4In0.c2ln"  # split: not a real token literal
    raw = [f"Authorization: Bearer {jwt}", "user.a@example.test", "password=hunter2"]
    for line in raw:
        assert any(p.search(line) for p in FORBIDDEN_IN_LOGS.values()), line
    # what the redaction filter writes instead is accepted
    assert not any(p.search(redact_text(f"Bearer {jwt}")) for p in FORBIDDEN_IN_LOGS.values())


def test_detect_has_its_own_limit_separate_from_imports(
    client, user_a: ApiUser, settings, fake_time
):
    """Krishay's choice: "which format is this file?" has its own hourly limit (30 by default)."""
    assert settings.rate_limit_detect_per_hour == 30
    # this module's general limit is 6 a minute; lift it so only the detect limit applies
    client.app.state.rate_limiter.limits["general"] = Limit(1000, 60)
    fake_time.now += 60  # refills the general bucket at the new rate (detect: +0.5 token)
    csv = {"file": ("x.csv", b"date,description,amount\n2026-11-05,Chai,-20\n", "text/csv")}
    for _ in range(30):
        assert (
            client.post("/api/v1/imports/detect", files=csv, headers=user_a.headers).status_code
            == 200
        )
    assert (
        client.post("/api/v1/imports/detect", files=csv, headers=user_a.headers).status_code == 429
    )

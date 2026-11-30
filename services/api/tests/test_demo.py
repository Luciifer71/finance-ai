"""The end-to-end demo (`scripts/dev.py demo`) passes against the test app."""

from collections.abc import Iterator
from contextlib import contextmanager

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.clock import FixedClock
from app.core.security import dev_subject_for
from app.jobs.handlers import HANDLERS
from app.jobs.runner import process_available
from app.tools.demo import Demo, print_table, run_demo
from tests.conftest import TokenFactory


def test_every_demo_step_passes(
    client: TestClient,
    db_session: Session,
    make_token: TokenFactory,
    clock: FixedClock,
    capsys,
):
    @contextmanager
    def scope() -> Iterator[Session]:
        yield db_session

    def token_for(user: str) -> str:
        email = f"demo.{user}@example.test"
        return make_token(dev_subject_for(email), email)

    demo = Demo(
        client=client,
        token_for=token_for,
        run_worker=lambda: process_available(scope, HANDLERS, "demo-worker", clock),
    )
    results = run_demo(demo)
    print_table(results)

    failed = [(step, detail) for step, ok, detail in results if not ok]
    assert failed == []
    assert len(results) == 38  # journeys 1-12 plus the user B checks
    assert "38/38 checks passed" in capsys.readouterr().out


def test_tool_settings_ignore_a_developers_auth_mode(
    monkeypatch, test_database_url, token_verifier
):
    """On Krishay's laptop `.env` sets AUTH_MODE=dev; `dev.py demo` and `perf` crashed with
    "AUTH_MODE=dev is only allowed when APP_ENV=development"."""
    from app.main import create_app
    from app.tools.demo import tool_settings

    monkeypatch.setenv("AUTH_MODE", "dev")
    settings = tool_settings(test_database_url)
    assert settings.auth_mode == "jwks"
    create_app(settings, token_verifier=token_verifier).state.engine.dispose()  # no error

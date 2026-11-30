"""Regressions found while trying the API by hand in /docs."""

import io
import json
import logging

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.logging import AppLogHandler
from app.main import create_app
from tests.conftest import ApiUser


def test_access_log_shows_full_template_for_router_routes(app: FastAPI, user_a: ApiUser):
    client = TestClient(app)
    stream = io.StringIO()
    handler = AppLogHandler()
    handler.setStream(stream)
    access = logging.getLogger("app.access")
    access.addHandler(handler)
    try:
        client.get(
            "/api/v1/accounts/00000000-0000-0000-0000-000000000000",
            headers={**user_a.headers, "X-Request-ID": "0123456789abcdef0123456789abcdef"},
        )
    finally:
        access.removeHandler(handler)
    line = json.loads(stream.getvalue().strip().splitlines()[-1])
    assert line["path"] == "/api/v1/accounts/{account_id}"
    # Our own request id has 10 digits in a row, but it is not user data: never redacted.
    assert line["request_id"] == "0123456789abcdef0123456789abcdef"


def test_openapi_documents_the_real_error_shape(settings: Settings):
    spec = create_app(settings).openapi()
    responses = spec["paths"]["/api/v1/accounts"]["post"]["responses"]
    assert responses["422"]["content"] == {
        "application/problem+json": {"schema": {"$ref": "#/components/schemas/ValidationProblem"}}
    }
    assert "401" in responses
    assert "HTTPValidationError" not in spec["components"]["schemas"]


def test_committing_a_large_statement_inserts_every_row(client: TestClient, user_a: ApiUser):
    """Found by `dev.py perf` (M11): one INSERT for all rows passed PostgreSQL's limit of
    65,535 query parameters (11 per row), so statements over ~5,900 rows failed to commit."""
    from app.tools.perf import statement_csv

    account = client.post(
        "/api/v1/accounts", json={"name": "Big", "account_type": "bank"}, headers=user_a.headers
    ).json()
    preview = client.post(
        "/api/v1/imports",
        files={"file": ("big.csv", statement_csv(6_500), "text/csv")},
        data={"account_id": account["id"], "profile_id": "generic_indian_bank_v1"},
        headers=user_a.headers,
    )
    assert preview.status_code == 201, preview.text
    commit = client.post(f"/api/v1/imports/{preview.json()['id']}/commit", headers=user_a.headers)
    assert commit.status_code == 200, commit.text
    assert (commit.json()["status"], commit.json()["rows_imported"]) == ("completed", 6_500)

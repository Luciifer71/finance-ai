"""M12: import diagnostics. Which profile fits a file (POST /imports/detect), and row and
file problems explained with what was found and what to do."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.importers.detect import ROW_HELP, detect
from app.models import ImportRow, TransactionImport
from tests.conftest import ApiUser
from tests.factories import add_account

FIXTURES = Path(__file__).parent / "fixtures" / "statements"


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def detect_file(client: TestClient, user: ApiUser, data: bytes):
    return client.post(
        "/api/v1/imports/detect",
        files={"file": ("statement.csv", data, "text/csv")},
        headers=user.headers,
    )


# --- detect -------------------------------------------------------------------------------------


def test_detects_the_generic_bank_layout_and_shows_matched_columns(client, user_a: ApiUser):
    response = detect_file(client, user_a, fixture("clean_12_rows.csv"))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["suggested_profile_id"] == "generic_indian_bank_v1"
    assert "not yet verified" in body["message"]  # the profile is synthetic so far
    best = body["candidates"][0]
    assert (best["profile_id"], best["fits"], best["header_row_number"]) == (
        "generic_indian_bank_v1",
        True,
        1,
    )
    assert best["matched_columns"] == {
        "date": "Date",
        "narration": "Narration",
        "reference": "Chq./Ref.No.",
        "value_date": "Value Dt",
        "debit": "Withdrawal Amt.",
        "credit": "Deposit Amt.",
        "balance": "Closing Balance",
    }
    simple = body["candidates"][1]
    assert (simple["profile_id"], simple["fits"]) == ("simple_v1", False)
    assert "amount" in simple["missing_columns"]


def test_header_below_a_preamble_is_found():
    result = detect(fixture("preamble_footer.csv"))
    assert result.best is not None and result.best.id == "generic_indian_bank_v1"
    assert result.candidates[0].header_row_number == 7  # after the bank's 6 preamble lines


def test_simple_spreadsheet_is_detected():
    result = detect(b"date,description,amount\n2026-11-05,Chai,-20.00\n")
    assert result.best is not None and result.best.id == "simple_v1"


def test_unknown_layout_lists_what_is_missing(client, user_a: ApiUser):
    body = detect_file(client, user_a, b"When,What,How much\n05/11/26,Chai,20\n").json()
    assert body["suggested_profile_id"] is None
    assert "No profile fits" in body["message"]
    assert all(not c["fits"] for c in body["candidates"])
    generic = next(c for c in body["candidates"] if c["profile_id"] == "generic_indian_bank_v1")
    assert generic["missing_columns"] == ["Date", "Narration", "Withdrawal Amt.", "Deposit Amt."]


@pytest.mark.parametrize(
    ("data", "code"),
    [(b"", "import.empty_file"), (b"\x00\x01binary", "import.binary_file")],
)
def test_unreadable_files_are_problems(client, user_a: ApiUser, data: bytes, code: str):
    response = detect_file(client, user_a, data)
    assert (response.status_code, response.json()["code"]) == (422, code)


def test_detect_saves_nothing(client, user_a: ApiUser, db_session: Session):
    def counts() -> tuple[int, int]:
        imports = db_session.scalar(select(func.count()).select_from(TransactionImport))
        rows = db_session.scalar(select(func.count()).select_from(ImportRow))
        return imports, rows

    before = counts()
    assert detect_file(client, user_a, fixture("clean_12_rows.csv")).status_code == 200
    assert counts() == before


# --- row and file messages ----------------------------------------------------------------------


def test_row_problems_say_what_was_found_and_what_to_do(
    client, user_a: ApiUser, db_session: Session
):
    account = add_account(db_session, user_a.id)
    response = client.post(
        "/api/v1/imports",
        files={"file": ("statement.csv", fixture("malformed.csv"), "text/csv")},
        data={"account_id": str(account.id), "profile_id": "generic_indian_bank_v1"},
        headers=user_a.headers,
    )
    assert response.status_code == 201, response.text
    rows = {r["description"] or r["row_number"]: r for r in response.json()["rows"]}
    bad_date = next(r for r in response.json()["rows"] if r["error_code"] == "import.row.bad_date")
    assert "'31/02/26'" in bad_date["error_message"]
    assert "05/11/26" in bad_date["error_message"]  # an example in the profile's format
    assert bad_date["how_to_fix"] == ROW_HELP["import.row.bad_date"]
    text_amount = next(
        r
        for r in response.json()["rows"]
        if r["error_code"] == "import.row.bad_amount" and r["row_number"] == 6
    )
    assert "withdrawal 'abc'" in text_amount["error_message"]
    valid = rows["UPI/OK ONE"]
    assert (valid["status"], valid["how_to_fix"]) == ("valid", None)
    for row in response.json()["rows"]:
        if row["error_code"]:
            assert row["how_to_fix"], row["error_code"]  # every problem has advice


def test_no_header_names_the_missing_columns(client, user_a: ApiUser, db_session: Session):
    account = add_account(db_session, user_a.id)
    response = client.post(
        "/api/v1/imports",
        files={"file": ("s.csv", b"date,description,amount\n2026-11-05,Chai,-20\n", "text/csv")},
        data={"account_id": str(account.id), "profile_id": "generic_indian_bank_v1"},
        headers=user_a.headers,
    )
    body = response.json()
    assert (response.status_code, body["code"]) == (422, "import.no_header")
    # "description" is an accepted name for the narration column, so only amounts are missing
    assert "missing columns: 'Withdrawal Amt.', 'Deposit Amt.'" in body["detail"]
    assert "Detect format" in body["detail"]


def test_every_row_error_code_has_advice():
    import app.importers.parser as parser

    source = Path(parser.__file__).read_text()
    codes = set(__import__("re").findall(r'"(import\.row\.[a-z_]+)"', source))
    codes.discard("import.row.bad_balance")  # a warning, not a row error
    assert codes <= set(ROW_HELP), codes - set(ROW_HELP)

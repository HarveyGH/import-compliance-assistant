"""
Shared setup for the back-end tests (pytest loads this file by itself).

The tests never touch the real MySQL database or the real evaluation export:
  - the database lookup is replaced by a small dictionary (monkeypatch)
  - the evaluation file is a tiny JSON file written to a temporary folder
So they run in seconds, need no running services, and always see the same data.
"""

import json

import pytest
from fastapi.testclient import TestClient

from api import db, evaldata
from api.main import app
from api.passwords import hash_password
from api.security import User, create_token

# One known customer password. Hashed once here, because bcrypt is slow on purpose.
CUSTOMER_PASSWORD = "harvey-pass-123"
CUSTOMER_HASH = hash_password(CUSTOMER_PASSWORD)

# The pretend customers table joined with web_credentials, keyed by email.
FAKE_LOGINS = {
    "harvey@example.com": {"customer_id": 22, "first_name": "Harvey", "password_hash": CUSTOMER_HASH},
    "nopassword@example.com": {"customer_id": 39, "first_name": "Bo", "password_hash": None},
}


def fake_case(case_id: str, case_type: str, customer_id: int) -> dict:
    """One made-up question with every field filled, so we can see what gets removed."""
    return {
        "id": case_id,
        "type": case_type,
        "lang": "en",
        "question": f"Question {case_id}",
        "answer": f"Answer {case_id}",
        "expected": f"Expected {case_id}",
        "customerId": customer_id,
        "refusedByCode": None,
        "usedReact": True,
        "toolsCalled": ["search_documents"],
        "retrieved": ["[guide.md] retrieved text"],
        "evidence": {"found": 1, "total": 1},
        "correctness": {"score": 1, "reason": "judge reason"},
        "faithfulness": {"score": 1, "reason": "judge reason"},
    }


# Two document questions (everyone may see), one for customer 22, one for customer 39.
FAKE_EVAL = {
    "judge": "test-judge",
    "public": False,
    "cases": [
        fake_case("doc1", "single_hop", 1),
        fake_case("doc2", "multi_hop", 1),
        fake_case("c22", "self", 22),
        fake_case("c39", "cross_source", 39),
    ],
}


@pytest.fixture(autouse=True)
def fake_data(tmp_path, monkeypatch):
    """Runs before every test: point the back end at fake data instead of the real thing."""
    monkeypatch.setattr(db, "find_login", lambda email: FAKE_LOGINS.get(email))

    eval_file = tmp_path / "eval.json"
    eval_file.write_text(json.dumps(FAKE_EVAL), encoding="utf-8")
    monkeypatch.setattr(evaldata, "EVAL_JSON", str(eval_file))


@pytest.fixture
def client():
    """Sends requests to the app directly, without starting a server."""
    return TestClient(app)


def auth(token: str) -> dict:
    """The header a logged-in browser sends."""
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def developer_headers():
    return auth(create_token(User(role="developer", name="Developer")))


@pytest.fixture
def customer22_headers():
    return auth(create_token(User(role="customer", customerId=22, name="Harvey")))

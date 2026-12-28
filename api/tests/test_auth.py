"""Logging in, and checking who is logged in."""

import datetime

import jwt
import pytest

from api.config import DEVELOPER_PASSWORD, JWT_SECRET
from api.tests.conftest import CUSTOMER_PASSWORD, auth


def test_health(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


# ---------- Developer login ----------
def test_developer_login_with_the_right_password(client):
    response = client.post("/api/login/developer", json={"password": DEVELOPER_PASSWORD})
    assert response.status_code == 200
    assert response.json()["user"]["role"] == "developer"
    assert response.json()["token"]


def test_developer_login_with_a_wrong_password(client):
    response = client.post("/api/login/developer", json={"password": "wrong"})
    assert response.status_code == 401


# ---------- Customer login ----------
def test_customer_login_with_the_right_password(client):
    response = client.post(
        "/api/login/customer", json={"email": "harvey@example.com", "password": CUSTOMER_PASSWORD}
    )
    assert response.status_code == 200
    assert response.json()["user"] == {"role": "customer", "customerId": 22, "name": "Harvey"}


@pytest.mark.parametrize(
    "email, password",
    [
        ("harvey@example.com", "wrong-password"),  # wrong password
        ("nobody@example.com", CUSTOMER_PASSWORD),  # email that is not a customer
        ("nopassword@example.com", "anything-123"),  # customer with no web password yet
    ],
)
def test_every_failed_customer_login_gives_the_same_answer(client, email, password):
    # The same status and the same words, so the answer never reveals which emails exist.
    response = client.post("/api/login/customer", json={"email": email, "password": password})
    assert response.status_code == 401
    assert response.json()["detail"] == "Wrong email or password."


def test_customer_login_without_a_password_field_is_rejected(client):
    response = client.post("/api/login/customer", json={"email": "harvey@example.com"})
    assert response.status_code == 422  # FastAPI checked the request shape for us


# ---------- Tokens ----------
def test_me_returns_the_user_inside_the_token(client, customer22_headers):
    response = client.get("/api/me", headers=customer22_headers)
    assert response.status_code == 200
    assert response.json() == {"role": "customer", "customerId": 22, "name": "Harvey"}


def test_me_without_a_token(client):
    assert client.get("/api/me").status_code == 401


def test_me_with_a_garbage_token(client):
    assert client.get("/api/me", headers=auth("not-a-token")).status_code == 401


def test_me_with_an_expired_token(client):
    yesterday = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=1)
    token = jwt.encode({"role": "developer", "exp": yesterday}, JWT_SECRET, algorithm="HS256")
    response = client.get("/api/me", headers=auth(token))
    assert response.status_code == 401
    assert "expired" in response.json()["detail"]


def test_a_customer_cannot_forge_a_developer_token(client):
    # Anyone can write a token that says "developer"; without the server's secret
    # the signature is wrong, so the back end refuses it.
    future = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=1)
    forged = jwt.encode({"role": "developer", "exp": future}, "a-guessed-secret-that-is-long-enough-123", algorithm="HS256")
    assert client.get("/api/me", headers=auth(forged)).status_code == 401

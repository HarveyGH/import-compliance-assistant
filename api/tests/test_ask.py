"""POST /api/ask and GET /api/customers.

The real system (agent.py, MCP, the model) is replaced by a fake ask_as(),
so these tests check only the web rules: who may ask as whom, and who
gets to see the execution trace.
"""

from dataclasses import dataclass

import pytest

from api import db, live


@dataclass
class FakeReply:
    text: str
    label: str = "Assistant"
    trace: dict | None = None


@pytest.fixture
def asked(monkeypatch):
    """Replace the real system. Returns the list of (customer_id, question) it was asked."""
    calls = []

    async def fake_ask_as(customer_id, question):
        calls.append((customer_id, question))
        if customer_id == 404:
            raise live.CustomerNotFound(customer_id)
        if customer_id == 503:
            raise live.SystemUnavailable("connection refused")
        return FakeReply(
            text=f"answer for {customer_id}",
            label="Assistant (LLM error: boom)",
            trace={"question": question, "customer_id": customer_id, "tool_calls": [{"name": "get_customer_orders"}]},
        )

    monkeypatch.setattr(live, "ask_as", fake_ask_as)
    return calls


# ---------- who may ask ----------
def test_ask_needs_a_login(client, asked):
    assert client.post("/api/ask", json={"question": "my orders"}).status_code == 401
    assert asked == []


def test_an_empty_question_is_rejected(client, customer22_headers, asked):
    response = client.post("/api/ask", json={"question": ""}, headers=customer22_headers)
    assert response.status_code == 422
    assert asked == []


# ---------- customers ----------
def test_a_customer_asks_as_themselves(client, customer22_headers, asked):
    response = client.post("/api/ask", json={"question": " my orders "}, headers=customer22_headers)
    assert response.status_code == 200
    assert asked == [(22, "my orders")]  # trimmed
    assert response.json()["answer"] == "answer for 22"


def test_a_customer_cannot_ask_as_someone_else(client, customer22_headers, asked):
    """The token decides whose data is used, not the request body."""
    client.post("/api/ask", json={"question": "orders", "customerId": 39}, headers=customer22_headers)
    assert asked == [(22, "orders")]


def test_a_customer_gets_no_trace_and_no_error_details(client, customer22_headers, asked):
    body = client.post("/api/ask", json={"question": "orders"}, headers=customer22_headers).json()
    assert body["trace"] is None
    assert body["label"] is None  # "LLM error: boom" stays on the server
    assert body["askedAs"] is None


# ---------- the developer ----------
def test_the_developer_must_choose_a_customer(client, developer_headers, asked):
    response = client.post("/api/ask", json={"question": "orders"}, headers=developer_headers)
    assert response.status_code == 400
    assert asked == []


def test_the_developer_gets_the_trace(client, developer_headers, asked):
    response = client.post("/api/ask", json={"question": "orders", "customerId": 39}, headers=developer_headers)
    body = response.json()
    assert asked == [(39, "orders")]
    assert body["askedAs"] == 39
    assert body["trace"]["tool_calls"] == [{"name": "get_customer_orders"}]
    assert body["label"] == "Assistant (LLM error: boom)"
    assert isinstance(body["seconds"], float)


def test_unknown_customer_is_404(client, developer_headers, asked):
    response = client.post("/api/ask", json={"question": "q", "customerId": 404}, headers=developer_headers)
    assert response.status_code == 404


def test_system_not_running_is_503(client, developer_headers, asked):
    response = client.post("/api/ask", json={"question": "q", "customerId": 503}, headers=developer_headers)
    assert response.status_code == 503
    assert "run_system.bat" in response.json()["detail"]


# ---------- the "ask as" menu ----------
def test_customer_list_is_for_the_developer_only(client, customer22_headers, developer_headers, monkeypatch):
    monkeypatch.setattr(db, "list_customers", lambda: [{"customer_id": 1, "first_name": "Harvey", "last_name": "Chen"}])
    assert client.get("/api/customers").status_code == 401
    assert client.get("/api/customers", headers=customer22_headers).status_code == 403
    response = client.get("/api/customers", headers=developer_headers)
    assert response.json() == [{"customerId": 1, "name": "Harvey Chen"}]


# ---------- live.ask_as itself, with a fake agent module ----------
def test_ask_as_uses_one_session_per_customer_with_their_own_mcp_token(monkeypatch):
    import asyncio
    import types

    started = []

    class FakePool:
        def __init__(self):
            self.sessions = {}

        async def get(self, token, user_info):
            started.append((token, user_info["customer_id"]))
            return self.sessions.setdefault(user_info["customer_id"], object())

    async def fake_ask(session, question):
        return FakeReply(text=question)

    fake_agent = types.SimpleNamespace(SessionPool=FakePool, ask=fake_ask)
    monkeypatch.setattr(live, "_agent", lambda: fake_agent)
    monkeypatch.setattr(live, "_pool", None)
    monkeypatch.setattr(
        db, "find_customer_by_id", lambda cid: {"customer_id": cid, "email": f"c{cid}@x.com", "first_name": "X"} if cid != 7 else None
    )

    reply = asyncio.run(live.ask_as(22, "hello"))
    assert reply.text == "hello"
    token, cid = started[0]
    assert cid == 22
    from auth import verify_token

    assert verify_token(token) == {"customer_id": 22, "email": "c22@x.com"}  # the MCP server will accept it

    with pytest.raises(live.CustomerNotFound):
        asyncio.run(live.ask_as(7, "hello"))


def test_ask_as_reports_a_down_mcp_server(monkeypatch):
    import asyncio
    import types

    class DownPool:
        async def get(self, token, user_info):
            raise ConnectionError("All connection attempts failed")

    monkeypatch.setattr(live, "_agent", lambda: types.SimpleNamespace(SessionPool=DownPool))
    monkeypatch.setattr(live, "_pool", None)
    monkeypatch.setattr(db, "find_customer_by_id", lambda cid: {"customer_id": cid, "email": "e", "first_name": "X"})
    with pytest.raises(live.SystemUnavailable):
        asyncio.run(live.ask_as(1, "q"))

"""
api/live.py
-------------------------------------------------------------------
Live answers: the real question-answering system (agent.py) behind the web.

One SessionPool for the whole back end: each customer gets one Session
(MCP connection with that customer's own MCP token, memory, last tariff),
created on their first question and kept while the back end runs.

agent.py is imported on first use, not when the back end starts, so the
back end (and its tests) start fast and keep working for logins and the
recorded data even if the AI libraries are missing.
"""

import asyncio

from . import db


class CustomerNotFound(Exception):
    """No customer has this id."""


class SystemUnavailable(Exception):
    """The MCP server (or something it needs) is not running."""


_pool = None


def _agent():
    import agent  # the project's agent.py; uvicorn runs from the project root

    return agent


def _get_pool():
    global _pool
    if _pool is None:
        _pool = _agent().SessionPool()
    return _pool


async def ask_as(customer_id: int, question: str, on_token=None):
    """
    Answer one question as this customer and return agent.Reply
    (text, label, trace). Raises CustomerNotFound or SystemUnavailable.
    on_token(text), if given, receives the answer's words while they are written.
    """
    # mysql.connector is blocking; run it in a worker thread so other requests keep moving.
    user_info = await asyncio.to_thread(db.find_customer_by_id, customer_id)
    if user_info is None:
        raise CustomerNotFound(customer_id)

    agent = _agent()
    from auth import generate_token  # the MCP server's own token format (auth.py)

    mcp_token = generate_token(user_info["customer_id"], user_info["email"])
    try:
        session = await _get_pool().get(mcp_token, user_info)
    except Exception as e:  # connection refused, an ExceptionGroup from the MCP client, ...
        raise SystemUnavailable(repr(e)) from e
    # ask() never raises: any error inside a turn comes back as a polite Reply.
    return await agent.ask(session, question, on_token=on_token)


def forget(customer_id: int) -> None:
    """Drop a customer's session (their next question starts a fresh one)."""
    if _pool is not None:
        _pool.drop(customer_id)

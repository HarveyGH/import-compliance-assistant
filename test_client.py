#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
test_client.py
-------------------------------------------------------------------
Sends raw JSON-RPC requests to the MCP server with no AI involved,
to verify both the server protocol and the per-user data isolation.

Start mcp_server.py first, then in another window run:
    python test_client.py

Test coverage:
  1.  Handshake (initialize)             — no user token required
  2.  List tools                         — requires valid user token
  3.  User 1 queries their own order     — should succeed (found: true)
  4.  User 1 queries another user's order — should return found: false
  5.  User 1 queries their order history — no email argument needed
  6.  Request with no user token         — should return HTTP 401
  7.  Request with wrong API key         — should return HTTP 401

IMPORTANT: Update CUSTOMER_ID_1 and CUSTOMER_ID_2 to real IDs that
exist in your database, where the two IDs own different orders.
"""

import settings
import json
import requests
from auth import generate_token

# ---------------------------------------------------------------------------
# Server address
# ---------------------------------------------------------------------------
URL = "http://localhost:8000/mcp"

# ---------------------------------------------------------------------------
# Test identities
# Replace these with actual customer_id values from your database.
# Make sure ORDER_OWNED_BY_USER_1 belongs to CUSTOMER_ID_1, and
# ORDER_OWNED_BY_USER_2 belongs to CUSTOMER_ID_2.
# ---------------------------------------------------------------------------
CUSTOMER_ID_1        = 1
CUSTOMER_ID_2        = 2
ORDER_OWNED_BY_USER_1 = 1     # an order_id that belongs to customer 1
ORDER_OWNED_BY_USER_2 = 2    # an order_id that belongs to customer 2

TOKEN_USER_1 = generate_token(CUSTOMER_ID_1, "sofia.fischer251@yahoo.com")
TOKEN_USER_2 = generate_token(CUSTOMER_ID_2, "sofia.nguyen224@outlook.com")

# Default headers (service key + user 1 token)
BASE_HEADERS = {
    "Content-Type": "application/json",
    "X-API-Key":    settings.MCP_API_KEY,
    "X-User-Token": TOKEN_USER_1,
}


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------
def call(method, params=None, req_id=1, extra_headers=None):
    """Send one JSON-RPC request and pretty-print the response."""
    headers = {**BASE_HEADERS, **(extra_headers or {})}
    payload = {"jsonrpc": "2.0", "id": req_id, "method": method}
    if params is not None:
        payload["params"] = params

    r = requests.post(URL, headers=headers, json=payload)
    print(f"\n{'=' * 60}")
    print(f">>> {method}  (HTTP {r.status_code})")
    if r.text:
        try:
            print(json.dumps(r.json(), ensure_ascii=False, indent=2))
        except Exception:
            print(r.text)
    return r


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------
if __name__ == "__main__":

    # ------------------------------------------------------------------
    # Test 1: Handshake — no user token needed
    # ------------------------------------------------------------------
    print("\n[Test 1] initialize handshake (no user token required)")
    call(
        "initialize",
        {
            "protocolVersion": "2025-06-18",
            "capabilities":    {},
            "clientInfo":      {"name": "test-client", "version": "1.0"},
        },
        extra_headers={"X-User-Token": ""},   # omit token to prove bypass works
    )

    # ------------------------------------------------------------------
    # Test 2: List tools — requires valid user token
    # ------------------------------------------------------------------
    print("\n[Test 2] tools/list with valid user token")
    call("tools/list")

    # ------------------------------------------------------------------
    # Test 3: User 1 queries their own order — expect found: true
    # ------------------------------------------------------------------
    print(f"\n[Test 3] User 1 queries their own order {ORDER_OWNED_BY_USER_1} (expect found: true)")
    call(
        "tools/call",
        {"name": "get_order_status", "arguments": {"order_id": ORDER_OWNED_BY_USER_1}},
        extra_headers={"X-User-Token": TOKEN_USER_1},
    )

    # ------------------------------------------------------------------
    # Test 4: User 1 queries an order belonging to User 2 — expect found: false
    # ------------------------------------------------------------------
    print(f"\n[Test 4] User 1 queries User 2's order {ORDER_OWNED_BY_USER_2} (expect found: false)")
    call(
        "tools/call",
        {"name": "get_order_status", "arguments": {"order_id": ORDER_OWNED_BY_USER_2}},
        extra_headers={"X-User-Token": TOKEN_USER_1},   # still sending user 1 token
    )

    # ------------------------------------------------------------------
    # Test 5: User 1 lists their own order history — no email argument
    # ------------------------------------------------------------------
    print("\n[Test 5] User 1 lists their order history (no email argument needed)")
    call(
        "tools/call",
        {"name": "get_customer_orders", "arguments": {}},
        extra_headers={"X-User-Token": TOKEN_USER_1},
    )

    # ------------------------------------------------------------------
    # Test 6: Request with no user token — expect HTTP 401
    # ------------------------------------------------------------------
    print("\n[Test 6] tools/list with no X-User-Token (expect HTTP 401)")
    no_token_headers = {
        "Content-Type": "application/json",
        "X-API-Key":    settings.MCP_API_KEY,
        # X-User-Token intentionally omitted
    }
    r = requests.post(
        URL,
        headers=no_token_headers,
        json={"jsonrpc": "2.0", "id": 9, "method": "tools/list"},
    )
    print(f"HTTP {r.status_code}  (expected 401)")
    print(r.text)

    # ------------------------------------------------------------------
    # Test 7: Wrong API key — expect HTTP 401
    # ------------------------------------------------------------------
    print("\n[Test 7] ping with wrong X-API-Key (expect HTTP 401)")
    bad = requests.post(
        URL,
        headers={
            "Content-Type": "application/json",
            "X-API-Key":    "wrong-key",
            "X-User-Token": TOKEN_USER_1,
        },
        json={"jsonrpc": "2.0", "id": 10, "method": "ping"},
    )
    print(f"HTTP {bad.status_code}  (expected 401)")
    print(bad.text)

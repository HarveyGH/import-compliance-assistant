#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
test_tariff.py
-------------------------------------------------------------------
Directly calls the tariff tools on the MCP server, WITHOUT any AI.
This isolates whether the tools themselves work, separate from
whether Gemma chooses them correctly.

Start mcp_server.py first, then run:
    python test_tariff.py
"""

import settings
import json
import requests
from auth import generate_token

URL = "http://localhost:8000/mcp"

# Any valid user token works; tariff data is public and not user-scoped.
TOKEN = generate_token(customer_id=1, email="sofia.fischer251@yahoo.com")

HEADERS = {
    "Content-Type": "application/json",
    "X-API-Key":    settings.MCP_API_KEY,
    "X-User-Token": TOKEN,
}


def call(name, arguments, req_id=1):
    payload = {
        "jsonrpc": "2.0",
        "id": req_id,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    }
    r = requests.post(URL, headers=HEADERS, json=payload, timeout=30)
    print(f"\n{'=' * 64}")
    print(f">>> tools/call  name={name}  args={arguments}  (HTTP {r.status_code})")
    print("=" * 64)
    try:
        data = r.json()
        # The tool result is JSON-encoded text inside content[0].text
        result = data.get("result", {})
        content = result.get("content", [])
        if content and content[0].get("text"):
            inner = json.loads(content[0]["text"])
            print(json.dumps(inner, ensure_ascii=False, indent=2))
        else:
            print(json.dumps(data, ensure_ascii=False, indent=2))
    except Exception as e:
        print("Parse error:", e)
        print(r.text[:1000])


if __name__ == "__main__":
    # Test A: tariff lookup by keyword
    call("get_tariff_rate", {"keyword": "lithium battery"})

    # Test B: tariff lookup by HTS number
    call("get_tariff_rate", {"hts_number": "8507"})

    # Test C: landed cost calculation (pure arithmetic)
    call("calculate_landed_cost", {
        "product_value_usd": 2000,
        "duty_rate_pct": 3.4,
        "shipping_usd": 100,
    })

    print(f"\n{'=' * 64}")
    print("If all three returned sensible JSON, the TOOLS are fine and")
    print("the problem is purely Gemma's tool-selection. We then fix it")
    print("on the model side (see chat).")
    print("=" * 64)

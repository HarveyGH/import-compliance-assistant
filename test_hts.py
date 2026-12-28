#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
test_hts.py
-------------------------------------------------------------------
Standalone connectivity test for the USITC Harmonized Tariff Schedule
(HTS) REST API. No AI, no MCP server, no database — just a direct check
that your machine can reach the government endpoint and see what the
response actually looks like.

Run:
    python test_hts.py

What to look for:
  - Each test should print "HTTP 200".
  - The JSON structure printed for the first item tells us the real
    field names (htsno, description, general, special, other, ...),
    which we use to map fields in mcp_server.py.

If you see timeouts or non-200 status, the USITC site may be slow or
temporarily down (it is a government endpoint with no uptime guarantee).
Try again later, or increase TIMEOUT below.
"""

import json
import requests

# USITC is a US government site; a normal browser User-Agent avoids
# some basic request filtering.
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
}

BASE = "https://hts.usitc.gov/reststop"
TIMEOUT = 20  # seconds; increase if the endpoint is slow from your network


def show(title, resp):
    """Print status and a preview of the JSON response."""
    print("\n" + "=" * 64)
    print(title)
    print("=" * 64)
    print("HTTP", resp.status_code, "| Content-Type:", resp.headers.get("Content-Type"))

    if resp.status_code != 200:
        print("Body preview:", repr(resp.text[:300]))
        return

    try:
        data = resp.json()
    except Exception as e:
        print("Could not parse JSON:", e)
        print("Body preview:", repr(resp.text[:300]))
        return

    # The search endpoint may return a list, or a dict with a 'results' key.
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        items = data.get("results", [])
        print("Top-level dict keys:", list(data.keys()))
    else:
        items = []

    print("Number of items:", len(items))
    if items:
        print("First item field names:", list(items[0].keys()))
        print("\nFirst item (full):")
        print(json.dumps(items[0], ensure_ascii=False, indent=2))


def main():
    # --- Test 1: keyword search ------------------------------------
    try:
        r = requests.get(f"{BASE}/search",
                         params={"keyword": "copper"},
                         headers=HEADERS, timeout=TIMEOUT)
        show("TEST 1: keyword search  ->  /search?keyword=copper", r)
    except requests.Timeout:
        print("\nTEST 1 TIMEOUT: USITC did not respond within", TIMEOUT, "s")
    except requests.RequestException as e:
        print("\nTEST 1 NETWORK ERROR:", e)

    # --- Test 2: export a specific HTS heading range ---------------
    try:
        r = requests.get(f"{BASE}/exportList",
                         params={"from": "8507", "to": "8507",
                                 "format": "JSON", "styles": "false"},
                         headers=HEADERS, timeout=TIMEOUT)
        show("TEST 2: export HTS 8507 (batteries)  ->  /exportList", r)
    except requests.Timeout:
        print("\nTEST 2 TIMEOUT: USITC did not respond within", TIMEOUT, "s")
    except requests.RequestException as e:
        print("\nTEST 2 NETWORK ERROR:", e)

    print("\n" + "=" * 64)
    print("Done. If both tests printed HTTP 200 with item data, your")
    print("machine can reach the USITC API and we can wire it into the")
    print("MCP server. Please copy the 'First item (full)' output back")
    print("so the field mapping can be confirmed.")
    print("=" * 64)


if __name__ == "__main__":
    main()

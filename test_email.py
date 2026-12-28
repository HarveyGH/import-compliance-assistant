#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
test_email.py
-------------------------------------------------------------------
Directly tests the email-notification path WITHOUT the AI or the MCP server.
It imports the tool function and calls it for a given customer_id, so you can
confirm SMTP delivery (into your Mailtrap inbox) in isolation.

Requires: MySQL running, and email_config.py present. mcp_server.py does NOT
need to be running.

Run:
    python test_email.py            # defaults to customer_id = 1
    python test_email.py 2          # test another customer
"""

import sys
import json
from mcp_server import tool_send_order_notification, EMAIL_ENABLED

cid = int(sys.argv[1]) if len(sys.argv) > 1 else 1

print(f"EMAIL_ENABLED = {EMAIL_ENABLED}")
print(f"Sending order-summary email for customer_id = {cid} ...")
result = tool_send_order_notification(cid)
print(json.dumps(result, ensure_ascii=False, indent=2))

if result.get("sent"):
    print(f"\nOK -> sent to {result['to']}. "
          "Open your Mailtrap web inbox to view the message.")
else:
    print(f"\nFAILED -> {result.get('error')}")

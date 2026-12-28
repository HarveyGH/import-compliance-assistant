#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
email_config.py
-------------------------------------------------------------------
SMTP credentials for outgoing order-notification emails.

These are Mailtrap EMAIL SANDBOX credentials: mail sent through them lands in
your Mailtrap web inbox only and is NOT delivered to any real mailbox. That
makes them safe for testing. The values themselves live in .env (git-ignored);
see .env.example.
"""

from settings import FROM_ADDR, SMTP_HOST, SMTP_PASS, SMTP_PORT, SMTP_USER  # noqa: F401

if not SMTP_USER or not SMTP_PASS:
    # mcp_server.py catches this and turns the email tool off.
    raise ImportError("SMTP_USER / SMTP_PASS are not set (see .env.example)")

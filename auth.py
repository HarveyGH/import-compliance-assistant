#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
auth.py
-------------------------------------------------------------------
JWT token generation and verification utilities.

Install dependency:
    pip install PyJWT
"""

import jwt
import datetime

import settings

# Change this to a long random string in production
SECRET_KEY     = settings.MCP_JWT_SECRET   # from .env / environment, see settings.py
ALGORITHM      = "HS256"
TOKEN_TTL_HOURS = 8


def generate_token(customer_id: int, email: str) -> str:
    """
    Generate a signed JWT token after successful login.

    Args:
        customer_id: The numeric customer ID from the database.
        email:       The customer's email address.

    Returns:
        A signed JWT string to be sent in the X-User-Token header.
    """
    payload = {
        "customer_id": customer_id,
        "email":       email,
        "exp":         datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=TOKEN_TTL_HOURS),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def verify_token(token: str) -> dict:
    """
    Verify and decode a JWT token.

    Args:
        token: The raw JWT string from the X-User-Token request header.

    Returns:
        A dict {"customer_id": int, "email": str} on success.

    Raises:
        ValueError: If the token is expired or otherwise invalid.
    """
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return {
            "customer_id": payload["customer_id"],
            "email":       payload["email"],
        }
    except jwt.ExpiredSignatureError:
        raise ValueError("Token has expired. Please log in again.")
    except jwt.InvalidTokenError as e:
        raise ValueError(f"Invalid token: {e}")

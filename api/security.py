"""
api/security.py
-------------------------------------------------------------------
Web login tokens (JWT) that carry the user's role.

Separate from auth.py on purpose: auth.py makes the tokens the MCP
server expects (customer id + email, no role) and stays unchanged.
"""

import datetime
from typing import Literal

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from .config import JWT_SECRET, TOKEN_TTL_HOURS

ALGORITHM = "HS256"


class User(BaseModel):
    """Who is logged in. Field names match the front end's User type."""

    role: Literal["customer", "developer"]
    customerId: int | None = None  # only for customers
    name: str | None = None


def create_token(user: User) -> str:
    """Sign a token holding the user and an expiry time."""
    payload = {
        **user.model_dump(),
        "exp": datetime.datetime.now(datetime.timezone.utc)
        + datetime.timedelta(hours=TOKEN_TTL_HOURS),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=ALGORITHM)


# Reads the "Authorization: Bearer <token>" header. auto_error=False lets us
# answer a missing header with our own 401 message.
bearer = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> User:
    """
    FastAPI dependency: put `user: User = Depends(get_current_user)` in an
    endpoint and it only runs for a valid token. Otherwise the caller gets 401.
    """
    if credentials is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not logged in.")
    try:
        payload = jwt.decode(credentials.credentials, JWT_SECRET, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Login expired. Please log in again.")
    except jwt.InvalidTokenError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid login token.")
    return User(**{key: payload.get(key) for key in User.model_fields})


def require_developer(user: User = Depends(get_current_user)) -> User:
    """
    FastAPI dependency for developer-only endpoints.
    Not logged in -> 401 (from get_current_user). Logged in, but a customer -> 403.
    """
    if user.role != "developer":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This is for the developer only.")
    return user

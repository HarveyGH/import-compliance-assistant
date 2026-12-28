"""
api/passwords.py
-------------------------------------------------------------------
Password hashing with bcrypt.

The database never stores a password, only its bcrypt hash:
  - one-way: the password cannot be worked out from the hash
  - salted: two people with the same password get different hashes
  - slow on purpose: guessing millions of passwords takes far too long
"""

import bcrypt


def hash_password(password: str) -> str:
    """Turn a password into a hash string to store, e.g. '$2b$12$...'."""
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str) -> bool:
    """True if this password produces the stored hash."""
    return bcrypt.checkpw(password.encode(), password_hash.encode())


# Checked when the email is unknown, so a wrong email takes as long as a wrong
# password and the answer time does not reveal which emails exist.
DUMMY_HASH = hash_password("not-a-real-password")

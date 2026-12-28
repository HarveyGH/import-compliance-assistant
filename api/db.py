"""
api/db.py
-------------------------------------------------------------------
The few database queries the web back end needs.

Passwords live in their own table, web_credentials, not in customers:
the question-answering system reads customers but never needs to see
a password hash, and the customers table stays exactly as it was.
"""

import mysql.connector

from .config import MYSQL_CONFIG

CREATE_CREDENTIALS_TABLE = """
CREATE TABLE IF NOT EXISTS web_credentials (
  customer_id    INT UNSIGNED PRIMARY KEY,
  password_hash  VARCHAR(100) NOT NULL,
  updated_at     DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  FOREIGN KEY (customer_id) REFERENCES customers(customer_id) ON DELETE CASCADE
) ENGINE=InnoDB
"""


def _connect():
    return mysql.connector.connect(**MYSQL_CONFIG)


def ensure_credentials_table() -> None:
    """Create web_credentials if it does not exist yet. Safe to run again."""
    conn = _connect()
    try:
        conn.cursor().execute(CREATE_CREDENTIALS_TABLE)
        conn.commit()
    finally:
        conn.close()


def find_customer_by_email(email: str) -> dict | None:
    """Same lookup as login() in agent.py. Returns None if no customer has this email."""
    conn = _connect()
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            "SELECT customer_id, email, first_name FROM customers WHERE email = %s",
            (email,),
        )
        return cursor.fetchone()
    finally:
        conn.close()


def find_customer_by_id(customer_id: int) -> dict | None:
    """The same three fields as find_customer_by_email (what agent.py calls user_info)."""
    conn = _connect()
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            "SELECT customer_id, email, first_name FROM customers WHERE customer_id = %s",
            (customer_id,),
        )
        return cursor.fetchone()
    finally:
        conn.close()


def list_customers() -> list[dict]:
    """Every customer's id and name, for the developer's "ask as" menu. No emails."""
    conn = _connect()
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT customer_id, first_name, last_name FROM customers ORDER BY customer_id")
        return cursor.fetchall()
    finally:
        conn.close()


def find_login(email: str) -> dict | None:
    """
    The customer with this email plus their password hash.
    password_hash is None when the customer has no web password yet.
    Returns None if no customer has this email.
    """
    conn = _connect()
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT c.customer_id, c.first_name, w.password_hash
            FROM customers c
            LEFT JOIN web_credentials w ON w.customer_id = c.customer_id
            WHERE c.email = %s
            """,
            (email,),
        )
        return cursor.fetchone()
    finally:
        conn.close()


def set_password_hash(customer_id: int, password_hash: str) -> None:
    """Save (or replace) one customer's password hash."""
    conn = _connect()
    try:
        conn.cursor().execute(
            """
            INSERT INTO web_credentials (customer_id, password_hash) VALUES (%s, %s)
            ON DUPLICATE KEY UPDATE password_hash = VALUES(password_hash)
            """,
            (customer_id, password_hash),
        )
        conn.commit()
    finally:
        conn.close()

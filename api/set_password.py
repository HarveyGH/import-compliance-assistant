"""
api/set_password.py
-------------------------------------------------------------------
Give a customer a password for the web login.

Run from the project root:
    python -m api.set_password test@gmail.com

It asks for the password twice (nothing is shown while you type)
and stores only its bcrypt hash in the web_credentials table.
"""

import getpass
import sys

from . import db
from .passwords import hash_password

MIN_LENGTH = 8


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("Usage: python -m api.set_password <customer email>")
    email = sys.argv[1].strip()

    db.ensure_credentials_table()
    customer = db.find_customer_by_email(email)
    if customer is None:
        sys.exit(f"No customer with the email {email}.")

    password = getpass.getpass(f"New password for {customer['first_name']} ({email}): ")
    if len(password) < MIN_LENGTH:
        sys.exit(f"Too short: use at least {MIN_LENGTH} characters.")
    if getpass.getpass("Type it again: ") != password:
        sys.exit("The two passwords are different. Nothing was saved.")

    db.set_password_hash(customer["customer_id"], hash_password(password))
    print(f"Saved. Customer {customer['customer_id']} can now log in on the web with this password.")


if __name__ == "__main__":
    main()

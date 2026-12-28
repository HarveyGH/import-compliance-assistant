"""
api/evaldata.py
-------------------------------------------------------------------
The evaluation data, and the rules for who may see which part of it.

The file api/data/eval.json is written by benchmark/deepeval/export_web_data.py.
It is read again on every request (it is small), so a new export shows up
without restarting the back end.
"""

import json
import os

from .security import User

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EVAL_JSON = os.environ.get("EVAL_JSON", os.path.join(ROOT, "api", "data", "eval.json"))

# Question types tied to one customer's own data. Every other type is about
# the public documents, so every customer may see those.
CUSTOMER_TYPES = {"cross_source", "isolation", "self"}


def load() -> dict:
    """The whole file. Raises FileNotFoundError if it has not been exported yet."""
    with open(EVAL_JSON, encoding="utf-8") as f:
        return json.load(f)


def visible_cases(cases: list[dict], user: User) -> list[dict]:
    """The developer sees every question; a customer, the document questions plus their own."""
    if user.role == "developer":
        return cases
    return [
        c for c in cases
        if c["type"] not in CUSTOMER_TYPES or c["customerId"] == user.customerId
    ]


def for_customer(case: dict) -> dict:
    """
    A copy of one question with everything a customer should not get emptied out:
    the execution trace, the expected answer and the judge's scores.
    The shape stays the same, so the front end can read it as usual.
    """
    return {
        **case,
        "expected": "",
        "refusedByCode": None,
        "usedReact": False,
        "toolsCalled": [],
        "retrieved": [],
        "evidence": {"found": 0, "total": 0},
        "correctness": None,
        "faithfulness": None,
    }

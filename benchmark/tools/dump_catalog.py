#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
dump_catalog.py -- export the facts needed to write gold answers for the
cross-source (type 4) questions, straight from MySQL.

Gold answers for "which of the products I bought ..." must NOT come from the
graph: the graph is what is being evaluated. They come from the order tables
(who bought what) joined with rules taken from the documents by hand.

Writes benchmark/data/catalog_products.json and customer_purchases.json.
Run with the main environment's python.
"""

import json
import pathlib
import mysql.connector

HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE.parent / "data"
# settings.py in the project root holds the MySQL settings (.env / environment).
import pathlib as _pathlib  # noqa: E402
import sys as _sys  # noqa: E402
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[2]))
import settings  # noqa: E402

CFG = settings.MYSQL_CONFIG


def fetch(sql):
    c = mysql.connector.connect(**CFG)
    cur = c.cursor(dictionary=True)
    cur.execute(sql)
    rows = cur.fetchall()
    cur.close()
    c.close()
    return rows


def main():
    OUT.mkdir(exist_ok=True)
    products = fetch("""
        SELECT product_id, name, category, sub_category, brand, is_digital
        FROM products ORDER BY product_id""")
    purchases = fetch("""
        SELECT o.customer_id, oi.product_id, COUNT(*) AS times
        FROM orders o JOIN order_items oi ON oi.order_id = o.order_id
        GROUP BY o.customer_id, oi.product_id
        ORDER BY o.customer_id, oi.product_id""")
    customers = fetch("SELECT customer_id, email, first_name FROM customers")

    by_cust = {}
    for r in purchases:
        by_cust.setdefault(str(r["customer_id"]), []).append(r["product_id"])

    (OUT / "catalog_products.json").write_text(
        json.dumps(products, ensure_ascii=False, indent=1, default=str),
        encoding="utf-8")
    (OUT / "customer_purchases.json").write_text(
        json.dumps({"purchases": by_cust,
                    "customers": {str(c["customer_id"]): c["email"]
                                  for c in customers}},
                   ensure_ascii=False, default=str),
        encoding="utf-8")
    print(f"products {len(products)}, customers with orders {len(by_cust)}")


if __name__ == "__main__":
    main()

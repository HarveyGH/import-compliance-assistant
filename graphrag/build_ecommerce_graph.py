#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_ecommerce_graph.py
-------------------------------------------------------------------
Import the MySQL e-commerce data into the same Neo4j instance that holds the
document graph.

WHY THIS NEEDS NO MODEL. Extracting a graph from prose needs an LLM because
the relationships are implicit in the sentences. Here they are already
explicit -- the foreign keys ARE the edges:

    order_items.order_id   -> orders.order_id
    order_items.product_id -> products.product_id
    orders.customer_id     -> customers.customer_id

So this is a straight SQL -> Cypher load: no Gemini call, no quota, no
extraction error to review. It is also the part of the graph that makes
cross-source multi-hop questions possible, which is the thing a knowledge
graph can do that neither SQL nor vector search does comfortably.

LABEL CHOICE. Catalog rows are loaded as :CatalogProduct, NOT :Product. The
document graph already uses :Product for generic goods named in policy text
("Lithium Battery", "Glove"). A SKU and a customs category are different
kinds of thing; merging them would silently mix a catalogue with a taxonomy.
Linking the two is a separate, deliberate step (see --link-hts guidance in
the README) so the join stays visible rather than accidental.

Usage:
    python build_ecommerce_graph.py --dry-run     # count only, write nothing
    python build_ecommerce_graph.py               # load (idempotent, MERGE)
    python build_ecommerce_graph.py --reset       # drop e-commerce nodes first
"""

import sys
import argparse

import mysql.connector

import conn
from langchain_neo4j import Neo4jGraph

# settings.py in the project root holds the MySQL settings (.env / environment).
import pathlib as _pathlib  # noqa: E402
import sys as _sys  # noqa: E402
_sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import settings  # noqa: E402

MYSQL_CFG = settings.MYSQL_CONFIG

BATCH = 500


def fetch(sql):
    c = mysql.connector.connect(**MYSQL_CFG)
    cur = c.cursor(dictionary=True)
    cur.execute(sql)
    rows = cur.fetchall()
    cur.close()
    c.close()
    return rows


def run_batched(graph, cypher, rows, label):
    """UNWIND a list of dicts in batches -- one round trip per 500 rows
    instead of per row, which turns minutes into seconds over Aura."""
    for i in range(0, len(rows), BATCH):
        chunk = rows[i:i + BATCH]
        graph.query(cypher, {"rows": chunk})
        print(f"    {label}: {min(i + BATCH, len(rows))}/{len(rows)}", end="\r")
    print(f"    {label}: {len(rows)}/{len(rows)}      ")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true",
                    help="delete existing e-commerce nodes first "
                         "(leaves the document graph untouched)")
    ap.add_argument("--dry-run", action="store_true",
                    help="report what would be loaded, write nothing")
    args = ap.parse_args()

    conn.load_env()
    graph = Neo4jGraph(**conn.neo4j_kwargs())

    print("=== 读取 MySQL ===")
    customers = fetch("""
        SELECT customer_id, first_name, last_name, email,
               country_code, country_name, city, is_active,
               CAST(lifetime_value AS CHAR) AS lifetime_value
        FROM customers
    """)
    products = fetch("""
        SELECT product_id, sku, name, category, sub_category, brand,
               CAST(base_price_usd AS CHAR) AS base_price_usd,
               CAST(weight_kg AS CHAR) AS weight_kg, is_digital
        FROM products
    """)
    orders = fetch("""
        SELECT order_id, customer_id, order_status, currency_code,
               CAST(total_usd AS CHAR) AS total_usd,
               shipping_country, payment_method,
               DATE_FORMAT(created_at, '%Y-%m-%d') AS created_at
        FROM orders
    """)
    items = fetch("""
        SELECT order_id, product_id, quantity,
               CAST(unit_price_usd AS CHAR) AS unit_price_usd,
               CAST(line_total_usd AS CHAR) AS line_total_usd
        FROM order_items
    """)
    print(f"  客户 {len(customers)} / 商品 {len(products)} / "
          f"订单 {len(orders)} / 明细 {len(items)}")

    # country_code -> country_name, so ship-to countries can reuse the Country
    # nodes the document graph already created (e.g. China).
    code2name = {c["country_code"]: c["country_name"] for c in customers
                 if c.get("country_code") and c.get("country_name")}
    for o in orders:
        o["ship_country"] = code2name.get(o["shipping_country"],
                                          o["shipping_country"])
    ship_countries = sorted({o["ship_country"] for o in orders if o["ship_country"]})
    print(f"  收货国家 {len(ship_countries)} 个")

    if args.dry_run:
        print("\n--dry-run：未写入任何内容。")
        print(f"  将创建 {len(customers)} :Customer, {len(products)} "
              f":CatalogProduct, {len(orders)} :Order")
        print(f"  将创建 {len(orders)} PLACED, {len(items)} CONTAINS, "
              f"{len(orders)} SHIPS_TO")
        return

    if args.reset:
        # Scoped on purpose: the document graph (:Product/:HTSCode/:Regulation
        # /:Requirement/:Document) must survive, it cost Gemini calls to build.
        for label in ("Customer", "Order", "CatalogProduct"):
            graph.query(f"MATCH (n:{label}) DETACH DELETE n")
        print("\n已清除既有电商节点（文档图未动）。")

    print("\n=== 建约束（同时提供索引，MERGE 会快很多）===")
    for stmt in [
        "CREATE CONSTRAINT customer_id IF NOT EXISTS "
        "FOR (c:Customer) REQUIRE c.id IS UNIQUE",
        "CREATE CONSTRAINT order_id IF NOT EXISTS "
        "FOR (o:Order) REQUIRE o.id IS UNIQUE",
        "CREATE CONSTRAINT catalog_product_id IF NOT EXISTS "
        "FOR (p:CatalogProduct) REQUIRE p.id IS UNIQUE",
    ]:
        graph.query(stmt)
    print("  完成")

    print("\n=== 写入节点 ===")
    run_batched(graph, """
        UNWIND $rows AS r
        MERGE (c:Customer {id: r.customer_id})
        SET c.email = r.email, c.name = r.first_name + ' ' + r.last_name,
            c.country = r.country_name, c.city = r.city,
            c.lifetime_value = toFloat(r.lifetime_value)
    """, customers, "Customer")

    run_batched(graph, """
        UNWIND $rows AS r
        MERGE (p:CatalogProduct {id: r.product_id})
        SET p.sku = r.sku, p.name = r.name, p.category = r.category,
            p.sub_category = r.sub_category, p.brand = r.brand,
            p.price_usd = toFloat(r.base_price_usd),
            p.weight_kg = toFloat(r.weight_kg),
            p.is_digital = (r.is_digital = 1)
    """, products, "CatalogProduct")

    run_batched(graph, """
        UNWIND $rows AS r
        MERGE (o:Order {id: r.order_id})
        SET o.status = r.order_status, o.total_usd = toFloat(r.total_usd),
            o.currency = r.currency_code, o.payment_method = r.payment_method,
            o.created_at = r.created_at
    """, orders, "Order")

    print("\n=== 写入关系 ===")
    run_batched(graph, """
        UNWIND $rows AS r
        MATCH (c:Customer {id: r.customer_id}), (o:Order {id: r.order_id})
        MERGE (c)-[:PLACED]->(o)
    """, orders, "PLACED")

    run_batched(graph, """
        UNWIND $rows AS r
        MATCH (o:Order {id: r.order_id}), (p:CatalogProduct {id: r.product_id})
        MERGE (o)-[ci:CONTAINS]->(p)
        SET ci.quantity = r.quantity,
            ci.unit_price_usd = toFloat(r.unit_price_usd),
            ci.line_total_usd = toFloat(r.line_total_usd)
    """, items, "CONTAINS")

    # Reuses the Country nodes the document graph already has where the names
    # match. Note this is the SHIP-TO country, not the country of origin --
    # Section 301 is about origin, so the two must not be conflated.
    run_batched(graph, """
        UNWIND $rows AS r
        MATCH (o:Order {id: r.order_id})
        MERGE (n:Country {id: r.ship_country})
        MERGE (o)-[:SHIPS_TO]->(n)
    """, [o for o in orders if o.get("ship_country")], "SHIPS_TO")

    print("\n=== 图现状 ===")
    for row in graph.query(
            "MATCH (n) UNWIND labels(n) AS l "
            "RETURN l AS label, count(*) AS n ORDER BY n DESC"):
        print(f"  {row['n']:6}  :{row['label']}")
    for row in graph.query(
            "MATCH ()-[r]->() RETURN type(r) AS rel, count(*) AS n "
            "ORDER BY n DESC"):
        print(f"  {row['n']:6}  -[:{row['rel']}]->")

    print("\n下一步：CatalogProduct 与文档图的 HTSCode 之间还没有连接，")
    print("跨数据源的多跳（订单 → 商品 → HTS → 法规）要等这条边建好。")


if __name__ == "__main__":
    main()

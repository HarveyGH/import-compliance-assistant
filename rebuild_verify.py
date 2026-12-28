#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
rebuild_verify.py
-------------------------------------------------------------------
After the 2026-10-24 rebuild: compare the new graph with the numbers measured
on the old (deleted) one, as recorded in 项目交接_v12.md sections 6-7.

The old numbers are kept as-is. LLM extraction is not deterministic, so
differences are expected; this script reports them rather than asserting.

Run with the MAIN environment's python (the one that runs agent.py).
"""

import os
import sys
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import graph_search as g  # noqa: E402  (loads graphrag/.env, sets TLS bundle)

OLD = {
    "nodes": 1765, "relationships": 4969, "htscode": 41, "document": 12,
    "coverage": {1: 3, 3: 10, 7: 9, 12: 7},
}

QUERIES = {
    "nodes": "MATCH (n) RETURN count(n) AS c",
    "relationships": "MATCH ()-[r]->() RETURN count(r) AS c",
    "htscode": "MATCH (n:Htscode) RETURN count(n) AS c",
    "document": "MATCH (n:Document) RETURN count(n) AS c",
}


def main():
    from neo4j import GraphDatabase
    drv = GraphDatabase.driver(
        os.getenv("NEO4J_URI"),
        auth=(os.getenv("NEO4J_USERNAME"), os.getenv("NEO4J_PASSWORD")))
    dbname = os.getenv("NEO4J_DATABASE", "neo4j")
    print(f"connected to {os.getenv('NEO4J_URI')}\n")

    print(f"{'metric':16}{'old':>8}{'new':>8}")
    with drv:
        for k, cy in QUERIES.items():
            new = drv.execute_query(cy, database_=dbname)[0][0]["c"]
            print(f"{k:16}{OLD[k]:>8}{new:>8}")
        dup = drv.execute_query(
            "MATCH (n:__Entity__) WITH n.id AS id, count(*) AS c WHERE c > 1 "
            "RETURN count(*) AS c", database_=dbname)[0][0]["c"]
        print(f"{'duplicate ids':16}{0:>8}{dup:>8}")

    print("\nmy_regulated_products rows per customer (cross-source join):")
    for cid, old in OLD["coverage"].items():
        try:
            new = g.search("my_regulated_products", cid)["count"]
        except Exception as e:
            new = f"ERR {e}"
        print(f"  customer {cid:<4} old {old:>3}   new {new}")


if __name__ == "__main__":
    main()

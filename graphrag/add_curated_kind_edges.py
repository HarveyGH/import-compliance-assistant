#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
add_curated_kind_edges.py
-------------------------------------------------------------------
Add a handful of hand-checked (:Product)-[:PART_OF]->(:Product) edges that
the LLM extraction never wrote, so rules attached to a general kind reach the
specific kinds that HTS chapters actually point at.

WHY (benchmark/ evaluation, 2026-11-10).

The extractor put the FDA cosmetics rules (MoCRA, Facility Registration,
Product Listing) on a kind called 'Cosmetic', and the fibre-content labelling
requirement on 'Textile Product'. Neither kind is CLASSIFIED_AS any HTS code,
and nothing points at them. The chapter-level kinds the catalogue reaches --
'Hair Preparation' (3305), 'Knitted Garment' (61), 'Home Textile' (63) --
have no path to those rules at all. So "which of my products need FDA
facility registration" could not be answered by any template: the fact and
the product are both in the graph, the link between them is not.

WHAT THIS DOES -- AND DOES NOT -- CLAIM.

Each edge states a category membership that holds by definition, not a fact
about a particular product:
    hair preparations and make-up preparations are cosmetics
    knitted garments, woven garments and home textiles are textile products
It does not say any catalogue product is subject to anything. The template
still reports how each rule reached a product (level=matched /
chapter_guess / chapter_general), and these edges only extend the kind
hierarchy that PART_OF already models (Lithium-Ion Battery PART_OF Lithium
Battery).

Same convention as link_products_to_hts.py: every edge records how it was
made, so a query -- or a reviewer -- can tell it from an extracted one:
    [:PART_OF {method:'curated', source:'add_curated_kind_edges.py',
               added:'2026-11-10', reason:'...'}]

SAFETY.
  - Nodes are MATCHed, never created. A missing or ambiguous node aborts
    the whole run before anything is written.
  - An edge that already exists is left untouched (not re-tagged), so
    --undo can only ever remove edges this script created.
  - Take a backup first: python graphrag/graph_backup.py export

Usage (project root, either environment -- neo4j driver only):
    python graphrag/add_curated_kind_edges.py --dry-run
    python graphrag/add_curated_kind_edges.py
    python graphrag/add_curated_kind_edges.py --undo
Afterwards rebuild the catalog so generated Cypher sees the new counts:
    python graphrag/build_catalog.py
"""

import os
import sys
import argparse
import pathlib

import certifi
from dotenv import load_dotenv

os.environ.setdefault("SSL_CERT_FILE", certifi.where())
from neo4j import GraphDatabase  # noqa: E402

HERE = pathlib.Path(__file__).resolve().parent
load_dotenv(HERE / ".env")

SOURCE = "add_curated_kind_edges.py"
ADDED = "2026-11-10"

# (child kind, parent kind, why the membership holds)
EDGES = [
    ("Hair Preparation", "Cosmetic",
     "hair preparations (shampoo, conditioner) are cosmetics under the FD&C Act"),
    ("Beauty Or Make-Up Preparation", "Cosmetic",
     "beauty and make-up preparations, incl. skin care, are cosmetics under the FD&C Act"),
    ("Knitted Garment", "Textile Product",
     "knitted apparel is a textile fiber product"),
    ("Woven Garment", "Textile Product",
     "woven apparel is a textile fiber product"),
    ("Home Textile", "Textile Product",
     "household textile articles (blankets, linens) are textile fiber products"),
]


def run(session, cypher, **params):
    return [r.data() for r in session.run(cypher, **params)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--undo", action="store_true",
                    help="remove only the edges this script created")
    args = ap.parse_args()

    drv = GraphDatabase.driver(
        os.getenv("NEO4J_URI"),
        auth=(os.getenv("NEO4J_USERNAME"), os.getenv("NEO4J_PASSWORD")))
    db = os.getenv("NEO4J_DATABASE", "neo4j")

    with drv, drv.session(database=db) as s:
        if args.undo:
            plan = run(s, """
                MATCH (a:Product)-[r:PART_OF {method:'curated', source:$src}]->(b:Product)
                RETURN a.id AS child, b.id AS parent
            """, src=SOURCE)
            print(f"=== undo: {len(plan)} 条由本脚本创建的边 ===")
            for r in plan:
                print(f"    {r['child']}  -PART_OF->  {r['parent']}")
            if args.dry_run or not plan:
                print("未删除。" if args.dry_run else "无需删除。")
                return 0
            n = run(s, """
                MATCH (:Product)-[r:PART_OF {method:'curated', source:$src}]->(:Product)
                DELETE r RETURN count(*) AS n
            """, src=SOURCE)[0]["n"]
            print(f"已删除 {n} 条。记得重跑 build_catalog.py。")
            return 0

        # 1. every node must exist exactly once, as :Product
        names = sorted({x for c, p, _ in EDGES for x in (c, p)})
        found = {r["id"]: r["n"] for r in run(s, """
            UNWIND $names AS name
            OPTIONAL MATCH (k:Product {id: name})
            RETURN name AS id, count(k) AS n
        """, names=names)}
        bad = {k: v for k, v in found.items() if v != 1}
        if bad:
            print("中止：以下品类节点不存在或不唯一，未写入任何内容：")
            for k, v in bad.items():
                print(f"    {k!r}: {v} 个")
            return 1

        # 2. split into new vs already present
        plan, present = [], []
        for child, parent, reason in EDGES:
            exists = run(s, """
                MATCH (:Product {id:$c})-[r:PART_OF]->(:Product {id:$p})
                RETURN count(r) AS n
            """, c=child, p=parent)[0]["n"]
            (present if exists else plan).append((child, parent, reason))

        print(f"=== 计划：新增 {len(plan)} 条 / 已存在跳过 {len(present)} 条 ===")
        for c, p, why in plan:
            print(f"    + {c}  -PART_OF->  {p}    ({why})")
        for c, p, _ in present:
            print(f"    = {c}  -PART_OF->  {p}    （已存在，不改动）")
        if args.dry_run:
            print("\n--dry-run：未写入。")
            return 0
        if not plan:
            print("\n无需写入。")
            return 0

        # 3. write; CREATE (not MERGE) because absence was just checked, and
        #    MERGE would re-tag an edge that appeared in between.
        for c, p, why in plan:
            run(s, """
                MATCH (a:Product {id:$c}), (b:Product {id:$p})
                CREATE (a)-[:PART_OF {method:'curated', source:$src,
                                      added:$added, reason:$why}]->(b)
            """, c=c, p=p, src=SOURCE, added=ADDED, why=why)
        total = run(s, """
            MATCH (:Product)-[r:PART_OF {method:'curated', source:$src}]->(:Product)
            RETURN count(r) AS n
        """, src=SOURCE)[0]["n"]
        print(f"\n已写入 {len(plan)} 条；图中由本脚本创建的边共 {total} 条。")
        print("下一步：python graphrag/build_catalog.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())

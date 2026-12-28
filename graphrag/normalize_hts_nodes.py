#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
normalize_hts_nodes.py
-------------------------------------------------------------------
Deterministic clean-up of :Htscode nodes after an extraction run. Zero model
calls -- everything here is a rule, not a judgement.

WHY THIS SCRIPT EXISTS.

Two writers create :Htscode nodes and they do not agree on a merge key:

  - link_products_to_hts.py uses  MERGE (h:Htscode {id: ...})
  - langchain's add_graph_documents merges on  (:__Entity__ {id: ...})

So an extraction that runs AFTER a link run cannot see the chapter nodes the
link run made, and silently creates a second node with the same id. Observed
2026-09-06: chapters 61-65 each existed twice, and because
link_products_to_hts.py then did MATCH (h:Htscode {id:...}) -- which matches
both -- every edge was duplicated onto both copies. The graph still traversed,
so nothing failed loudly. That is exactly why this needs a script and not a
one-off fix: the failure mode is silent and it comes back on every rebuild.

The extractor also names the same thing several ways across documents, and
which way depends on the model:

    textiles_apparel_zh.md   ->  "6110"          bare, matches CODE_TO_CHAPTER
    computers_peripherals    ->  "8471", "Chapter 84"
    toys_sporting_goods      ->  "Heading 9503", "Chapter 95"
    footwear_headgear_en.md  ->  "6404", "Chapter 64"

Only the bare form matches link_products_to_hts.py's CODE_TO_CHAPTER, so
"Heading 9503" never gets attached to chapter 95 and the products in that
chapter stay unreachable. Normalising the label is safe and mechanical;
asking the model to be consistent is neither.

ORDER MATTERS: MERGE FIRST, RENAME SECOND.

The first version renamed "Chapter 64" -> "64" and then merged the duplicates.
That fails: there is a uniqueness constraint on (:__Entity__ {id}), so the
rename itself collides with the node already holding the canonical id, before
any merge can happen --

    Neo.ClientError.Schema.ConstraintValidationFailed:
    Node(1623) already exists with label `__Entity__` and property `id` = '64'

So duplicates are merged first, keyed on the id each node WOULD have after
normalisation, and only the survivor is renamed -- by which point it is the
only node holding that id and the constraint is satisfied. Where a node
already carries the canonical id it is merged first, so the survivor keeps
that id and no rename is needed at all.

Run this AFTER build_graph.py and BEFORE link_products_to_hts.py.

Usage:
    python graphrag/normalize_hts_nodes.py --dry-run
    python graphrag/normalize_hts_nodes.py

Runs in EITHER environment: it needs the neo4j driver only, no langchain.
"""

import os
import re
import sys
import argparse

import certifi
from dotenv import load_dotenv
from neo4j import GraphDatabase

os.environ.setdefault("SSL_CERT_FILE", certifi.where())
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

# "Chapter 95" -> "95", "Heading 9503" -> "9503", "heading 8471.60" -> "8471.60".
# Deliberately strict: the remainder must look like an HTS chapter, heading or
# subheading. Anything else keeps its name -- a wrong rename is worse than an
# inconsistent one, because it silently merges two different concepts.
PREFIXED = re.compile(r"^\s*(?:chapter|heading|subheading|hts(?:us)?(?:\s+code)?)"
                      r"\s+(\d{2,4}(?:\.\d{2}){0,2})\s*$", re.IGNORECASE)


def connect():
    uri = os.getenv("NEO4J_URI")
    if not uri:
        sys.exit("NEO4J_URI not set (graphrag/.env missing?)")
    return GraphDatabase.driver(
        uri, auth=(os.getenv("NEO4J_USERNAME"), os.getenv("NEO4J_PASSWORD")))


def canonical(value):
    m = PREFIXED.match(str(value))
    return m.group(1) if m else str(value)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    drv = connect()
    db = os.getenv("NEO4J_DATABASE", "neo4j")

    with drv.session(database=db) as s:
        rows = s.run("""MATCH (h:Htscode)
                        RETURN elementId(h) AS eid, h.id AS id, h.level AS level,
                               h.description AS description""").data()

        # Group by the id each node WOULD have after normalisation, so a
        # prefixed node and its bare twin land in the same group.
        groups = {}
        for r in rows:
            groups.setdefault(canonical(r["id"]), []).append(r)

        dupes = {k: v for k, v in groups.items() if len(v) > 1}
        renames = [(k, v[0]) for k, v in groups.items()
                   if len(v) == 1 and str(v[0]["id"]) != k]

        print("=== 1. 归一后会重复的 id（先合并）===")
        if not dupes:
            print("  无重复")
        for k, v in sorted(dupes.items()):
            print(f"  {k}: {len(v)} 个节点  {[str(n['id']) for n in v]}")

        print()
        print("=== 2. 需要改名的孤立节点（合并之后处理）===")
        if not renames:
            print("  无需改名")
        for k, n in sorted(renames):
            print(f"  {str(n['id'])!r} -> {k!r}")

        if args.dry_run:
            print()
            print("--dry-run：未写入。")
            return

        print()
        print("=== 3. 写入 ===")
        merged = 0
        for canon_id, members in sorted(dupes.items()):
            # Keep-first order decides which node survives and whose properties
            # are kept. Prefer a node that ALREADY holds the canonical id --
            # then no rename is needed and the constraint is never at risk.
            # After that prefer one with a description (the code-built chapter
            # node, whose Chinese text the query templates show the user), then
            # level='chapter'. Sorting on a property that is null on half the
            # nodes is not something to leave to a library's collation rules,
            # so this ordering is decided here rather than by apoc.coll.sortNodes.
            ordered = sorted(members, key=lambda n: (
                str(n["id"]) != canon_id,
                n["description"] is None,
                n["level"] != "chapter"))
            row = s.run("""
                UNWIND $eids AS eid
                MATCH (h) WHERE elementId(h) = eid
                WITH collect(h) AS ns
                CALL apoc.refactor.mergeNodes(ns,
                     {properties: 'discard', mergeRels: true}) YIELD node
                RETURN elementId(node) AS eid, node.id AS id,
                       node.description AS description
            """, eids=[n["eid"] for n in ordered]).single()
            if str(row["id"]) != canon_id:
                s.run("MATCH (h) WHERE elementId(h) = $eid SET h.id = $new",
                      eid=row["eid"], new=canon_id)
            print(f"  合并 {canon_id}（{len(members)} 个）"
                  f"保留 description={row['description']!r}")
            merged += 1
        print(f"  合并 {merged} 组")

        for canon_id, n in sorted(renames):
            s.run("MATCH (h) WHERE elementId(h) = $eid SET h.id = $new",
                  eid=n["eid"], new=canon_id)
        print(f"  改名 {len(renames)} 个节点")

        print()
        print("=== 4. 校验 ===")
        left = s.run("""MATCH (h:Htscode) WITH h.id AS id, count(*) AS n
                        WHERE n > 1 RETURN id, n""").data()
        print("  剩余重复:", left if left else "无")
        bad = s.run("""MATCH (h:Htscode) WHERE h.id =~ '(?i)^(chapter|heading).*'
                       RETURN h.id AS id""").data()
        print("  剩余前缀命名:", [b["id"] for b in bad] if bad else "无")

    drv.close()


if __name__ == "__main__":
    main()

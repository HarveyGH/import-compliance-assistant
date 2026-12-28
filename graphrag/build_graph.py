#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_graph.py
-------------------------------------------------------------------
Steps 3 and 4: extract a knowledge graph from company_docs/ and load it into
Neo4j.

Build-time uses a CLOUD model (Gemini) on purpose. Graph construction is
offline, one-off and quality-critical, and a bad graph poisons every later
query -- the opposite trade-off from query time, which is latency-sensitive
and stays local. The graph itself is the artifact; once built it can be
exported and used with no API key at all.

Usage:
    python build_graph.py --file battery_compliance_zh.md --reset   # step 3
    python build_graph.py --all --reset                             # step 4
    python build_graph.py --file X.md --dry-run                     # no write

ALWAYS run a single file first and look at the result in Neo4j Browser before
extracting everything. Fixing the schema after one document costs minutes;
after four it costs a re-run of all of them.
"""

import os
import sys
import argparse
import pathlib

import conn                          # applies the certifi TLS fix on import
from langchain_neo4j import Neo4jGraph
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.documents import Document

from schema import (ALLOWED_NODES, ALLOWED_RELATIONSHIPS, NODE_PROPERTIES,
                    NORMALISATION_HINT)

DOCS_DIR = pathlib.Path(__file__).resolve().parent.parent / "company_docs"


def load_transformer(llm):
    """Import LLMGraphTransformer from wherever this install keeps it."""
    for module in ("langchain_experimental.graph_transformers",
                   "langchain_neo4j.graph_transformers",
                   "langchain_neo4j"):
        try:
            mod = __import__(module, fromlist=["LLMGraphTransformer"])
            cls = getattr(mod, "LLMGraphTransformer")
        except (ImportError, AttributeError):
            continue
        kwargs = dict(
            llm=llm,
            allowed_nodes=ALLOWED_NODES,
            allowed_relationships=ALLOWED_RELATIONSHIPS,
            node_properties=NODE_PROPERTIES,
        )
        # additional_instructions carries the English-normalisation rule, but
        # the parameter is not present in every version -- degrade rather than
        # fail, and say so, since without it the graph may split by language.
        try:
            return cls(additional_instructions=NORMALISATION_HINT, **kwargs)
        except TypeError:
            print("  ! this LLMGraphTransformer has no additional_instructions "
                  "parameter;\n    entity names will NOT be normalised to "
                  "English at extraction time.\n    Expect 锂电池 and 'lithium "
                  "battery' as separate nodes -- merge them in step 4.")
            return cls(**kwargs)
    sys.exit("LLMGraphTransformer not importable -- run 00_smoke_test.py first.")


def summarise(graph):
    """Print what is actually in the graph, by type."""
    print("\n--- graph contents ---")
    for row in graph.query(
            "MATCH (n) UNWIND labels(n) AS l "
            "RETURN l AS label, count(*) AS n ORDER BY n DESC"):
        print(f"  {row['n']:4}  :{row['label']}")
    for row in graph.query(
            "MATCH ()-[r]->() RETURN type(r) AS rel, count(*) AS n "
            "ORDER BY n DESC"):
        print(f"  {row['n']:4}  -[:{row['rel']}]->")

    # Labels outside the schema mean the constraint did not hold -- worth
    # seeing immediately rather than discovering at query time.
    #
    # Compared case-insensitively: the transformer title-cases labels, so
    # CostComponent is stored as "Costcomponent". That is not a violation,
    # but it IS the spelling every Cypher query has to use, since Neo4j
    # labels are case-sensitive.
    allowed = {s.lower() for s in ALLOWED_NODES} | {"document", "__entity__"}
    labels = [r["label"] for r in graph.query(
        "MATCH (n) UNWIND labels(n) AS l RETURN DISTINCT l AS label")]
    stray = [l for l in labels if l.lower() not in allowed]
    renamed = [l for l in labels
               if l.lower() in allowed and l not in ALLOWED_NODES
               and l not in ("Document", "__Entity__")]
    if renamed:
        print(f"\n  note: stored with different casing than the schema: {renamed}")
    if stray:
        print(f"\n  ! labels outside the schema: {stray}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", help="single filename inside company_docs/")
    ap.add_argument("--all", action="store_true", help="all *.md in company_docs/")
    ap.add_argument("--reset", action="store_true",
                    help="DELETE the whole graph before loading")
    ap.add_argument("--dry-run", action="store_true",
                    help="extract and print, do not write to Neo4j")
    args = ap.parse_args()

    if not args.file and not args.all:
        ap.error("give --file <name.md> or --all")

    conn.load_env()
    paths = (sorted(DOCS_DIR.glob("*.md")) if args.all
             else [DOCS_DIR / args.file])
    for p in paths:
        if not p.exists():
            sys.exit(f"not found: {p}")

    docs = [Document(page_content=p.read_text(encoding="utf-8"),
                     metadata={"source": p.name}) for p in paths]
    print(f"loaded {len(docs)} document(s): {[p.name for p in paths]}")

    # Free-tier quota is PER MODEL PER DAY, and models get retired: as of
    # 2026-09-06 gemini-2.5-flash returns 404 "no longer available to new
    # users". When one model is exhausted (429) or overloaded (503), set
    # GEMINI_MODEL to another -- that is a fresh bucket, not a wait until
    # tomorrow. Verified working that day: 3.8-flash, 3.5-flash,
    # 3.5-flash-lite. List what the key can actually reach with
    # client.models.list() rather than guessing.
    model = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
    llm = ChatGoogleGenerativeAI(model=model, temperature=0)
    print(f"extracting with {model} ...")

    transformer = load_transformer(llm)
    graph_docs = transformer.convert_to_graph_documents(docs)

    for gd in graph_docs:
        print(f"\n  {gd.source.metadata['source']}: "
              f"{len(gd.nodes)} nodes, {len(gd.relationships)} relationships")
        for n in gd.nodes:
            print(f"     ({n.id}:{n.type})")
        for r in gd.relationships:
            print(f"     ({r.source.id})-[:{r.type}]->({r.target.id})")

    if args.dry_run:
        print("\n--dry-run: nothing written.")
        return

    graph = Neo4jGraph(**conn.neo4j_kwargs())
    if args.reset:
        graph.query("MATCH (n) DETACH DELETE n")
        print("\ngraph cleared.")

    graph.add_graph_documents(graph_docs,
                              baseEntityLabel=True,   # common label for lookups
                              include_source=True)    # keep provenance
    graph.refresh_schema()
    summarise(graph)

    print("\nNext: open Neo4j Browser and eyeball it before extracting more —")
    print("  MATCH (n)-[r]->(m) RETURN n, r, m LIMIT 50")
    print("Check: labels all in schema? entity names sensible? "
          "any 锂电池 / 'lithium battery' split?")


if __name__ == "__main__":
    main()

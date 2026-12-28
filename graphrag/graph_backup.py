#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
graph_backup.py
-------------------------------------------------------------------
Export the whole Neo4j graph to a local JSON file, and restore it.

WHY THIS EXISTS. On 2026-10 the Aura Free instance was paused for inactivity
and later deleted, together with its data. The graph was rebuildable from
company_docs/ + MySQL, but rebuilding costs Gemini quota and, worse, LLM
extraction is not deterministic -- a rebuilt graph is a DIFFERENT graph, so
every measured number in the docs has to be re-measured. A dump restores the
exact same graph in minutes with zero model calls.

Only needs the neo4j driver, so it runs in either environment.

Usage:
    python graphrag/graph_backup.py export            # -> graphrag/backup/graph_<ts>.json
    python graphrag/graph_backup.py import FILE       # into an EMPTY database
    python graphrag/graph_backup.py import FILE --force   # skip the empty check
"""

import os
import sys
import json
import argparse
import datetime
import pathlib
from collections import defaultdict

import certifi
from dotenv import load_dotenv

os.environ.setdefault("SSL_CERT_FILE", certifi.where())
from neo4j import GraphDatabase  # noqa: E402

HERE = pathlib.Path(__file__).resolve().parent
load_dotenv(HERE / ".env")
BACKUP_DIR = HERE / "backup"
BATCH = 1000


def driver():
    return GraphDatabase.driver(
        os.getenv("NEO4J_URI"),
        auth=(os.getenv("NEO4J_USERNAME"), os.getenv("NEO4J_PASSWORD")))


def db():
    return os.getenv("NEO4J_DATABASE", "neo4j")


def q(label):
    """Backtick-quote a label or relationship type for Cypher."""
    return "`" + label.replace("`", "``") + "`"


# ---------------------------------------------------------------------------
def export():
    with driver() as drv:
        rows, _, _ = drv.execute_query(
            "MATCH (n) RETURN elementId(n) AS id, labels(n) AS labels, "
            "properties(n) AS props", database_=db())
        nodes = [dict(r) for r in rows]
        rows, _, _ = drv.execute_query(
            "MATCH (a)-[r]->(b) RETURN elementId(a) AS start, elementId(b) AS end, "
            "type(r) AS type, properties(r) AS props", database_=db())
        rels = [dict(r) for r in rows]
        rows, _, _ = drv.execute_query(
            "SHOW CONSTRAINTS YIELD createStatement RETURN createStatement",
            database_=db())
        constraints = [r["createStatement"] for r in rows]

    BACKUP_DIR.mkdir(exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    out = BACKUP_DIR / f"graph_{ts}.json"
    payload = {
        "exported_at": ts,
        "source_uri": os.getenv("NEO4J_URI"),
        "counts": {"nodes": len(nodes), "relationships": len(rels)},
        "constraints": constraints,
        "nodes": nodes,
        "relationships": rels,
    }
    out.write_text(json.dumps(payload, ensure_ascii=False, default=str),
                   encoding="utf-8")
    print(f"exported {len(nodes)} nodes / {len(rels)} relationships "
          f"/ {len(constraints)} constraints")
    print(f"-> {out}  ({out.stat().st_size / 1e6:.1f} MB)")
    return out


# ---------------------------------------------------------------------------
def restore(path, force=False):
    data = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    with driver() as drv:
        existing = drv.execute_query("MATCH (n) RETURN count(n) AS c",
                                     database_=db())[0][0]["c"]
        if existing and not force:
            sys.exit(f"target database is not empty ({existing} nodes); "
                     "use --force to load anyway")

        for stmt in data["constraints"]:
            stmt = stmt.replace("CREATE CONSTRAINT", "CREATE CONSTRAINT IF NOT EXISTS", 1) \
                if "IF NOT EXISTS" not in stmt else stmt
            drv.execute_query(stmt, database_=db())
        print(f"constraints: {len(data['constraints'])}")

        # Nodes, grouped by label set so labels can be written statically.
        # _bid carries the old elementId so relationships can find their ends.
        drv.execute_query("CREATE INDEX backup_bid IF NOT EXISTS "
                          "FOR (n:__Restored__) ON (n._bid)", database_=db())
        groups = defaultdict(list)
        for n in data["nodes"]:
            groups[tuple(sorted(n["labels"]))].append(
                {"bid": n["id"], "props": n["props"]})
        for labels, items in groups.items():
            lab = ":".join(q(l) for l in labels + ("__Restored__",))
            cy = (f"UNWIND $rows AS r CREATE (n:{lab}) "
                  "SET n = r.props, n._bid = r.bid")
            for i in range(0, len(items), BATCH):
                drv.execute_query(cy, rows=items[i:i + BATCH], database_=db())
        print(f"nodes: {len(data['nodes'])}")

        by_type = defaultdict(list)
        for r in data["relationships"]:
            by_type[r["type"]].append(r)
        for rtype, items in by_type.items():
            cy = ("UNWIND $rows AS r "
                  "MATCH (a:__Restored__ {_bid: r.start}) "
                  "MATCH (b:__Restored__ {_bid: r.end}) "
                  f"CREATE (a)-[x:{q(rtype)}]->(b) SET x = r.props")
            for i in range(0, len(items), BATCH):
                drv.execute_query(cy, rows=items[i:i + BATCH], database_=db())
        print(f"relationships: {len(data['relationships'])}")

        # IN TRANSACTIONS needs an auto-commit transaction, not execute_query.
        with drv.session(database=db()) as s:
            s.run("MATCH (n:__Restored__) "
                  "CALL (n) { REMOVE n:__Restored__, n._bid } "
                  "IN TRANSACTIONS OF 5000 ROWS").consume()
        drv.execute_query("DROP INDEX backup_bid IF EXISTS", database_=db())

        n = drv.execute_query("MATCH (n) RETURN count(n) AS c", database_=db())[0][0]["c"]
        r = drv.execute_query("MATCH ()-[r]->() RETURN count(r) AS c", database_=db())[0][0]["c"]
    print(f"done: database now has {n} nodes / {r} relationships "
          f"(dump had {data['counts']['nodes']} / {data['counts']['relationships']})")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("export")
    imp = sub.add_parser("import")
    imp.add_argument("file")
    imp.add_argument("--force", action="store_true")
    args = ap.parse_args()
    if args.cmd == "export":
        export()
    else:
        restore(args.file, args.force)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
00_smoke_test.py
-------------------------------------------------------------------
Step 1 checkpoint: prove the three moving parts work BEFORE writing any
graph logic.

Checks, in order of how likely they are to fail:
  1. imports          -- langchain-experimental vs langchain 1.x is the
                         single most fragile thing in this stack
  2. credentials      -- .env present and filled
  3. Neo4j            -- can connect and run a trivial query
  4. Gemini           -- can complete
  5. LLMGraphTransformer -- can be constructed with the schema

Each check reports independently, so one failure does not hide the others.

Run: python 00_smoke_test.py
"""

import os
import sys

results = []


def check(name, ok, detail=""):
    results.append((name, ok, detail))
    mark = "OK  " if ok else "FAIL"
    print(f"  [{mark}] {name}" + (f"\n         {detail}" if detail else ""))
    return ok


# ---------------------------------------------------------------------------
print("=== 1. imports (most fragile: langchain-experimental on langchain 1.x) ===")

try:
    import conn                       # also applies the certifi TLS fix
    from dotenv import load_dotenv
    check("python-dotenv + conn.py", True,
          f"SSL_CERT_FILE -> {os.environ.get('SSL_CERT_FILE', '(unset)')}")
except ImportError as e:
    check("python-dotenv + conn.py", False, f"{e}  ->  pip install python-dotenv certifi")
    sys.exit(1)

try:
    from langchain_neo4j import Neo4jGraph
    check("langchain_neo4j.Neo4jGraph", True)
except ImportError as e:
    check("langchain_neo4j.Neo4jGraph", False, str(e))

try:
    from langchain_google_genai import ChatGoogleGenerativeAI
    check("langchain_google_genai.ChatGoogleGenerativeAI", True)
except ImportError as e:
    check("langchain_google_genai.ChatGoogleGenerativeAI", False, str(e))

# LLMGraphTransformer has lived in langchain_experimental, with a drift
# towards langchain_neo4j. Try both rather than assuming one.
LLMGraphTransformer = None
for module in ("langchain_experimental.graph_transformers",
               "langchain_neo4j.graph_transformers",
               "langchain_neo4j"):
    try:
        mod = __import__(module, fromlist=["LLMGraphTransformer"])
        LLMGraphTransformer = getattr(mod, "LLMGraphTransformer")
        check(f"LLMGraphTransformer (from {module})", True)
        break
    except (ImportError, AttributeError):
        continue
if LLMGraphTransformer is None:
    check("LLMGraphTransformer", False,
          "Not found in langchain_experimental or langchain_neo4j.\n"
          "         This is the known compatibility risk. Options:\n"
          "           a) pip install -U langchain-experimental\n"
          "           b) pin langchain to 0.3.x IN THIS VENV ONLY\n"
          "           c) skip it and write extraction by hand -- the same\n"
          "              prompt -> JSON -> validate shape as memory_extract.py")

# ---------------------------------------------------------------------------
print("\n=== 2. credentials ===")
conn.load_env()

env_ok = True
for var in ("NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD", "NEO4J_DATABASE",
            "GOOGLE_API_KEY"):
    val = os.getenv(var)
    if not val:
        env_ok = check(var, False, "missing or empty in .env") and env_ok
    else:
        # Never print a secret; show only enough to confirm it was picked up.
        safe = ("NEO4J_URI", "NEO4J_USERNAME", "NEO4J_DATABASE")
        shown = val if var in safe else f"set ({len(val)} chars)"
        check(var, True, shown)
if not os.path.exists(".env"):
    check(".env file", False, "not found -- copy .env.example to .env")

MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
print(f"         GEMINI_MODEL = {MODEL}")

# ---------------------------------------------------------------------------
print("\n=== 3. Neo4j connection ===")
graph = None
try:
    graph = Neo4jGraph(**conn.neo4j_kwargs())
    rows = graph.query("RETURN 1 AS ok")
    check("Neo4j query", rows and rows[0].get("ok") == 1, str(rows))
    counts = graph.query(
        "MATCH (n) RETURN count(n) AS nodes")
    print(f"         nodes currently in graph: {counts[0]['nodes']}")
except Exception as e:
    check("Neo4j connection", False, f"{type(e).__name__}: {e}")

# ---------------------------------------------------------------------------
print("\n=== 4. Gemini completion ===")
llm = None
try:
    llm = ChatGoogleGenerativeAI(model=MODEL, temperature=0)
    resp = llm.invoke("Reply with exactly: ok")
    check("Gemini invoke", bool(resp.content), repr(resp.content[:60]))
except Exception as e:
    check("Gemini invoke", False,
          f"{type(e).__name__}: {e}\n"
          f"         If this is a model-not-found error, check the current "
          f"flash model id in the AI Studio console and update GEMINI_MODEL.")

# ---------------------------------------------------------------------------
print("\n=== 5. LLMGraphTransformer construction ===")
if LLMGraphTransformer and llm:
    try:
        from schema import ALLOWED_NODES, ALLOWED_RELATIONSHIPS, NODE_PROPERTIES
        transformer = LLMGraphTransformer(
            llm=llm,
            allowed_nodes=ALLOWED_NODES,
            allowed_relationships=ALLOWED_RELATIONSHIPS,
            node_properties=NODE_PROPERTIES,
        )
        check("LLMGraphTransformer(...)", True,
              f"{len(ALLOWED_NODES)} node types, "
              f"{len(ALLOWED_RELATIONSHIPS)} relationship types")
    except Exception as e:
        check("LLMGraphTransformer(...)", False,
              f"{type(e).__name__}: {e}\n"
              f"         Parameter names differ between versions; check the "
              f"signature of the LLMGraphTransformer you actually installed.")
else:
    check("LLMGraphTransformer(...)", False, "skipped (import or llm failed above)")

# ---------------------------------------------------------------------------
failed = [n for n, ok, _ in results if not ok]
print("\n" + "=" * 70)
if failed:
    print(f"{len(failed)} check(s) FAILED: {', '.join(failed)}")
    print("Fix these before running build_graph.py.")
    sys.exit(1)
print("ALL CHECKS PASSED -- ready for step 3 (single-document extraction):")
print("  python build_graph.py --file battery_compliance_zh.md --reset")

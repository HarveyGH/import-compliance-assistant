#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
compare.py
-------------------------------------------------------------------
Half two of the comparison: run GraphRAG over the same evaluation set, join it
with baseline.json, and write a side-by-side report.

Runs in .venv-graph. baseline_dump.py must have been run first, in the MAIN
environment -- the two retrievers cannot share one venv (see baseline_dump.py).

    python graphrag/baseline_dump.py     # main venv
    python graphrag/compare.py           # .venv-graph

Writes comparison.md, which is meant to be pasted into the project summary,
and prints a short table. The generated Cypher is recorded for every row:
when GraphRAG fails, the Cypher is the explanation, and those failures are
worth more in a write-up than the successes.
"""

import io
import sys
import json
import time
import pathlib
import argparse
import contextlib

import conn                                                   # noqa: F401
from langchain_neo4j import GraphCypherQAChain

from questions import QUESTIONS
from graph_qa import ReadOnlyGraph, CYPHER_PROMPT, build_llms

HERE = pathlib.Path(__file__).resolve().parent
BASELINE = HERE / "baseline.json"
REPORT = HERE / "comparison.md"


def run_graphrag(chain, question, retries=3):
    """Returns (answer, cypher, row_count). Never raises: a failed Cypher is
    a result to record, not a crash.

    Retries on 429. Each question costs TWO model calls (generate Cypher, then
    phrase the answer), so a 7-question run is 14 calls and comfortably trips
    the Gemini free-tier per-minute limit -- which silently turns into rows of
    "0 results" that look like prompt failures but are not."""
    for attempt in range(retries):
        try:
            # The chain prints the Cypher via verbose; capture rather than spew.
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                out = chain.invoke({"query": question})
            break
        except ValueError as e:                 # read-only guard tripped
            return f"BLOCKED: {e}", "", 0
        except Exception as e:
            rate_limited = "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e)
            if rate_limited and attempt < retries - 1:
                wait = 30 * (attempt + 1)
                print(f"    rate limited, waiting {wait}s ...")
                time.sleep(wait)
                continue
            return f"ERROR {type(e).__name__}: {str(e)[:120]}", "", 0

    steps = out.get("intermediate_steps") or []
    cypher = ""
    rows = []
    for s in steps:
        if isinstance(s, dict):
            cypher = s.get("query", cypher) or cypher
            if "context" in s:
                rows = s["context"] or []
    return (out.get("result", "").strip(), cypher.strip(), len(rows))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cloud", action="store_true",
                    help="run GraphRAG on Gemini instead of the local model")
    ap.add_argument("--delay", type=float, default=0.0,
                    help="seconds between questions. Only needed with --cloud: "
                         "the free tier limits requests per minute and each "
                         "question costs two calls. Local runs need no delay.")
    args = ap.parse_args()
    if args.cloud and args.delay == 0.0:
        args.delay = 12.0        # free-tier pacing, learned the hard way

    if not BASELINE.exists():
        sys.exit(f"{BASELINE.name} not found -- run baseline_dump.py in the "
                 f"MAIN environment first")
    baseline = {b["question"]: b for b in
                json.loads(BASELINE.read_text(encoding="utf-8"))}

    conn.load_env()
    graph = ReadOnlyGraph(**conn.neo4j_kwargs())
    graph.refresh_schema()
    cypher_llm, qa_llm, cypher_model, qa_model = build_llms(args.cloud)

    chain = GraphCypherQAChain.from_llm(
        graph=graph, cypher_llm=cypher_llm, qa_llm=qa_llm,
        cypher_prompt=CYPHER_PROMPT, verbose=True,
        allow_dangerous_requests=True, top_k=10,
        return_intermediate_steps=True,
    )

    rows = []
    for i, (question, expect, why) in enumerate(QUESTIONS):
        if i:
            time.sleep(args.delay)
        print(f"\n--- {question}")
        base = baseline.get(question, {})
        answer, cypher, n = run_graphrag(chain, question)
        # "Found something" is the comparable signal: rows returned for the
        # graph, documents covered for vector search. Whether the answer is
        # GOOD still needs a human -- this table narrows what to read.
        rows.append({
            "question": question, "expect": expect, "why": why,
            "rag_docs": len(base.get("documents", {})),
            "rag_top": base.get("top_score"),
            "rag_hits": base.get("documents", {}),
            "graph_rows": n, "cypher": cypher, "graph_answer": answer,
        })
        print(f"    RAG: {rows[-1]['rag_docs']} docs, top={rows[-1]['rag_top']}"
              f"   |   Graph: {n} rows")

    # --- report ----------------------------------------------------------
    # Measured, not hardcoded. These were frozen in the source as
    # "4 篇（15 chunks / 43 实体）" and went stale the first time the corpus
    # grew -- which would have put a false number into a generated report.
    n_docs = len(list((HERE.parent / "company_docs").glob("*.md")))
    n_entities = graph.query(
        "MATCH (n:__Entity__) RETURN count(n) AS n")[0]["n"]

    out = [f"# 标准 RAG vs GraphRAG 对比\n",
           f"Cypher 生成：`{cypher_model}` ／ 作答：`{qa_model}`  ",
           f"语料：company_docs/ {n_docs} 篇 ／ 图中 {n_entities} 个实体\n",
           "## 汇总\n",
           "| 问题 | 预期 | 向量检索 | GraphRAG | 说明 |",
           "|---|---|---|---|---|"]
    for r in rows:
        rag = f"{r['rag_docs']} 篇, top={r['rag_top']}"
        grf = f"{r['graph_rows']} 行" if r["graph_rows"] else "**空**"
        out.append(f"| {r['question']} | {r['expect']} | {rag} | {grf} | {r['why']} |")

    out.append("\n## 逐条明细\n")
    for r in rows:
        out.append(f"### {r['question']}\n")
        out.append(f"预期赢家：**{r['expect']}** —— {r['why']}\n")
        out.append(f"**向量检索**：命中 {r['rag_docs']} 篇文档 "
                   f"{r['rag_hits']}，最高分 {r['rag_top']}\n")
        out.append(f"**GraphRAG**：返回 {r['graph_rows']} 行\n")
        if r["cypher"]:
            out.append("```cypher\n" + r["cypher"] + "\n```\n")
        out.append(f"答案：{r['graph_answer']}\n")

    REPORT.write_text("\n".join(out), encoding="utf-8")
    print(f"\nwritten: {REPORT}")

    hit = sum(1 for r in rows if r["graph_rows"] > 0)
    print(f"GraphRAG 返回非空结果：{hit}/{len(rows)}")
    print("空结果不等于失败——'苹果的关税'本来就该是空的。看 comparison.md。")


if __name__ == "__main__":
    main()

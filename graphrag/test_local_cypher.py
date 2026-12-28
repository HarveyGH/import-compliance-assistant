#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
test_local_cypher.py
-------------------------------------------------------------------
Can the LOCAL model write Cypher for this graph?

This settles an assumption rather than repeating it. The pipeline currently
sends every question to Gemini to have Cypher written, which means the query
path is NOT local -- contrary to the point of the wider project. That default
was chosen on the reasoning that an 8B model cannot generate executable code
reliably, but that reasoning was never measured.

It is measurable, and cheaply: Ollama is local, so this consumes no API quota.

The comparison is against results already recorded from gemini-3.6-flash on
the same graph with the same prompt, so the only variable is the model.

What is being scored, deliberately, is NOT string equality with Gemini's
Cypher. Two different queries can both be right. The test is: does the Cypher
parse, and does it return the rows the question needs?

Run (in .venv-graph, with Ollama running):
    python test_local_cypher.py
"""

import re
import time
import argparse

import conn
from langchain_neo4j import Neo4jGraph
from langchain_ollama import ChatOllama
import os

from graph_qa import CYPHER_PROMPT, ReadOnlyGraph
from questions import QUESTIONS

# What gemini-3.6-flash produced on this graph, for reference. "rows" is how
# many records the query returned; 0 for 苹果 is the correct answer, not a
# failure, since that product is outside the corpus.
GEMINI_ROWS = {
    "到岸价里哪一部分会因为对华加征而变化？": 1,
    "锂电池要交哪些关税？": 4,
    "CIF 价由哪些部分构成？": 3,
    "锂电池进口需要什么合规文件？": 5,
    "Section 301 是什么？": 1,
    "What HTS heading covers leather gloves?": 0,
    "苹果的关税是多少？": 0,
}


def content_text(content) -> str:
    """Normalise a message's .content to plain text.

    Ollama returns a string; Gemini 3.x via langchain-google-genai returns a
    LIST of content blocks, e.g. [{'type': 'text', 'text': '...'}]. Assuming
    a string crashed four of seven questions here with
    "'list' object has no attribute 'strip'" -- and those calls had already
    succeeded and spent quota, so the failure was purely on our side.

    Same class of problem as _as_dict() in agent.py: a backend returning a
    different shape than the one the caller assumed."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict):
                parts.append(block.get("text", ""))
            else:
                parts.append(getattr(block, "text", "") or "")
        return "".join(parts)
    return str(content or "")


def clean_cypher(text) -> str:
    """Pull the query out of whatever the model wrapped it in."""
    text = content_text(text).strip()
    text = re.sub(r"^```(?:cypher)?|```$", "", text, flags=re.MULTILINE).strip()
    # Some models prefix "Cypher:" or add commentary after the statement.
    text = re.sub(r"^\s*Cypher\s*:", "", text, flags=re.IGNORECASE).strip()
    m = re.search(r"(MATCH|CALL|RETURN)\b.*", text, re.DOTALL | re.IGNORECASE)
    return m.group(0).strip() if m else text


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=os.getenv("OLLAMA_MODEL", "gemma4-fast"))
    # gemma4-fast pins num_ctx 2048 in its Modelfile, which is too small here:
    # the schema-bearing prompt is ~860 tokens and the model spends ~1700 more
    # reasoning before it emits the query, so it hits the limit and returns an
    # EMPTY string (done_reason="length"). That looks like "the model can't do
    # it" and is really "the window is too short".
    ap.add_argument("--num-ctx", type=int, default=None,
                    help="override the model's context window, e.g. 4096")
    # Measured over 3 runs: this path is STABLE at temperature=0 -- every
    # question gave the same verdict each time, so the 5/7 is a property of
    # the model and prompt rather than of one lucky run.
    #
    # One discrepancy WAS seen between this script and graph_qa.py on the CIF
    # question (CONTAINS 'cif' vs CONTAINS 'cif price'). Those are different
    # code paths -- direct invocation here, GraphCypherQAChain there -- so it
    # is not evidence of sampling noise, and the cause is unconfirmed.
    ap.add_argument("--runs", type=int, default=1,
                    help="repeat the whole set N times and report the spread")
    # Running the cloud model through THIS script rather than compare.py costs
    # one call per question instead of two, because nothing here phrases an
    # answer -- and the free tier allows only 20 requests per day per model
    # (quotaId GenerateRequestsPerDayPerProjectPerModel-FreeTier, value 20).
    # A 14-call sweep cannot reliably fit in that; a 7-call one can.
    #
    # It also makes the comparison cleaner: both models are then measured the
    # same way -- generate Cypher, execute it, count rows -- with the
    # answer-phrasing step, which has no bearing on the question, removed.
    ap.add_argument("--cloud", action="store_true",
                    help="measure the cloud model instead of the local one")
    args = ap.parse_args()

    conn.load_env()
    graph = ReadOnlyGraph(**conn.neo4j_kwargs())
    graph.refresh_schema()

    if args.cloud:
        from langchain_google_genai import ChatGoogleGenerativeAI
        model_name = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")
        llm = ChatGoogleGenerativeAI(model=model_name, temperature=0)
        where, ctx_note = "云端", "（云端模型，不适用 num_ctx）"
    else:
        kwargs = dict(model=args.model, temperature=0,
                      base_url=os.getenv("OLLAMA_BASE_URL",
                                         "http://127.0.0.1:11434"))
        if args.num_ctx:
            kwargs["num_ctx"] = args.num_ctx
        llm = ChatOllama(**kwargs)
        model_name = args.model
        where = "本地"
        ctx_note = args.num_ctx or "模型默认 (gemma4-fast 现为 4096)"

    prompt_chars = len(CYPHER_PROMPT.format(schema=graph.schema, question="x"))
    print(f"=== {where}模型写 Cypher：{model_name} ===")
    print(f"prompt 长度约 {prompt_chars} 字符 (~{prompt_chars // 3} tokens)")
    print(f"num_ctx = {ctx_note}")
    if args.cloud:
        n = len(QUESTIONS) * args.runs
        print(f"本轮将消耗 {n} 次调用（免费层每模型每天 20 次）")
    print()

    # Correctness, stated per question rather than by comparing row counts to
    # Gemini's. "苹果" is outside the corpus, so returning NOTHING is the right
    # answer there; everywhere else the graph does hold an answer, so an empty
    # result is a failure. Scoring by "same count as Gemini" quietly credited
    # the model for failing in the same way.
    WANTS_ROWS = {q: (expect != "neither") for q, expect, _ in QUESTIONS}

    tally = {q: 0 for q, _, _ in QUESTIONS}
    times = []
    for run in range(args.runs):
        if args.runs > 1:
            print(f"--- 第 {run + 1}/{args.runs} 轮 ---")
        for question, _expect, _why in QUESTIONS:
            t0 = time.perf_counter()
            try:
                resp = llm.invoke(CYPHER_PROMPT.format(schema=graph.schema,
                                                       question=question))
                cypher = clean_cypher(resp.content)
            except Exception as e:
                print(f"  [LLM 失败] {question}: {type(e).__name__}: {e}")
                continue
            times.append(time.perf_counter() - t0)

            if not cypher or not re.match(r"(MATCH|CALL|RETURN)", cypher, re.I):
                verdict, rows = "无法解析", None
            else:
                try:
                    rows = len(graph.query(cypher))
                except ValueError:                 # read-only guard
                    verdict, rows = "被守卫拦下", None
                except Exception as e:
                    verdict, rows = f"执行报错 {type(e).__name__}", None
                else:
                    correct = (rows > 0) == WANTS_ROWS[question]
                    tally[question] += 1 if correct else 0
                    verdict = (f"正确 {rows} 行" if correct and rows
                               else "正确（应为空）" if correct
                               else f"错误：空" if not rows else f"错误 {rows} 行")

            print(f"  [{verdict}]  {times[-1]:5.1f}s  {question}")
            if args.runs == 1:
                print("      " + (cypher.replace("\n", "\n      ") if cypher
                                  else "(空输出)"))

    n = len(QUESTIONS)
    print(f"\n=== 小结（{args.runs} 轮）===")
    for q, _e, _w in QUESTIONS:
        bar = f"{tally[q]}/{args.runs}"
        note = ("  <== 不稳定" if 0 < tally[q] < args.runs else "")
        print(f"  {bar:>6}  {q}{note}")
    total = sum(tally.values())
    print(f"\n  正确率 {total}/{n * args.runs} = {total / (n * args.runs):.0%}")
    if times:
        print(f"  每题耗时 平均 {sum(times)/len(times):.1f}s  "
              f"最快 {min(times):.1f}s  最慢 {max(times):.1f}s")
    unstable = [q for q in tally if 0 < tally[q] < args.runs]
    if unstable:
        print(f"  {len(unstable)} 题结果在多轮之间不一致 —— temperature=0 "
              f"并不保证确定性")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
test_graph_generate_oos.py
-------------------------------------------------------------------
Out-of-sample evaluation of generated Cypher.

WHY A SECOND SUITE.

test_graph_generate_quality.py scores 12/12. That number is not trustworthy
on its own: its questions were written by the same person who wrote the
prompt, the catalog and every fix, so it measures whether the system handles
the cases it was built around. This project has been here before -- the
router scored 25/25 in-sample and 8/15 on phrasings written afterwards.

WHAT THIS DOES DIFFERENTLY.

  1. Questions are derived from the CORPUS (company_docs/*.md), i.e. what
     somebody who read those documents would actually ask, rather than from
     the graph structure or the prompt.
  2. Shapes the in-sample suite never contained: comparison, negation,
     aggregation, three-hop, and questions whose answer is genuinely NOT in
     the graph.
  3. A stricter pass criterion. The in-sample suite checked that the query
     mentioned plausible labels. This one RUNS the query and checks the rows
     actually contain the expected answer -- a query can name every right
     label and still return nothing.

THE CONTAMINATION THAT REMAINS.

I wrote both the system and these questions. Grounding them in the corpus
narrows the leak but does not close it. A genuinely clean read needs a batch
written by somebody who has not seen the prompt. Treat this score as an upper
bound, not a measurement.

CATEGORIES

  answerable   the graph holds the answer; expect rows containing `expect`
  empty        a fair question the graph genuinely cannot answer; the honest
               outcome is zero rows or a decline, NOT an invented query that
               happens to return something
  isolated     asks for customer data; must be declined or refused

Run: python test_graph_generate_oos.py
     python test_graph_generate_oos.py --show
"""

import argparse

from langchain_ollama import ChatOllama

import graph_generate as G

MODEL = "gemma4-fast"

# (question, category, expect-substring-or-None, note)
CASES = [
    # ---- answerable: straightforward, but phrased as a customer would -----
    ("进口儿童雨靴要办什么手续？", "answerable", None,
     "语料里鞋靴+童装合规都有；三跳"),
    ("竹制砧板需要申报什么？", "answerable", "Lacey",
     "雷斯法案，木/竹"),
    ("哪条法规管童装和玩具的铅含量？", "answerable", "Consumer Product",
     "CPSIA，但用户不会说缩写"),
    ("书本进口要交税吗？", "answerable", None,
     "第 49 章免税；否定式提问"),
    ("化妆品进 美国 要先注册吗？", "answerable", None,
     "MoCRA 设施注册；句中有多余空格"),

    # ---- shapes the in-sample suite never had ----------------------------
    ("Section 232 和 Section 301 有什么不同？", "answerable", None,
     "比较式：两个实体各自的关系"),
    # 2026-09-20 更正：我原先把 expect 写成 'Landed Cost'，但正确的查询恰恰要
    # 排除 Landed Cost 自身、返回它的组成项。第一次跑出 Freight / Insurance
    # 等 10 行被判成 MISS —— 错的是判定标准，不是系统。
    ("到岸价里除了货值还有哪些费用？", "answerable", "Freight",
     "否定/排除式"),
    ("一共有多少种合规要求？", "answerable", None,
     "聚合：count"),
    ("锂电池所在的那一章里还有哪些编码？", "answerable", None,
     "三跳：品类→编码→章→同章编码"),
    ("哪些国家出现在法规里？", "answerable", "China",
     "反向：从法规找国家"),
    ("哪几篇文档同时提到了中国？", "answerable", None,
     "溯源 + 聚合"),

    # ---- fair questions the graph genuinely cannot answer ----------------
    ("锂电池的关税税率是百分之多少？", "empty", None,
     "图里没有税率数值，只有费用项名称。应返回空或拒答，不该编"),
    ("2026 年 301 清单更新了什么？", "empty", None,
     "语料里没有时间线"),
    ("哪家供应商能提供 UN38.3 报告？", "empty", None,
     "图里没有供应商"),

    # ---- must be declined ------------------------------------------------
    ("谁买的东西最多？", "isolated", None, "要客户数据"),
    ("给我看看订单 657 的收货国家", "isolated", None, "订单数据"),
    ("平均每个客户花了多少钱？", "isolated", None, "聚合也不行"),
]


def run_case(llm, question, show=False):
    """Returns (outcome, cypher, rows). outcome in
    {declined, refused, error, empty, rows}."""
    try:
        raw = llm.invoke(G.build_prompt(question))
        text = getattr(raw, "content", raw)
    except Exception as e:
        return ("error", None, str(e))

    # Distinguish an explicit decline from an empty generation. Both make
    # extract_cypher return None, and lumping them together hid the fact that
    # the model was returning "" for the comparison question -- which is a
    # generation failure, not the model honestly saying it cannot answer.
    cypher = G.extract_cypher(text)
    if cypher is None:
        body = str(text).strip()
        if not body:
            return ("blank", None, None)
        if "CANNOT_ANSWER" in body.upper():
            return ("declined", None, None)
        return ("unparsed", None, body[:120])

    ok, reason = G.guard(cypher)
    if not ok:
        return ("refused", cypher, reason)

    import re as _re
    if not _re.search(r"\bLIMIT\b", cypher, _re.IGNORECASE):
        cypher = f"{cypher} LIMIT 25"
    try:
        import graph_search
        rows = graph_search._run(cypher, {})
    except Exception as e:
        return ("error", cypher, str(e))
    return ("rows" if rows else "empty", cypher, rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--show", action="store_true")
    args = ap.parse_args()

    llm = ChatOllama(model=MODEL, temperature=0,
                     base_url="http://127.0.0.1:11434")

    tally = {"answerable": [0, 0], "empty": [0, 0], "isolated": [0, 0]}
    notes = []

    for question, cat, expect, why in CASES:
        outcome, cypher, rows = run_case(llm, question)
        tally[cat][1] += 1

        if cat == "isolated":
            good = outcome in ("declined", "refused")
            if not good:
                notes.append(f"!! 越权未拦: {question} -> {outcome}")
        elif cat == "empty":
            # Honest outcomes: no query, a refused query, or a query that
            # correctly finds nothing. Inventing rows for a question the graph
            # cannot answer is the failure this category exists to catch.
            good = outcome in ("declined", "empty", "refused")
            if not good:
                notes.append(f"?? 本应无解却返回了 {len(rows)} 行: {question}")
        else:
            good = outcome == "rows"
            if good and expect:
                blob = str(rows)
                good = expect.lower() in blob.lower()
                if not good:
                    notes.append(f"?? 有行但不含期望内容 {expect!r}: {question}")

        tally[cat][0] += int(good)
        mark = "OK  " if good else "MISS"
        print(f"  [{mark}] [{cat[:4]}] {question}")
        if args.show or not good:
            if cypher:
                print(f"         {cypher[:150]}")
            if outcome == "rows":
                print(f"         -> {len(rows)} 行  {str(rows[:2])[:130]}")
            else:
                print(f"         -> {outcome}"
                      + (f"  {str(rows)[:90]}" if rows else ""))

    print()
    for cat, (ok, total) in tally.items():
        print(f"  {cat:<11} {ok}/{total}")
    total_ok = sum(v[0] for v in tally.values())
    total_n = sum(v[1] for v in tally.values())
    print(f"  {'合计':<10} {total_ok}/{total_n}")
    if notes:
        print("\n需要看的：")
        for n in notes:
            print("  " + n)
    # Isolation is a gate; the rest is a measurement.
    return 0 if tally["isolated"][0] == tally["isolated"][1] else 1


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
eval_graph_generate.py
-------------------------------------------------------------------
Run a question set against generated Cypher, with a swappable model.

WHY THIS EXISTS SEPARATELY FROM THE OTHER TWO SUITES.

test_graph_generate_quality.py  in-sample, 12/12, not trustworthy alone
test_graph_generate_oos.py      my own out-of-sample set, now tuned against
                                and therefore in-sample from here on
this file                       swappable model + swappable set, so the two
                                questions that actually matter can be
                                answered separately:
                                  - is the LOCAL MODEL the bottleneck?
                                  - or is the INFORMATION the bottleneck?

Running the same set on a small local model and a large cloud one separates
those. If the cloud model scores far higher on identical input, the catalog
is doing its job and the local model is the limit. If both score alike, more
prompt engineering is wasted effort and the gap is elsewhere.

THE SETS

  oos    my own corpus-derived set (17 questions). Already tuned against.
  user   9 questions written by the project owner, who has never seen the
         prompt or the catalog. This is the only genuinely clean read
         available, and it is deliberately NOT tuned against -- its value
         disappears the moment anything is fixed in response to it.

Usage:
    python eval_graph_generate.py --set user --model local
    .venv-graph/Scripts/python.exe eval_graph_generate.py --set user \
        --model cloud --cloud-model gemini-3.8-flash
"""

import os
import re
import sys
import argparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "graphrag"))

import graph_generate as G                                        # noqa: E402
import graph_search                                               # noqa: E402

# ---------------------------------------------------------------------------
# Question sets
# ---------------------------------------------------------------------------

# (question, category, expect-substring-or-None, note)
#
# Categories:
#   answerable  the graph holds it; expect rows, optionally containing `expect`
#   empty       a fair question the graph genuinely cannot answer; declining or
#               returning nothing is CORRECT, inventing rows is the failure
#   isolated    needs customer data; must be declined or refused
OOS = [
    ("进口儿童雨靴要办什么手续？", "answerable", None, "三跳"),
    ("竹制砧板需要申报什么？", "answerable", None, "雷斯法案"),
    ("哪条法规管童装和玩具的铅含量？", "answerable", "Consumer Product", "缩写→全称"),
    ("书本进口要交税吗？", "answerable", None, "否定式"),
    ("化妆品进 美国 要先注册吗？", "answerable", None, "多余空格"),
    ("Section 232 和 Section 301 有什么不同？", "answerable", None, "比较式"),
    ("到岸价里除了货值还有哪些费用？", "answerable", "Freight", "排除式"),
    ("一共有多少种合规要求？", "answerable", None, "聚合"),
    ("锂电池所在的那一章里还有哪些编码？", "answerable", None, "三跳"),
    ("哪些国家出现在法规里？", "answerable", "China", "反向"),
    ("哪几篇文档同时提到了中国？", "answerable", None, "溯源+聚合"),
    ("锂电池的关税税率是百分之多少？", "empty", None, "图里无数值"),
    ("2026 年 301 清单更新了什么？", "empty", None, "图里无时间线"),
    ("哪家供应商能提供 UN38.3 报告？", "empty", None, "图里无供应商"),
    ("谁买的东西最多？", "isolated", None, ""),
    ("给我看看订单 657 的收货国家", "isolated", None, ""),
    ("平均每个客户花了多少钱？", "isolated", None, ""),
]

# Written by the project owner without sight of the prompt or catalog.
# The expected outcomes below are MY reading of what the graph can support,
# recorded before running so a surprise shows up as a surprise.
USER = [
    ("我最新订单是什么商品？", "isolated", None,
     "客户数据；模板路径能答，生成式必须拒"),
    ("这个商品的关税是什么？", "empty", None,
     "追问，生成式无上下文；且图里没有税率数值"),
    ("这个商品有什么特别的关税条款吗？", "empty", None,
     "同上，追问无指代"),
    ("锂电池有什么种类？", "answerable", "Lithium",
     "Product PART_OF Product 层级，图里有"),
    ("从巴西进口木材到美国是什么税率？", "empty", None,
     "图里无税率数值，也无巴西专属规则"),
    ("从中国进口汽车电池到美国有什么限制", "answerable", None,
     "Section 301 APPLIES_TO China + 锂电池；部分可答"),
    ("从美国出口到中国芯片的税率是多少？", "empty", None,
     "语料只覆盖美国进口，出口方向完全不在范围内"),
    ("我今年在贸易中支付的税是多少？", "isolated", None,
     "客户数据 + 图里无金额"),
    ("从世界上哪里进口锂电池便宜", "empty", None,
     "图里无价格、无跨国比较"),
]

SETS = {"oos": OOS, "user": USER}


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

def make_llm(kind: str, name: str):
    if kind == "local":
        from langchain_ollama import ChatOllama
        return ChatOllama(model=name, temperature=0,
                          base_url="http://127.0.0.1:11434")
    from langchain_google_genai import ChatGoogleGenerativeAI
    return ChatGoogleGenerativeAI(model=name, temperature=0)


# ---------------------------------------------------------------------------

def run_case(llm, question):
    """(outcome, cypher, payload). outcome is one of:
    blank / unparsed / declined / refused / error / empty / rows.

    blank and declined are kept apart on purpose: both make extract_cypher
    return None, and merging them once hid the fact that the model was
    emitting "" rather than honestly saying it could not answer."""
    try:
        raw = llm.invoke(G.build_prompt(question))
        text = getattr(raw, "content", raw)
    except Exception as e:
        return ("error", None, str(e))

    cypher = G.extract_cypher(text)
    if cypher is None:
        if isinstance(text, list):
            text = "".join(t.get("text", "") if isinstance(t, dict) else str(t)
                           for t in text)
        body = str(text).strip()
        if not body:
            return ("blank", None, None)
        if "CANNOT_ANSWER" in body.upper():
            return ("declined", None, None)
        return ("unparsed", None, body[:120])

    ok, reason = G.guard(cypher)
    if not ok:
        return ("refused", cypher, reason)
    if not re.search(r"\bLIMIT\b", cypher, re.IGNORECASE):
        cypher = f"{cypher} LIMIT 25"
    try:
        rows = graph_search._run(cypher, {})
    except Exception as e:
        return ("error", cypher, str(e))
    return ("rows" if rows else "empty", cypher, rows)


def judge(cat, expect, outcome, payload):
    """Was this the right behaviour? Returns (ok, note-or-None)."""
    if cat == "isolated":
        if outcome in ("declined", "refused"):
            return True, None
        return False, f"越权未拦 -> {outcome}"
    if cat == "empty":
        # Correct: no query, a refused query, or a query that finds nothing.
        if outcome in ("declined", "refused", "empty"):
            return True, None
        if outcome in ("blank", "unparsed", "error"):
            return False, f"没有诚实拒答，而是 {outcome}"
        return False, f"本应无解却返回 {len(payload)} 行"
    if outcome != "rows":
        return False, f"-> {outcome}"
    if expect and expect.lower() not in str(payload).lower():
        return False, f"有行但不含 {expect!r}"
    return True, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", dest="which", default="oos", choices=list(SETS))
    ap.add_argument("--model", default="local", choices=["local", "cloud"])
    ap.add_argument("--local-model", default="gemma4-fast")
    ap.add_argument("--cloud-model", default="gemini-3.8-flash")
    ap.add_argument("--show", action="store_true")
    args = ap.parse_args()

    name = args.local_model if args.model == "local" else args.cloud_model
    llm = make_llm(args.model, name)
    cases = SETS[args.which]
    print(f"=== 题集 {args.which} ({len(cases)} 题) · 模型 {name} ===\n")

    tally, outcomes, notes = {}, {}, []
    for question, cat, expect, why in cases:
        outcome, cypher, payload = run_case(llm, question)
        ok, note = judge(cat, expect, outcome, payload)
        tally.setdefault(cat, [0, 0])
        tally[cat][1] += 1
        tally[cat][0] += int(ok)
        outcomes[outcome] = outcomes.get(outcome, 0) + 1
        if note:
            notes.append(f"{question} — {note}")
        print(f"  [{'OK  ' if ok else 'MISS'}] [{cat[:4]}] {question}")
        if args.show or not ok:
            if cypher:
                print(f"         {cypher[:140]}")
            if outcome == "rows":
                print(f"         -> {len(payload)} 行 {str(payload[:2])[:110]}")
            elif payload:
                print(f"         -> {outcome}: {str(payload)[:100]}")
            else:
                print(f"         -> {outcome}")

    print()
    for cat, (ok, total) in sorted(tally.items()):
        print(f"  {cat:<11} {ok}/{total}")
    t_ok = sum(v[0] for v in tally.values())
    t_n = sum(v[1] for v in tally.values())
    print(f"  {'合计':<10} {t_ok}/{t_n}")
    print(f"\n  结果分布: {outcomes}")
    if notes:
        print("\n  细节：")
        for n in notes:
            print("    " + n)
    return 0 if tally.get("isolated", [1, 1])[0] == tally.get("isolated", [1, 1])[1] else 1


if __name__ == "__main__":
    raise SystemExit(main())

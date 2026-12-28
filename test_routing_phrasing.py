#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
test_routing_phrasing.py
-------------------------------------------------------------------
Phrasing robustness of the router. Separate from test_routing.py on purpose:

  test_routing.py           pins EXACT behaviours that must never change.
                            Offline, no model, runs in a second.
  test_routing_phrasing.py  measures how well routing survives being asked
                            the same thing a different way. Loads sBERT, so
                            it is slower and is a measurement, not a gate.

WHY THIS EXISTS.

2026-09-08, running the demo end to end for the first time, the question
"我买过的商品有哪些受法规影响？" was routed to get_customer_orders and answered
with a plain order list. The keyword was 受影响, and 受法规影响 puts 法规
between 受 and 影响, so substring matching missed it.

That specific case was fixed with a regex. This file exists because the CLASS
was not fixed: keyword routing misses paraphrases by construction, and the
failure is silent -- the user gets a well-formed answer to a question they did
not ask, which is far harder to notice than an error.

The set below is deliberately harsher than test_routing.py: these are
phrasings a real customer would use, not the canonical wording the keywords
were written from. A score well under 100% is the expected, honest result.

Run: python test_routing_phrasing.py
     python test_routing_phrasing.py --verbose
"""

import argparse

import agent

# (question, expected tool-or-template, note)
# "expected" is a query_type for graph routes, otherwise a tool name.
CASES = [
    # ---- should reach the graph: the user's own products vs rules ---------
    ("我买过的商品有哪些受法规影响？",   "my_regulated_products", "首次演练时踩到的原句"),
    ("我买的东西受哪些法规影响",         "my_regulated_products", ""),
    ("我买的商品受政策影响吗",           "my_regulated_products", ""),
    ("我买过的东西受管制吗",             "my_regulated_products", ""),
    ("我买的这些东西有关税问题吗",       "my_regulated_products", ""),
    ("我订单里的商品会不会被加征",       "my_regulated_products", ""),
    ("我买的商品有没有被限制",           "my_regulated_products", ""),
    ("which of my products are affected by tariffs", "my_regulated_products", ""),
    ("are any of the things i bought regulated",     "my_regulated_products", ""),

    # ---- should reach the graph: chapters --------------------------------
    ("我买的商品属于哪些章节",           "my_product_chapters", ""),
    ("我的商品归到哪些税号",             "my_product_chapters", ""),
    ("我买的东西是什么 HTS 分类",        "my_product_chapters", ""),
    ("what chapters do my purchases fall under", "my_product_chapters", ""),

    # ---- should reach the graph: compliance paperwork --------------------
    ("我买的东西需要办什么证",           "my_product_requirements", ""),
    ("我买过的商品有哪些合规要求",       "my_product_requirements", ""),
    ("我的订单里的商品需要什么检测报告", "my_product_requirements", ""),
    ("我买的东西要准备哪些单证",         "my_product_requirements", ""),
    ("我买过哪些需要特殊申报的东西",     "my_product_requirements", ""),
    ("what certificates do i need for what i bought", "my_product_requirements", ""),

    # ---- should reach the graph: public templates ------------------------
    ("到岸价由哪些部分构成",             "cost_breakdown", ""),
    ("到岸价哪一部分会因为对华加征而变化", "cost_breakdown", ""),
    ("Section 301 适用范围是什么",       "regulation_scope", ""),
    ("CPSIA 覆盖哪些商品",               "regulation_scope", ""),
    ("买过耳机的人还买了什么",           "also_bought", ""),
    ("第 85 章有什么规定",               "chapter_rules", ""),

    # ---- must NOT be taken by the graph ----------------------------------
    ("我的订单",                         "get_customer_orders", "守卫"),
    ("列出我所有的订单",                 "get_customer_orders", "守卫"),
    ("订单 1 的状态",                    "get_order_status", "守卫"),
    ("锂电池关税多少",                   "get_tariff_rate", "守卫"),
    ("8507.60 的税率",                   "get_tariff_rate", "守卫"),
    ("帮我算一下到岸价，货值1000运费200", "get_tariff_rate", "守卫：计算不是结构"),
    ("Section 301 是什么",               "search_documents", "守卫：定义题归 RAG"),
    ("锂电池需要什么文件",               "search_documents", "守卫：一般政策题归 RAG"),
    ("什么是到岸价",                     "search_documents", "守卫"),
    ("把我的订单发到我邮箱",             "send_order_notification", "守卫"),

    # ---- 样本外批次（2026-09-08）------------------------------------------
    # 这批是在上面那些修完之后才写的，用来测「修的是这一条还是这一类」。
    # 关键词版当时 8/15；补完中缀漏洞 + 语义兜底后 16/16。
    # 收进来之后它们就变成样本内了——下次还想诚实评估，必须再写一批新的。
    ("我下单的那些货有没有额外税",       "my_regulated_products", ""),
    ("我买的东西是不是在加征清单里",     "my_regulated_products", ""),
    ("我这几单里有没有敏感商品",         "my_regulated_products", ""),
    ("我购买的产品涉及哪些贸易措施",     "my_regulated_products", ""),
    ("我买的货要走哪个税则号",           "my_product_chapters", ""),
    ("我的东西在海关怎么归类",           "my_product_chapters", ""),
    ("我买的商品清关要交什么材料",       "my_product_requirements", ""),
    ("我这批货报关需要哪些证明",         "my_product_requirements", ""),
    ("do my orders contain anything restricted", "my_regulated_products", ""),
    ("what paperwork do my items need",  "my_product_requirements", ""),
    ("给我看看订单",                     "get_customer_orders", "守卫"),
    ("耳机的关税是多少",                 "get_tariff_rate", "守卫"),
    ("什么是雷斯法案",                   "search_documents", "守卫"),
    ("锂电池运输有什么规定",             "search_documents", "守卫"),
    ("到岸价怎么算",                     "get_tariff_rate", "守卫"),
    ("HTS 归类原则是什么",               "search_documents", "守卫：无所属者，归 RAG"),

    # ---- 图 / RAG 分界（2026-09-20）---------------------------------------
    # 这批测的不是「关键词有没有命中」，而是「问题的形状对不对」：
    # 问关系归图，问解释归 RAG。改之前该走图的只有 7/10，三条被 DOC_WORDS
    # 按表面词汇（文档、要求）抢走，一条谁都没接住。
    ("Section 301 属于哪部上位法",       "regulation_scope", ""),
    ("CPSIA 要求提供哪些东西",           "regulation_scope", ""),
    ("MoCRA 和 CPSIA 各自约束什么",      "regulation_scope", ""),
    ("哪篇文档提到了雷斯法案",           "search_graph_generated", "溯源只有图能答"),
    ("8507.60 属于哪一章",              "search_graph_generated", ""),
    ("锂电池归到哪个编码，那个编码又属于哪一章", "search_graph_generated", ""),
    ("到岸价里哪些组成部分只针对特定国家",  "cost_breakdown", ""),
    ("第 85 章和第 84 章分别有哪些编码",  "chapter_rules", ""),
    # 反向：要解释的必须留在 RAG，否则图会把散文里的因果丢掉
    ("为什么锂电池要做 UN38.3",          "search_documents", "守卫：问为什么"),
    ("木制品进口要注意什么",             "search_documents", "守卫：问注意什么，不是关税计算"),
    ("什么是雷斯法案",                   "search_documents", "守卫：问定义"),
    # 边界：既有范围词又有「是什么」，范围词优先
    ("Section 301 适用范围是什么",       "regulation_scope", "守卫：范围词压过是什么"),
]


def resolve(question):
    """What the router actually decides, as a comparable label."""
    tool, args = agent.route(question)
    if tool is None:
        return None
    return (args or {}).get("query_type") or tool


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--verbose", action="store_true", help="逐条打印")
    args = ap.parse_args()

    guards_total = guards_ok = 0
    para_total = para_ok = 0
    misses = []

    for question, expected, note in CASES:
        got = resolve(question)
        ok = got == expected
        is_guard = note.startswith("守卫")
        if is_guard:
            guards_total += 1
            guards_ok += ok
        else:
            para_total += 1
            para_ok += ok
        if not ok:
            misses.append((question, expected, got))
        if args.verbose:
            print(f"  [{'OK  ' if ok else 'MISS'}] {question[:34]:<34} -> {got}")

    print(f"\n改写鲁棒性 : {para_ok}/{para_total}")
    print(f"守卫未破坏 : {guards_ok}/{guards_total}"
          f"{'   ← 必须满分' if guards_ok < guards_total else ''}")

    if misses:
        print(f"\n漏掉的 {len(misses)} 条：")
        for q, want, got in misses:
            print(f"  {q[:36]:<36} 得到 {str(got):<24} 应为 {want}")

    # Guards are a gate; paraphrase score is a measurement, not a gate.
    return 0 if guards_ok == guards_total else 1


if __name__ == "__main__":
    raise SystemExit(main())

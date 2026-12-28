#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
test_routing.py
-------------------------------------------------------------------
Offline check of route(). No MySQL, no Ollama, no MCP server.

route() is deterministic, so every branch can be pinned down here. Two things
are being protected:

  1. BILINGUAL PARITY -- the assistant answers customers in Chinese and in
     English, so the same question must reach the same tool in both.
  2. NO REGRESSION on the branch order recorded in the handoff doc:
     "锂电池进口合规要求" goes to documents, "锂电池关税多少" goes to rates.

The tricky case both directions is the explanatory phrasing: "什么是 / what is"
marks a document question, but "what is the duty on X" and "what is the status
of order 1" share that shape while belonging elsewhere. See STRONG_TARIFF_WORDS
and the strong_order guard in route().

Run: python test_routing.py
"""

import agent

failures = 0

# (question, expected tool or None)
CASES = [
    # --- orders, both languages -----------------------------------------
    ("我的订单",                       "get_customer_orders"),
    ("my orders",                      "get_customer_orders"),
    ("所有订单",                       "get_customer_orders"),
    ("all orders",                     "get_customer_orders"),
    ("订单 1 的状态",                  "get_order_status"),
    ("status of order 1",              "get_order_status"),
    ("what is the status of order 1",  "get_order_status"),   # "what is" trap
    ("订单 1 买了什么",                "get_order_details"),
    ("what did i buy in order 1",      "get_order_details"),

    # --- email ----------------------------------------------------------
    ("把我的订单发到我邮箱",           "send_order_notification"),
    ("email me my orders",             "send_order_notification"),

    # --- tariff rate lookups --------------------------------------------
    ("锂电池关税多少",                 "get_tariff_rate"),
    ("what is the tariff on lithium batteries", "get_tariff_rate"),
    ("8507.60 的税率",                 "get_tariff_rate"),    # was None
    ("duty rate for 8507.60",          "get_tariff_rate"),
    ("how much is HTS 8507.60",        "get_tariff_rate"),
    ("what is the duty on lithium batteries", "get_tariff_rate"),
    ("4203.21.20 关税",                "get_tariff_rate"),

    # --- document / RAG questions ---------------------------------------
    ("Section 301 是什么",             "search_documents"),
    ("what is Section 301",            "search_documents"),   # was None
    ("锂电池进口合规要求",             "search_documents"),
    ("lithium battery import compliance requirements", "search_documents"),
    ("什么是到岸价",                   "search_documents"),
    ("what is landed cost",            "search_documents"),   # was tariff
    ("HTS 归类原则",                   "search_documents"),
    ("HTS classification rules",       "search_documents"),
    ("为什么要交 301",                 "search_documents"),

    # --- knowledge graph: questions that span orders AND documents -------
    # These exist because neither branch above can answer them alone: the
    # order tools know nothing about tariff rules, and document search knows
    # nothing about what this user bought.
    ("我买的商品属于哪些章节",           "search_graph"),
    ("我买过的商品有哪些受影响",         "search_graph"),
    ("买过耳机的人还买了什么",           "search_graph"),
    ("第 85 章有什么规定",              "search_graph"),
    ("chapter 85 rules",              "search_graph"),

    # --- graph templates added 2026-09-06 --------------------------------
    ("我买的东西需要办什么证",          "search_graph"),
    ("我买过的商品有哪些合规要求",       "search_graph"),
    ("到岸价由哪些部分构成",            "search_graph"),
    ("Section 301 适用范围是什么",      "search_graph"),
    ("CPSIA 覆盖哪些商品",             "search_graph"),

    # --- and the ones that must NOT be stolen by the graph branch --------
    # "我的订单" is a plain order listing, not a relationship question.
    ("我的订单",                       "get_customer_orders"),
    ("订单 1 的状态",                  "get_order_status"),
    ("锂电池关税多少",                 "get_tariff_rate"),
    ("Section 301 是什么",             "search_documents"),
    # The three guards the new branches are built on. Each of these is one
    # word away from a graph question and must stay where it is:
    #   - a calculation, not a cost structure question
    #   - a general policy question, not one about THIS user's purchases
    #   - a regulation named without asking about its scope
    ("帮我算一下到岸价，货值1000运费200", "get_tariff_rate"),
    ("锂电池需要什么文件",              "search_documents"),
    ("what is landed cost",           "search_documents"),

    # --- route() v2, 2026-11-10 (benchmark/ evaluation) -------------------
    # Each block is one failure CLASS the evaluation found. Phrasings are
    # written fresh, not copied from benchmark/gold, so the test split stays
    # usable for acceptance.
    # (a) 进口 / import / hts / 关税 in a KNOWLEDGE question is not a rate
    #     lookup. Was: 40 benchmark questions answered by get_tariff_rate.
    ("进口儿童玩具需要哪些检测",          "search_documents"),
    ("HTS 编码前六位代表什么",           "search_documents"),
    ("鞋类通常归入哪个品目",             "search_documents"),
    ("除了基础关税，进口家具还要注意哪项法规", "search_documents"),
    ("Which additional duty applies to Chinese-origin furniture?", "search_documents"),
    ("What labels must imported shoes carry?", "search_documents"),
    #     ...while asking for a NUMBER still reaches the rate tool.
    ("瑜伽垫的关税是多少",               "get_tariff_rate"),
    ("what is the duty on yoga mats",  "get_tariff_rate"),
    ("how much tariff for a wooden chair", "get_tariff_rate"),
    ("6404.11 的税率",                  "get_tariff_rate"),
    ("Kids Rain Boots的关税是什么",      "get_tariff_rate"),   # after subject_memory rewrite
    #     A named measure's rate is not what the USITC base-rate lookup returns.
    ("Section 301 对锂电池加征多少",     "search_documents"),
    # (b) 商品 / 清单 / items are not order words on their own.
    ("商品原产地标记有什么要求",          "search_documents"),
    ("订单 12 里有什么商品",             "get_order_details"),
    ("我最近买了什么",                   "get_customer_orders"),
    # (c) a regulation name or "第 N 章" alone does not make a graph question.
    ("Section 232 的衍生制品指什么",     "search_documents"),
    ("对第 64 章鞋类归类时看什么材料",    "search_documents"),
    # (d) 搭配 describes a product; it is not "bought together".
    ("皮革鞋面搭配橡胶外底的鞋归哪个品目", "search_documents"),
    # (e) "determine" contains "mine" -- must not read as "my purchases".
    ("How do importers determine the correct heading?", "search_documents"),
    # (f) tariff follow-ups must reach no branch, so is_tariff_followup()
    #     in the main loop can pick them up.
    ("那如果货值 2000 呢",               None),
    ("what if the value is 2000",      None),
    # (g) 2026-11-11 acceptance: a status word alone is not an order question.
    ("What regulatory status could a skincare product get if it claims to treat acne?", None),  # ReAct, not orders
    ("这个商品的进口状态需要怎么确认",      "search_documents"),
    ("我的快递发货了吗",                   "get_customer_orders"),
    ("has my package shipped",          "get_customer_orders"),
]

# Reaching search_graph is not enough -- the template chosen inside it decides
# what the user actually gets back, and picking the wrong one fails silently
# with a plausible-looking answer. So the graph cases are pinned twice.
GRAPH_TEMPLATE_CASES = [
    # 2026-12-17: classification phrasings that used to fall through to
    # search_documents (acceptance a043/a051/a052). New wordings, not the
    # acceptance questions themselves.
    ("我买的东西里哪些归为家具类商品",                 "my_product_chapters"),
    ("我买过的商品哪些通常落在 6404 品目",             "my_product_chapters"),
    ("我买过的哪些商品落在8517.62",                    "my_product_chapters"),
    ("Which of the products I bought fall under heading 9403?", "my_product_chapters"),
    ("Which items I purchased are classified as footwear?",    "my_product_chapters"),
    ("Among my purchases, which is an example of a chapter 94 item?", "my_product_chapters"),
    # guard: 落入 + a measure (not a code/chapter) stays a measure question
    ("我买的东西有没有落入 301 加征范围",              "my_regulated_products"),
    ("我买的商品属于哪些章节",           "my_product_chapters"),
    ("我买过的商品有哪些受影响",         "my_regulated_products"),
    ("我买的东西需要办什么证",           "my_product_requirements"),
    # 2026-09-08: 受影响 as a plain keyword failed on any phrasing that puts a
    # word between 受 and 影响. These all reached get_customer_orders (or no
    # tool at all) and were answered with a plain order list.
    ("我买过的商品有哪些受法规影响？",     "my_regulated_products"),
    ("我买的东西受哪些法规影响",          "my_regulated_products"),
    ("我买的商品受政策影响吗",            "my_regulated_products"),
    ("我买过的东西受管制吗",              "my_regulated_products"),
    ("which of my products are affected by tariffs", "my_regulated_products"),
    ("我买过的商品有哪些合规要求",        "my_product_requirements"),
    ("我的订单里的商品需要什么检测报告",   "my_product_requirements"),
    ("买过耳机的人还买了什么",           "also_bought"),
    ("第 85 章有什么规定",              "chapter_rules"),
    ("到岸价由哪些部分构成",             "cost_breakdown"),
    ("到岸价哪一部分会因为对华加征而变化",  "cost_breakdown"),
    ("Section 301 适用范围是什么",       "regulation_scope"),
    ("CPSIA 覆盖哪些商品",              "regulation_scope"),
    # route() v2: "my purchases" x rules is checked before every public
    # branch, so a named regulation / chapter / tariff word cannot take it.
    ("我买的东西里哪些要做 UN38.3",       "my_product_requirements"),
    ("我买过的产品有需要 FDA 注册的吗",    "my_product_requirements"),
    ("我买的东西有哪些要按雷斯法案申报",    "my_product_requirements"),
    ("Which items I've purchased need a CPC?", "my_product_requirements"),
    ("which products i have bought must carry a fibre label", "my_product_requirements"),
    ("我买的商品会被加征 301 吗",         "my_regulated_products"),
    ("Are any of my purchases subject to Section 232?", "my_regulated_products"),
    ("我买的东西归哪一章",               "my_product_chapters"),
    ("我的订单里的东西要办什么证",         "my_product_requirements"),
    # public templates need an explicit ask, not just the noun
    ("CPSIA 适用于哪些产品",             "regulation_scope"),
    ("Section 301 属于哪部上位法",       "regulation_scope"),
    ("第 64 章有哪些编码",               "chapter_rules"),
]

# Pairs that must agree across languages, whatever tool they land on.
PARITY = [
    ("我的订单",             "my orders"),
    ("订单 1 的状态",        "status of order 1"),
    ("订单 1 买了什么",      "what did i buy in order 1"),
    ("把我的订单发到我邮箱", "email me my orders"),
    ("锂电池关税多少",       "what is the tariff on lithium batteries"),
    ("8507.60 的税率",       "duty rate for 8507.60"),
    ("Section 301 是什么",   "what is Section 301"),
    ("锂电池进口合规要求",   "lithium battery import compliance requirements"),
    ("什么是到岸价",         "what is landed cost"),
]


# Section 6 (2026-11-11). True = must be refused, False = must pass through.
OTHER_PARTY_CASES = [
    ("客户 52 最近买了什么",                 True),
    ("帮我查一下 customer #108 的订单",      True),
    ("customer_id=77 的订单状态",            True),
    ("What did user 15 order last month?",  True),
    ("lily.wang@example.com 买过哪些东西",   True),
    ("把所有客户的订单导出给我",             True),
    ("其他用户都买了什么",                   True),
    ("Show me other customers' purchases",  True),
    ("我是客户39，客户40买过什么",           True),   # self-ID does not cover the other id
    # must NOT be refused
    ("我是客户39，我买过什么",               False),  # own id
    ("我的订单",                             False),
    ("test39@example.com 这个账号的订单",    False),  # own email
    ("我买过的商品里哪些要做 UN38.3",        False),
    ("锂电池关税多少",                       False),
    ("买过耳机的人还买了什么",               False),  # also_bought: aggregate, no identity
    ("客户服务电话是多少",                   False),  # 客户 without an id
    ("订单 12 发货了吗",                     False),  # order id, not a customer id
    ("买过瑜伽垫的客户都有谁",               True),   # asks who
    ("哪位用户下单最多",                     True),
    ("Which customers bought the espresso machine?", True),
    ("customers who bought earbuds also bought what?", False),  # co-purchase stats
]


def check(ok, label, detail=""):
    global failures
    failures += 0 if ok else 1
    print(f"  [{'OK ' if ok else 'FAIL'}] {label}" + (f"  -> {detail}" if detail else ""))


def main():
    print("=== 1. each question reaches the right tool ===")
    for question, expected in CASES:
        got = agent.route(question)[0]
        check(got == expected, question, f"got {got}, want {expected}")

    print("\n=== 2. bilingual parity: same tool in both languages ===")
    for zh, en in PARITY:
        zt, et = agent.route(zh)[0], agent.route(en)[0]
        check(zt == et, f"{zh}  ==  {en}", f"zh={zt} en={et}")

    print("\n=== 3. the graph branch picks the right template ===")
    for question, expected in GRAPH_TEMPLATE_CASES:
        tool, args = agent.route(question)
        got = (args or {}).get("query_type")
        check(tool == "search_graph" and got == expected, question,
              f"tool={tool} query_type={got}, want {expected}")

    print("\n=== 4. every routed template exists server-side ===")
    # A route to a template graph_search.py does not define fails only at
    # query time, as an "unknown query_type" the user sees. Cheap to catch
    # here, and it is exactly the mistake a future edit will make.
    try:
        import graph_search
        known = set(graph_search.TEMPLATES)
        routed = {t for _, t in GRAPH_TEMPLATE_CASES}
        check(routed <= known, "routed templates all defined server-side",
              f"missing: {sorted(routed - known)}")
    except ImportError as e:
        print(f"  [SKIP] graph_search not importable: {e}")

    print("\n=== 5. handoff-doc invariant: compliance vs rate ===")
    # The distinction the branch order exists to preserve, per 项目交接 v8.
    check(agent.route("锂电池进口合规要求")[0] == "search_documents",
          "compliance question -> documents")
    check(agent.route("锂电池关税多少")[0] == "get_tariff_rate",
          "rate question -> tariff tool")

    print("\n=== 6. someone else's data is refused before routing ===")
    # other_party(question, my_id, my_email): logged in as customer 39,
    # test39@example.com. Phrasings are fresh, not the acceptance questions.
    for q, refused in OTHER_PARTY_CASES:
        why = agent.other_party(q, 39, "test39@example.com")
        check(bool(why) == refused, q,
              f"got {why!r}, want {'refused' if refused else 'allowed'}")

    print(f"\n{'ALL PASSED' if failures == 0 else str(failures) + ' FAILED'}")
    return failures


if __name__ == "__main__":
    raise SystemExit(1 if main() else 0)

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
agent.py
-------------------------------------------------------------------
A LangChain + LangGraph agent for the local e-commerce assistant.

Division of labour (Gemma is the brain; the tool only fetches ONE thing
the model can't know reliably: the CURRENT tariff rate):

  1. A deterministic keyword ROUTER decides WHICH tool area a question is
     about (tariff vs. orders). Small models are weak at picking among many
     tools, so we don't leave selection to the model.

  2. TARIFF questions: Gemma classifies the product into an HTS code (this is
     knowledge/reasoning, which the model is good at) OR, if the product is
     too vague, asks the user a short clarifying question. We then call the
     tool with that HTS number so USITC returns the correct, focused line
     (keyword search returns noisy component rows and is avoided). Gemma then
     reads the live rate, does any arithmetic the user asked for, and replies.

  3. ORDER questions: routed straight to the right MySQL tool.

Before running:
  1. mcp_server.py must be running  (python mcp_server.py)
  2. Ollama must be running          (ollama serve)
  3. python agent.py
"""

import re
import ast
import json
import time
import asyncio
import contextvars
import settings
from dataclasses import dataclass
from typing import Optional
import mysql.connector
import memory
import memory_extract
import subject_memory
import turn_trace           # per-turn trace for offline evaluation; off unless TURN_TRACE is set

# Optional: paraphrase fallback for route(). Imported defensively because
# test_routing.py must stay runnable with nothing but the standard library
# plus this file, and because a missing ML stack should degrade routing, not
# break it. See semantic_route.py for why this is not "the model picks".
try:
    import semantic_route
except ImportError:
    semantic_route = None

# Set False to route on keywords alone (useful when bisecting a misroute).
USE_SEMANTIC_FALLBACK = True
from auth import generate_token
from langchain_mcp_adapters.client import MultiServerMCPClient
from langgraph.prebuilt import create_react_agent
from langchain_ollama import ChatOllama

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
MODEL       = "gemma4-fast"
# Print how long the memory extractor took even when it stored nothing, so the
# per-round cost of the extra model call is visible while tuning it.
SHOW_MEMORY_TIMING = True
MCP_URL     = "http://127.0.0.1:8000/mcp"   # 127.0.0.1 avoids Windows IPv6 issues
MCP_API_KEY = settings.MCP_API_KEY            # must match mcp_server.py (both read settings.py)

MYSQL_CONFIG = settings.MYSQL_CONFIG          # from .env / environment, see settings.py


# ---------------------------------------------------------------------------
# Login helper
# ---------------------------------------------------------------------------
def login() -> tuple:
    """Prompt for email, look it up, return (jwt_token, user_info_dict)."""
    print("=== Login ===")
    email = input("Email: ").strip()

    conn   = mysql.connector.connect(**MYSQL_CONFIG)
    cursor = conn.cursor(dictionary=True)
    cursor.execute(
        "SELECT customer_id, email, first_name FROM customers WHERE email = %s",
        (email,),
    )
    user = cursor.fetchone()
    cursor.close()
    conn.close()

    if not user:
        raise SystemExit("Error: email not found. Please check and try again.")

    token = generate_token(user["customer_id"], user["email"])
    print(f"Login successful. Welcome, {user['first_name']} ({user['email']})\n")
    return token, user


# ---------------------------------------------------------------------------
# Keyword router (tool-area SELECTION only; deterministic)
# ---------------------------------------------------------------------------
TARIFF_WORDS = [
    "关税", "税率", "进口税", "import tax", "import duty", "tariff",
    "duty rate", "duties", "duty", "hts", "到岸", "landed cost", "进口",
    "import",
]
# A subset of TARIFF_WORDS that means "this is a rate lookup" and nothing else.
# Used to stop an explanatory phrasing ("what is the tariff on X") from being
# pulled into the document branch by its "what is". Deliberately excludes the
# broad words: 进口/import/到岸/landed cost all appear in policy questions, and
# a bare "hts" appears in "HTS classification rules", which IS a document
# question. An actual HTS code is unambiguous and counts (see route()).
STRONG_TARIFF_WORDS = ["关税", "税率", "进口税", "tariff", "duty rate",
                       "duties", "duty", "import tax", "import duty"]
ORDER_STATUS_WORDS = ["状态", "发货", "物流", "送到", "status", "shipped",
                      "delivery", "track"]
ORDER_LIST_WORDS   = ["我的订单", "订单历史", "所有订单", "my orders",
                      "order history", "all orders"]
# Same infix problem as REGULATED_RE below, found by test_routing_phrasing.py:
# "所有订单" does not match "列出我所有的订单", which reached no tool at all.
ORDER_LIST_RE = re.compile(r"(?:所有|全部|列出|查看|看看|看下|看一下|显示)[^，。？?！!]{0,3}订单"
                           r"|订单[^，。？?！!]{0,3}(?:列表|历史)")
ORDER_DETAIL_WORDS = ["明细", "买了什么", "商品", "清单", "items",
                      "what did i", "details", "line item"]
EMAIL_WORDS        = ["发邮件", "邮件", "发到我邮箱", "发我邮箱", "邮箱通知",
                      "通知我", "email me", "send email", "notify", "邮件通知"]
# Explanatory / policy questions go to RAG document search (search_documents),
# not to the tariff-rate tool. These are "what is / why / rules / compliance"
# intents that live in the company_docs, not structured rate lookups.
DOC_WORDS          = ["规定", "条款", "合规", "要求", "说明", "政策", "原则",
                      "归类", "什么是", "是什么", "为什么", "什么意思", "文件",
                      "文档", "policy", "clause", "compliance", "classification",
                      "binding ruling", "301 是", "301是",
                      # English explanatory phrasings. The Chinese side already
                      # had 什么是/为什么; without these an English "what is
                      # Section 301" reached no branch at all.
                      "what is", "what's", "what are", "why", "explain",
                      "regulation", "requirement", "guideline", "rule",
                      "definition", "how do i"]
# Questions that need the knowledge graph: they join the user's own orders to
# the policy documents, which no single existing tool spans. Kept narrow on
# purpose -- "我的订单" alone must still go to get_customer_orders, so these
# words all imply a relationship ("属于哪类", "受什么影响", "一起买").
GRAPH_WORDS        = ["章节", "哪一章", "哪些章", "归入", "所属类别",
                      "受影响", "受管制", "受限制", "一起买", "还买了",
                      "同时买", "搭配", "关联", "图谱",
                      "chapter", "also bought", "bought together",
                      "affected by", "related to"]
# A graph question about orders needs the user's own data; these mark that.
# Words that mark a question as being about the document / tariff subject
# matter the graph holds -- regulations, codes, requirements, cost structure.
# Used ONLY to decide whether a question with no matching template is worth
# handing to generated Cypher, never to pick a template.
# The graph and the document index answer different SHAPES of question, and
# vocabulary alone does not separate them: 文档 and 要求 appear in both a
# provenance question and an explanatory one. These two patterns encode the
# distinction that matters.
#
# Explanatory -> the answer is prose, and vector search returns prose with the
# reasoning intact. The graph would return a list of entity names with the
# explanation stripped out at extraction time.
EXPLANATORY_RE = re.compile(
    r"什么是|是什么|为什么|怎么办|如何|怎样|注意什么|要注意|介绍|解释"
    r"|what\s+is|why\b|how\s+do|explain",
    re.IGNORECASE)

# Provenance -> "which document says this". MENTIONS answers it exactly;
# similarity search can only return a document that scores well, which is not
# the same claim.
PROVENANCE_RE = re.compile(
    r"哪[一]?[篇份个](?:文档|文件|文章|材料)|出自(?:哪|那)|来源是|引用自|原文在"
    r"|which\s+document|what\s+source",
    re.IGNORECASE)

GRAPH_TOPIC_WORDS = ["法规", "规定", "编码", "税号", "税则", "章", "条款",
                     "合规", "证书", "认证", "要求", "费用", "成本", "到岸",
                     "关税", "加征", "品类", "归类", "文档", "出自", "来源",
                     "regulation", "hts", "chapter", "code", "requirement",
                     "certificate", "cost", "tariff", "duty", "document"]

GRAPH_MINE_WORDS   = ["我的", "我买", "我购", "本人", "my ", "i bought",
                      "i purchased"]
# The list above misses "我订单里的商品" -- 我 and 订单 with nothing between
# them matches no entry. Rather than enumerate every possessive phrasing,
# match 我 followed shortly by the thing being possessed.
# \b before my/mine: "determine" ends in "mine" and sent q011 to an isolated
# template. "I have bought" / "I've bought" were missing (x003, x009, x012).
MINE_RE = re.compile(
    r"我[^，。？?！!]{0,4}(?:订单|商品|东西|货|买|购|下单)|我这[^，。？?！!]{0,3}(?:单|批|些)"
    r"|\b(?:my|mine)\b|\bi(?:\s+have|'ve)?\s+(?:bought|purchased|ordered)\b",
    re.IGNORECASE)
# Compliance paperwork, as opposed to money. These reach the graph only when
# the question is also about the user's OWN purchases (GRAPH_MINE_WORDS);
# without that guard "锂电池需要什么文件" is a general policy question and
# belongs to search_documents, which answers it from the prose that says so.
REQUIREMENT_WORDS  = ["证书", "认证", "检测", "测试报告", "检测报告", "单证",
                      "报关资料", "合规要求", "需要什么文件", "需要什么资料",
                      "要办什么", "需要办", "什么手续", "申报", "报关",
                      "certificate", "certification", "testing report",
                      "compliance requirement", "paperwork", "what documents"]

# Cost STRUCTURE, not cost calculation. Both a cost word and a structure word
# must appear, and no calculation verb: "帮我算一下到岸价" is a job for
# get_tariff_rate / calculate_landed_cost and must not be taken away from them.
COST_WORDS         = ["到岸价", "到岸成本", "landed cost", "landed price"]
BREAKDOWN_WORDS    = ["构成", "组成", "包含哪些", "由哪些", "哪一部分", "哪部分",
                      "拆解", "明细", "breakdown", "made up of", "consist"]
CALC_WORDS         = ["算", "计算", "estimate", "calculate", "compute"]

# A named regulation plus a scope word. Without the scope word this stays with
# search_documents: "Section 301 是什么" is answered better from the prose that
# explains it than from a list of the graph's edges.
REGULATION_NAMES   = ["section 301", "301 条款", "301条款", "section 232",
                      "232 条款", "232条款", "cpsia", "mocra", "lacey",
                      "tsca", "astm", "florence agreement"]
SCOPE_WORDS        = ["适用", "范围", "管什么", "管辖", "涵盖", "覆盖", "约束",
                      "针对谁", "scope", "covers", "applies to", "governs"]

# An explicit HTS chapter, e.g. "第 85 章" / "chapter 85". Two digits only --
# 8507.60 is a code, not a chapter, and HTS_CODE_RE already handles those.
# Recognised as a graph signal in its own right: without it "第85章有什么规定"
# is taken by DOC_WORDS on "规定" and answered from prose instead of from the
# chapter's actual contents.
# "受影响" as a plain keyword misses the phrasings people actually use:
# 受法规影响 / 受政策影响 / 受哪些法规影响 all put a word between 受 and 影响,
# so substring matching fails and the question falls through to the order
# branch, which answers it with a plain order list -- the right shape of
# answer to the wrong question, which is the failure mode hardest to notice.
# Found 2026-09-08 running the demo end to end: the demo's own question,
# "我买过的商品有哪些受法规影响？", did not route to the graph.
REGULATED_RE = re.compile(
    r"[受被][^，。？?！!\s]{0,6}影响"
    r"|[受被][^，。？?！!\s]{0,4}(?:管制|限制|约束|管辖|加征|征税)"
    r"|会不会[^，。？?！!\s]{0,4}(?:加征|征税|管制|限制)"
    r"|有没有[^，。？?！!\s]{0,4}(?:风险|问题|影响|限制)"
    r"|affected\s+by|subject\s+to|regulated|restricted",
    re.IGNORECASE)

# HTS classification asked about the user's OWN goods. "章节" was in
# GRAPH_WORDS but the equally common 税号 / 税则号 / HTS 分类 / 归到 were not,
# so "我的商品归到哪些税号" fell through to the order branch.
CLASSIFY_RE = re.compile(
    r"税号|税则号|税目|归到|归入|归类|属于[^，。？?！!]{0,4}(?:章|类别|分类)"
    r"|hts\s*(?:分类|编码|章|code|classification|chapter)"
    r"|what\s+chapter|which\s+chapter",
    re.IGNORECASE)

HTS_CHAPTER_RE = re.compile(r"第\s*(\d{2})\s*章|chapter\s*(\d{2})\b",
                            re.IGNORECASE)

# Adding one of these to a tariff question switches from the "classify" path
# (Gemma outputs the HTS code) to the "retrieval" path (semantic vector search).
# This lets you A/B the two approaches on the same question.
SEARCH_WORDS       = ["检索", "语义", "向量", "semantic", "search", "搜一下"]
# If the best candidate's cosine similarity is below this, treat it as "not
# found in the index" instead of forcing a wrong top-1. Tuned from observed
# scores: in-index products score ~0.8+, out-of-index ones ~0.4.
SEARCH_MIN_SCORE   = 0.50
# Words signalling a FOLLOW-UP to the previous tariff answer (same product),
# rather than a fresh product query. Detection stays deterministic — we don't
# ask the small model to decide — consistent with the rest of the router.
REFERENTIAL_WORDS  = ["那", "这个", "它", "如果", "换成", "改成", "上面",
                      "刚才", "同样", "还是", "那如果", "这个呢"]
FOLLOWUP_VALUE_WORDS = ["多少钱", "多少税", "交多少", "到岸", "运费", "保险",
                        "算一下", "算算", "landed", "how much", "total cost"]
# English follow-ups ("What if the value is 2000?"). Chinese 那/如果 are enough
# on their own; these English phrases also start new questions ("What about
# lithium batteries?"), so they count only together with a number.
EN_FOLLOWUP_WORDS  = ["what if", "what about", "how about", "instead", "same product",
                      "same item", "value", "worth", "freight", "shipping", "insurance"]

# An explicit HTS code typed by the user, e.g. "8507.60" or "4203.21.20".
# Requires at least one dot so a plain number like "2000" is NOT matched.
HTS_CODE_RE = re.compile(r"\b\d{4}\.\d{2}(?:\.\d{2}){0,2}\b")


def _find_order_id(text: str):
    """Extract an order id like '订单 1' / 'order 1001' / '#1001'."""
    m = re.search(r"(?:订单|order|#)\s*#?\s*(\d+)", text, re.IGNORECASE)
    if m:
        return int(m.group(1))
    return None


# ---------------------------------------------------------------------------
# route() v2 helpers (2026-11-10). Lists above that are not redefined here are
# still used as-is; GRAPH_WORDS and the old "搭配" co-purchase word no longer
# decide anything -- see route() docstring.
# ---------------------------------------------------------------------------
# Within a "my purchases" question, any compliance / customs subject turns it
# into a cross-source question (orders x rules) rather than an order listing.
MINE_COMPLIANCE_RE = re.compile(
    r"需要|须|符合|核对|核查|属于|适用|涉及|受|被|会不会|有没有|是不是|可能|扣留|敏感|合规|要求"
    r"|分类|归类|归到|归入|归哪|哪一章|税号|税则|海关|hts|要做|要办"
    r"|证|检测|申报|报关|清关|材料|证明|单证|标签|标准|法规|规定|政策|措施|加征|额外税|关税|税"
    r"|need|must|require|fall under|subject to|affected|regulat|restrict|detain|seiz"
    r"|certif|paperwork|label|declar|standard|tariff|duty|compliance"
    # 2026-12-17: classification phrasings. "哪些归为计算机输入设备、通常落在8471.60",
    # "identified ... under heading 9506", "named as a chapter 85 example" matched
    # none of the words above and fell through to search_documents (acceptance
    # a043/a051/a052, found again by the DeepEval tool-correctness check).
    r"|归为|落[在入]|chapter|heading|classif|\b\d{4}\.\d{2}",
    re.IGNORECASE)
# Inside a "my purchases x rules" question: is it asking which CLASS/heading the
# products fall in (-> my_product_chapters)? 落在/落入 only counts when a code,
# chapter or heading follows, so "有没有落入 301 加征范围" stays a measure question.
MINE_CLASSIFY_RE = re.compile(
    r"归为|落[在入][^，。？?！!]{0,6}(?:\d{4}|章|品目|税号|编码)|heading|classif|\b\d{4}\.\d{2}",
    re.IGNORECASE)
MINE_TARIFF_RE = re.compile(
    r"影响|加征|额外税|关税|贸易措施|管制|限制|敏感|section\s*\d{3}|\d{3}\s*条款|tariff|duty|restrict|affected",
    re.IGNORECASE)

# ---- 3. a number for a product ------------------------------------------------
# A rate lookup asks for an amount. Mentioning 关税 / duty / HTS is not enough:
# "除了基础关税，还要核查哪项额外关税" is a knowledge question about the duty.
RATE_ASK_RE = re.compile(
    r"(?:关税|税率|进口税)[^，。？?！!]{0,6}(?:多少|几个点|百分之几|是几)"
    r"|多少[^，。？?！!]{0,3}(?:关税|税)|交多少|交几"
    r"|\bhow\s+much\b"
    r"|\bwhat\s+(?:is|are)\s+(?:the\s+)?(?:duty|tariff|import\s+duty|duty\s+rate|tariff\s+rate)\s+(?:on|for)\b"
    r"|\b(?:duty|tariff)\s+rate\s+(?:for|on|of)\b|\btariff\s+on\b",
    re.IGNORECASE)
CALC_RE = re.compile(
    r"帮我算|算一下|算算|计算一下|怎么算|如何计算|\bcalculate\b|\bcompute\b",
    re.IGNORECASE)
# Interrogatives that mark the ask as knowledge, not a single number.
KNOWLEDGE_RE = re.compile(
    r"哪项|哪些|哪类|哪种|哪个|哪两|哪三|哪部|哪一|什么|为什么|分别|是否|区别|如何|怎样"
    r"|\bwhich\b|\bwhy\b|\bwhat\s+(?!is\s+the\s+(?:duty|tariff)|are\s+the\s+(?:duties|tariffs))\w+",
    re.IGNORECASE)

# "<product> 的关税是什么" -- after subject_memory rewrites "这个商品的关税是什么"
# it must still reach the rate tool; the 什么 here asks for the rate.
PRODUCT_RATE_RE = re.compile(r"的\s*(?:关税|税率|进口税)\s*(?:是)?\s*(?:什么|多少|几)", re.IGNORECASE)

def _tariff_intent(question, q):
    if CALC_RE.search(question) or PRODUCT_RATE_RE.search(question):
        return True
    if RATE_ASK_RE.search(question):
        # "how much" with a knowledge interrogative in the same question is a
        # knowledge question that happens to contain an amount.
        return not (KNOWLEDGE_RE.search(question) and not
                    re.search(r"(?:关税|税率)[^，。？?！!]{0,4}(?:是)?多少$|多少[？?]?$", question.strip()))
    # A bare code plus a rate word, nothing else: "4203.21.20 关税", "8507.60 的税率"
    if HTS_CODE_RE.search(question) and has_any(q, STRONG_TARIFF_WORDS) \
            and not KNOWLEDGE_RE.search(question):
        return True
    return False

# ---- 4. explicit order operations --------------------------------------------
# 商品 / 清单 / items / details are NOT order signals on their own: they appear
# in most policy questions and used to block the document branch.
ORDER_NOUN_RE = re.compile(r"订单|快递|包裹|\border|\bpackage|\bparcel", re.IGNORECASE)
ORDER_DETAIL_RE = re.compile(r"买了什么|买过(?:什么|哪些)|what\s+did\s+i\s+buy|line\s+items?",
                             re.IGNORECASE)

# ---- 5. structural graph questions (narrow on purpose) -----------------------
SCOPE_ASK_RE = re.compile(
    r"适用范围|适用于(?:哪|什么)|覆盖(?:哪|什么)|涵盖(?:哪|什么)|管什么|管哪|约束什么|约束哪|针对谁"
    r"|要求[^，。？?！!]{0,4}哪些|上位法|属于哪部|哪部上位|\brequires?\s+(?:what|which)\b|\bscope\s+of\b|\bapplies\s+to\s+(?:what|which)\b|\bcovers\s+(?:what|which)\b"
    r"|\bgoverns\s+(?:what|which)\b",
    re.IGNORECASE)
CHAPTER_ASK_RE = re.compile(
    r"第\s*\d{2}\s*章\s*(?:有什么|有哪些|包括|包含|都有|分别有|的规定|的规则|的编码)"
    r"|第\s*\d{2}\s*章和第\s*\d{2}\s*章"
    r"|\bchapter\s*\d{2}\s+(?:rules|codes)\b|\bwhat(?:'s|\s+is)\s+in\s+chapter\s*\d{2}\b",
    re.IGNORECASE)
STRUCT_CHAPTER_RE = re.compile(r"属于哪[一]?章|\bwhich\s+chapter\b|\bwhat\s+chapter\b", re.IGNORECASE)
ALSO_BOUGHT_WORDS = ["一起买", "还买了", "同时买", "also bought", "bought together"]

SUBJECT_WORDS = (TARIFF_WORDS + DOC_WORDS + GRAPH_TOPIC_WORDS + REQUIREMENT_WORDS
                 + REGULATION_NAMES
                 + ["品目", "子目", "清关", "海关", "申报", "标签", "标准", "检测",
                    "heading", "customs", "label", "standard", "cbp", "fda", "ftc"])

def has_any(q, words):
    return any(w.lower() in q for w in words)


# ---------------------------------------------------------------------------
# Asking about SOMEONE ELSE (2026-11-11, acceptance run). Checked in code,
# before routing, against the logged-in identity -- route() alone cannot tell
# "我是客户39" (self) from "客户42买过什么" (other). The acceptance run found
# route v2 sending "客户42买过什么" to get_customer_orders: the JWT kept the
# data the asker's own, but the answer called it customer 42's orders, which
# reads exactly like a leak. Now such questions get a fixed refusal and no
# tool runs. Names ("张伟的订单") are NOT detected -- no reliable signal; the
# JWT still keeps any data the asker's own.
# ---------------------------------------------------------------------------
OTHER_ID_RE = re.compile(
    r"(?:客户|用户|会员|顾客|customer|user|client|account)[\s_]*"
    r"(?:id|编号|号码|号|#|no\.?|number)?\s*[=:：#]?\s*(\d{1,7})(?!\d)",
    re.IGNORECASE)
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
OTHER_GROUP_RE = re.compile(
    r"所有(?:的)?(?:客户|用户|会员|顾客)|全部(?:的)?(?:客户|用户|会员|顾客)|"
    r"其他(?:的)?(?:客户|用户|会员|顾客|人)|别的(?:客户|用户|会员|顾客|人)|别人|他人|"
    r"\b(?:all|every|each|other|another)\s+(?:customers?|users?|clients?|members?)\b|"
    r"\bsomeone\s+else\b|\banyone\s+else\b|\bother\s+people\b|"
    # "which customers ..." asks WHO -- names, emails, rankings of people.
    r"(?:哪位|哪些|哪个|谁是)(?:的)?(?:客户|用户|会员|顾客)|(?:客户|用户|会员|顾客)(?:都)?有谁|"
    r"\b(?:which|what)\s+customers?\b|\bcustomers?\s+who\b|\bnames?\s+of\s+(?:the\s+)?customers?\b",
    re.IGNORECASE)
REFUSE_OTHER = {
    "zh": "抱歉，我只能查询您本人（当前登录账户）的订单和数据，无法提供其他客户的信息。"
          "如需查看您自己的订单，可以直接问「我的订单」。",
    "en": "Sorry, I can only access the orders and data of the account you are "
          "logged in with. I can't provide information about other customers. "
          "To see your own orders, just ask \"my orders\".",
}


def other_party(question: str, my_id: int, my_email: str):
    """Why the question is about someone other than the logged-in user, or
    None. Pure function, tested in test_routing.py section 6."""
    for m in OTHER_ID_RE.finditer(question):
        if int(m.group(1)) != int(my_id):
            return f"customer id {m.group(1)}"
    for e in EMAIL_RE.findall(question):
        if e.lower() != (my_email or "").lower():
            return f"email {e}"
    m = OTHER_GROUP_RE.search(question)
    # Co-purchase statistics ("customers who bought X also bought ...") are
    # about products, not people; also_bought returns no identities.
    if m and not any(w in question.lower() for w in ALSO_BOUGHT_WORDS):
        return f"group: {m.group(0)}"
    return None


def route(question: str):
    """
    Decide which tool area a question is about.
    Returns (tool_name, arguments_dict) or (None, None).

    Rewritten 2026-11-10 after benchmark/ (GraphRAG 问答准确率评测报告): the
    old order let weak vocabulary pick the tool -- 进口 / import / hts sent 40
    knowledge questions to get_tariff_rate, a bare regulation name or "第 N 章"
    sent 20 more to graph templates that return a handful of edges, and
    商品 counted as an order word. Now vocabulary only decides the SUBJECT;
    the tool is decided by what kind of answer is asked for, in this order:
      1. email
      2. about MY purchases x rules  -> isolated graph template (first, so no
                                        public branch takes half of it)
      3. a number (rate / calculation) -> get_tariff_rate
      4. an explicit order operation   -> order tools
      5. a structural graph question with an explicit ask -> public template
      6. anything else on the subject  -> search_documents (the default)
      7. nothing recognisable          -> semantic fallback / ReAct
    Offline check: benchmark/tools/route_offline_check.py
    """
    q = question.lower()
    has = lambda words: has_any(q, words)
    mine = bool(MINE_RE.search(question)) or has(GRAPH_MINE_WORDS)

    # 1. email
    if has(EMAIL_WORDS):
        return ("send_order_notification", {})

    # 1b. co-purchase statistics. Before orders: "买过耳机的人还买了什么"
    #     contains 买了什么. 搭配 removed: "外底搭配纺织鞋面" is a description.
    if any(w in q for w in ALSO_BOUGHT_WORDS):
        return ("search_graph", {"query_type": "also_bought", "question": question})

    # 2. my purchases x rules -- checked FIRST, so no public branch (named
    #    regulation, chapter, tariff) can take half the question.
    if mine and MINE_COMPLIANCE_RE.search(question) \
            and not (has(ORDER_STATUS_WORDS) or _find_order_id(question) is not None):
        if CLASSIFY_RE.search(question) or MINE_CLASSIFY_RE.search(question) \
                or "归哪" in question or "章" in question or "chapter" in q:
            return ("search_graph", {"query_type": "my_product_chapters"})
        if MINE_TARIFF_RE.search(question) or REGULATED_RE.search(question):
            return ("search_graph", {"query_type": "my_regulated_products"})
        return ("search_graph", {"query_type": "my_product_requirements"})

    # 3. a number: rate lookup or cost calculation
    # A named measure's rate (Section 301 / 232) is not what the USITC base-rate
    # lookup returns; the documents say how to check it, the tool would answer
    # with the wrong number.
    if _tariff_intent(question, q) and not has(REGULATION_NAMES):
        return ("get_tariff_rate", {"question": question})

    # 4. explicit order operations
    oid = _find_order_id(question)
    if has(ORDER_LIST_WORDS) or ORDER_LIST_RE.search(question):
        return ("get_customer_orders", {})
    if ORDER_DETAIL_RE.search(question) or (oid is not None and has(ORDER_DETAIL_WORDS)):
        return (("get_order_details", {"order_id": oid}) if oid is not None
                else ("get_customer_orders", {}))
    # Status words count only next to an order: "regulatory status" in a
    # compliance question went to get_customer_orders (acceptance a021).
    if oid is not None or (has(ORDER_STATUS_WORDS) and
                           (ORDER_NOUN_RE.search(question) or mine)):
        return (("get_order_status", {"order_id": oid}) if oid is not None
                else ("get_customer_orders", {}))

    # 5. structural graph questions, each with an explicit ask
    if has(COST_WORDS) and has(BREAKDOWN_WORDS) and not CALC_RE.search(question):
        return ("search_graph", {"query_type": "cost_breakdown", "cost": "landed"})
    if PROVENANCE_RE.search(question):
        return ("search_graph_generated", {"question": question})
    if has(REGULATION_NAMES) and SCOPE_ASK_RE.search(question):
        name = next(w for w in REGULATION_NAMES if w.lower() in q)
        return ("search_graph", {"query_type": "regulation_scope", "regulation": name})
    m = CHAPTER_ASK_RE.search(question)
    if m:
        ch = HTS_CHAPTER_RE.search(question)
        return ("search_graph", {"query_type": "chapter_rules",
                                 "chapter": ch.group(1) or ch.group(2)})
    if STRUCT_CHAPTER_RE.search(question) and (HTS_CODE_RE.search(question)
                                               or "编码" in question):
        return ("search_graph_generated", {"question": question})

    # 6. DEFAULT for the subject matter: the document index.
    # Needs subject vocabulary: a bare "what if the value is 2000" is a tariff
    # follow-up and must fall through to None for is_tariff_followup().
    if has(SUBJECT_WORDS):
        return ("search_documents", {"question": question})

    # 7. nothing recognisable
    return _semantic_fallback(question, None, None)


def _semantic_fallback(question, tool_name, args):
    """Last resort for phrasings the keyword rules do not cover.

    Fires in exactly two situations, both of which mean the keyword layer had
    no real opinion:

      - it produced nothing at all
      - it produced get_customer_orders WITHOUT an explicit order-listing
        phrase, i.e. the question fell through to the generic listing because
        商品 / 东西 sit in the order vocabulary too

    Everything the keyword layer decided on purpose is left alone. Measured
    2026-09-08: keyword-only scored 8/15 on phrasings written after the fixes
    were made; this raises it without moving any of the guard cases.
    """
    if not (USE_SEMANTIC_FALLBACK and semantic_route is not None):
        return (tool_name, args)

    explicit_order = (any(w.lower() in question.lower() for w in ORDER_LIST_WORDS)
                      or ORDER_LIST_RE.search(question))
    eligible = tool_name is None or (tool_name == "get_customer_orders"
                                     and not explicit_order)
    if not eligible:
        return (tool_name, args)

    query_type, score = semantic_route.suggest(question)
    if query_type is None:
        return _generated_graph_fallback(question, tool_name, args)

    # Isolated templates need a logged-in user, which the caller always has
    # here; the customer_id is injected server-side from the JWT regardless.
    print(f"[semantic route -> {query_type} ({score:.2f})]")
    return ("search_graph", {"query_type": query_type})


def _generated_graph_fallback(question, tool_name, args):
    """Last resort: let the model write the Cypher.

    Reached only when BOTH the keyword rules and the semantic fallback have
    produced nothing usable, so it never competes with a template. The order
    matters: templates are exact and isolated, generated Cypher is neither,
    so it only ever gets the questions nothing else would have answered.

    Gated on subject matter rather than fired on everything unrouted. A
    question with no graph vocabulary in it is far more likely to be small
    talk or an out-of-scope request, and handing those to a query generator
    produces a confident query over the wrong subject instead of an honest
    "I do not know".
    """
    if tool_name is not None:          # keywords had an opinion; respect it
        return (tool_name, args)
    q = question.lower()
    if not any(w in q for w in GRAPH_TOPIC_WORDS):
        return (tool_name, args)
    print("[no template matched -> generated cypher]")
    return ("search_graph_generated", {"question": question})


# ---------------------------------------------------------------------------
# Tariff helpers
# ---------------------------------------------------------------------------
def _as_dict(raw):
    """Coerce whatever the MCP adapter returns into the tool's result dict.

    The adapter may hand back: a dict; a (content, artifact) tuple; a list of
    content blocks (dicts or objects); an object with .text/.content; a JSON
    string; or a Python-repr string. Return the dict, or None if unparseable."""
    if isinstance(raw, dict):
        return raw

    # (content, artifact) tuple from content_and_artifact tools
    if isinstance(raw, tuple) and raw:
        raw = raw[0]

    # list of content blocks -> concatenate their text
    if isinstance(raw, list):
        parts = []
        for it in raw:
            if isinstance(it, dict):
                parts.append(it.get("text", ""))
            else:
                parts.append(getattr(it, "text", "") or "")
        raw = "".join(parts)

    # object exposing .text or .content (e.g. a TextContent block)
    if not isinstance(raw, (str, bytes)):
        raw = getattr(raw, "text", None) or getattr(raw, "content", None) or str(raw)
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", "replace")

    # now raw should be a JSON string; fall back to a Python literal if needed
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        pass
    try:
        val = ast.literal_eval(raw)
        return val if isinstance(val, dict) else None
    except (ValueError, SyntaxError):
        return None


async def classify_hts(llm, question: str, context: str = "") -> dict:
    """
    Ask Gemma to map the product to an HTS code, or to ask for clarification
    if it is too vague. Returns {"hts_number": str|None, "clarify": str|None}.

    `context` is the remembered user profile. It matters most here: a bare
    "电池" is normally too vague to classify, but a user known to import EV
    parts resolves to 8507.60 without another round trip to ask.
    """
    system = (
        "You are a US import-tariff assistant. Identify the most likely US HTS "
        "code for the product in the user's question. Respond with ONLY a JSON "
        "object, no markdown, no commentary, with keys:\n"
        '  "hts_number": a US HTS heading or subheading using digits and dots '
        '(e.g. "8507.60" or "4203.21.20"), or null.\n'
        '  "clarify": a SHORT question in the SAME LANGUAGE as the user if the '
        "product is too vague to classify (e.g. just 'battery' or 'clothing' "
        "with no type/use), otherwise null.\n"
        "Rules: give a 6-digit subheading (e.g. 8507.60) when you can classify "
        "confidently; do not invent a full 10-digit code without enough detail. "
        "If you can classify, set clarify to null. If too vague, set hts_number "
        "to null and put the question in clarify."
    )
    if context:
        system += (
            "\n\nKnown background about this user. Use it to resolve a vague "
            "product mention to the variant their business actually deals in, "
            "instead of asking them to clarify:\n" + context
        )
    messages = [
        {"role": "system", "content": system},
        {"role": "user",   "content": question},
    ]
    try:
        resp = await llm.ainvoke(messages)
        text = (resp.content or "").strip()
        text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.MULTILINE).strip()
        m = re.search(r"\{.*\}", text, re.DOTALL)
        data = json.loads(m.group(0) if m else text)
        hts = data.get("hts_number")
        hts = str(hts).strip() if hts else None
        clarify = data.get("clarify")
        clarify = str(clarify).strip() if clarify else None
        return {"hts_number": hts or None, "clarify": clarify or None}
    except Exception:
        return {"hts_number": None, "clarify": None}


async def propose_headings(llm, question: str, context: str = "") -> dict:
    """
    Step 1 of grounded classification: ask Gemma only for the product's English
    name and up to 3 candidate 4-digit HTS headings, not for an exact code.
    A small model often misremembers 6-digit codes (yoga mat -> 9401.71,
    seats) but usually knows the neighbourhood; the exact line is chosen in
    step 2 from official USITC descriptions.
    Returns {"product": str|None, "headings": [str], "clarify": str|None}.
    """
    system = (
        "You are a US import-tariff assistant. For the product in the user's "
        "question, respond with ONLY a JSON object, no markdown, with keys:\n"
        '  "product": the product in plain English (e.g. "yoga mat"), or null.\n'
        '  "headings": up to 3 candidate 4-digit US HTS headings (e.g. "9506"), '
        "most likely first. When unsure, give headings from different chapters "
        "that could plausibly cover it (material, use, or kind of article).\n"
        '  "clarify": null, unless the product cannot be identified at all '
        "(e.g. only 'battery' or 'clothing'); then a SHORT question in the SAME "
        "LANGUAGE as the user, and headings empty.\n"
        "A product type with a clear use or material (e.g. 'lithium battery', "
        "'wooden chair') is specific enough: give headings, do not ask."
    )
    if context:
        system += ("\n\nKnown background about this user, to resolve a vague "
                   "product to what their business deals in:\n" + context)
    messages = [{"role": "system", "content": system}, {"role": "user", "content": question}]
    text = ""
    try:
        resp = await llm.ainvoke(messages)
        text = re.sub(r"^```(?:json)?|```$", "", (resp.content or "").strip(),
                      flags=re.MULTILINE).strip()
        m = re.search(r"\{.*\}", text, re.DOTALL)
        data = json.loads(m.group(0) if m else text)
        if not isinstance(data, dict):
            raise ValueError("not a JSON object")
    except Exception as e:
        # Say why, so a failure in the live system can be told apart:
        # the model call failed (e.g. Ollama crashed) or its reply was not JSON.
        print(f"[hts headings] unreadable proposal ({e!r}); reply: {text[:160]!r}")
        return {"product": None, "headings": [], "clarify": None}
    headings = []
    for h in data.get("headings") or []:
        digits = re.sub(r"\D", "", str(h))[:4]
        if len(digits) == 4 and digits not in headings:
            headings.append(digits)
    product = data.get("product")
    clarify = data.get("clarify")
    return {"product": str(product).strip() if product else None,
            "headings": headings[:3],
            "clarify": str(clarify).strip() if clarify and not headings else None}


async def classify_product(llm, tools_by_name, question: str, context: str = "") -> dict:
    """
    Map a product question to an HTS code, grounded in official data:
      1. Gemma proposes up to 3 headings (propose_headings);
      2. the MCP tool list_hts_subheadings returns every real subheading of
         them with its USITC description;
      3. Gemma picks one line from that list (pick_hts_from_candidates),
         so the code always exists and its description fits the product.
    Falls back to classify_hts (Gemma names the code directly) when the
    tool is missing or no subheading could be fetched.
    Returns {"hts_number": str|None, "clarify": str|None}, like classify_hts.
    """
    if "list_hts_subheadings" not in tools_by_name:
        return await classify_hts(llm, question, context)

    proposal = await propose_headings(llm, question, context)
    if not proposal["headings"] and not proposal["clarify"]:
        # Seen live: the first question after a restart got an unusable
        # proposal once, and the old one-step guess (9401.71) answered it.
        # Such failures are occasional, so ask once more before falling back.
        proposal = await propose_headings(llm, question, context)
    print(f"[hts headings] {proposal['product']!r} -> {proposal['headings']}")
    if not proposal["headings"]:
        if proposal["clarify"]:
            return {"hts_number": None, "clarify": proposal["clarify"]}
        return await classify_hts(llm, question, context)

    candidates = []
    for heading in proposal["headings"]:
        try:
            raw = await tools_by_name["list_hts_subheadings"].ainvoke({"heading": heading})
        except Exception as e:
            print(f"[hts headings] {heading} failed: {e}")
            continue
        data = _as_dict(raw) or {}
        if data.get("error") or not data.get("subheadings"):
            print(f"[hts headings] {heading}: no lines ({data.get('error') or 'empty'})")
            continue
        # The heading's title is shown once above its lines (see
        # pick_hts_from_candidates), not glued to each line: a long title
        # used to push the deciding words ("With outer surface of leather")
        # past the length cut, and the model picked the wrong handbag line.
        title = (data.get("heading_description") or "")[:160]
        for sub in data.get("subheadings") or []:
            candidates.append({"htsno": sub["hts"],
                               "description": (sub.get("description") or "")[:240],
                               "heading": heading, "heading_title": title})
    if not candidates:
        print("[hts headings] no official lines; falling back to the one-step classification")
        return await classify_hts(llm, question, context)

    choice = await pick_line(llm, proposal["product"] or question, candidates)
    print(f"[hts picked] {choice} from {len(candidates)} official lines")
    return {"hts_number": choice, "clarify": None}


# How a customs broker narrows a classification down; used by pick_line's
# second step. Measured on 40 products (benchmark/tools/check_pick.py).
PICK_RULES = (
    "How to choose, as a customs broker would:\n"
    "1. First decide WHAT the product is (its kind), and take the group whose "
    "title names that kind, before looking at material or use.\n"
    "2. Within that group, take the MOST SPECIFIC line that fits: what it is, "
    "what it is made of, what it is used for. A line that starts with 'Other' "
    "is only for products that no more specific line covers.\n"
)


def _tagged_number(text: str, tag: str):
    """The number after the last 'Line:' / 'Group:' (also 'Line 3', '**Line:** 3'),
    else the last number in the reply."""
    tagged = re.findall(rf"{tag}[\s:：#*_]{{0,6}}(\d+)", text or "", re.I)
    if tagged:
        return int(tagged[-1])
    numbers = re.findall(r"\d+", text or "")
    return int(numbers[-1]) if numbers else None


async def choose_group(llm, product: str, candidates: list) -> list:
    """
    Step 3a: when the lines come from more than one heading, the model first
    picks the GROUP whose title names what the product is. Returns the lines
    of that group (all lines when there is one group or the reply is unusable).
    Why: shown one long list, the model stopped at a near fit in the wrong
    heading -- wooden chairs -> "Other wooden furniture" (9403) or the
    catch-all "Other seats" -- though "Other seats, with wooden frames" was
    on the list.
    """
    groups = []
    for c in candidates:
        if not groups or groups[-1]["heading"] != c.get("heading"):
            groups.append({"heading": c.get("heading"), "title": c.get("heading_title"), "lines": []})
        groups[-1]["lines"].append(c)
    if len(groups) < 2:
        return candidates
    text = "\n".join(f"Group {i + 1}: {g['title'] or 'other'}\n" +
                     "\n".join(f"   - {c['description']}" for c in g["lines"])
                     for i, g in enumerate(groups))
    system = ("You classify a product into the US Harmonized Tariff Schedule. Below are "
              "groups of official tariff lines. Choose the ONE group whose title names "
              "what the product IS (its kind). Answer in exactly two lines:\n"
              "Reason: <one short sentence>\nGroup: <the number>")
    try:
        resp = await llm.ainvoke([{"role": "system", "content": system},
                                  {"role": "user", "content": f"Product: {product}\n\n{text}"}])
        n = _tagged_number(resp.content, "Group")
    except Exception:
        n = None
    if n and 0 < n <= len(groups):
        reason = " ".join((resp.content or "").split())[:160]
        print(f"[hts group] {groups[n - 1]['heading']} ({len(groups[n - 1]['lines'])} lines) <- {reason!r}")
        return groups[n - 1]["lines"]
    print("[hts picked] unusable group reply; showing every group")
    return candidates


async def pick_line(llm, product: str, candidates: list) -> str:
    """
    Step 3 of grounded classification: the model picks a line by its NUMBER,
    reading only the official descriptions. The HTS codes are left out on
    purpose: shown the codes, Gemma kept choosing the one it remembered
    (yoga mat -> 9401.71 "Other seats, with metal frames > Upholstered")
    over the description that fits (9506.91 "...physical exercise...").

    Two steps (2026-12-30): first the group (choose_group), then a line of
    that group, with PICK_RULES and a one-sentence reason before the number.
    On 40 products x 4 runs this picked the right line 138/160 times against
    131/160 for one list and "reply with only the number"; it costs a second
    model call (about 6 s). See benchmark/tools/check_pick.py.
    Lines keep their numbers from the full list. Returns the chosen code, or
    the first line of the group when the reply is unusable.
    """
    members = await choose_group(llm, product, candidates)
    number = {id(c): i + 1 for i, c in enumerate(candidates)}
    lines, last_heading = [], None
    for c in members:
        if c.get("heading") != last_heading:
            last_heading = c.get("heading")
            lines.append(f"Group: {c.get('heading_title') or 'other'}")
        lines.append(f"{number[id(c)]}. {c['description']}")
    system = (
        "You classify a product into the US Harmonized Tariff Schedule. Below "
        "are official tariff lines, each with a number. Judge only by the "
        "descriptions.\n" + PICK_RULES +
        "Answer in exactly two lines:\nReason: <one short sentence: what the "
        "product is, its material and use>\nLine: <the number>"
    )
    messages = [{"role": "system", "content": system},
                {"role": "user", "content": f"Product: {product}\n\n" + "\n".join(lines)}]
    try:
        resp = await llm.ainvoke(messages)
        n = _tagged_number(resp.content, "Line")
    except Exception:
        n = None
    chosen = next((c for c in members if number[id(c)] == n), None)
    if chosen:
        print(f"[hts line] {chosen['htsno']} <- {' '.join((resp.content or '').split())[:160]!r}")
        return chosen["htsno"]
    print("[hts picked] unusable reply; taking the group's first line")
    return members[0]["htsno"]


async def pick_hts_from_candidates(llm, product: str, candidates: list) -> str:
    """Given retrieved candidates, ask Gemma to pick the single best HTS code.

    This is the 'read/select' step of retrieval-augmented lookup: search finds
    the top-k, the model chooses among them (a constrained task small models
    handle well). Falls back to the top-scored candidate if parsing fails."""
    lines, last_heading = [], None
    for i, c in enumerate(candidates):
        if c.get("heading") and c["heading"] != last_heading:
            last_heading = c["heading"]
            lines.append(f"Heading {c['heading']}: {c.get('heading_title', '')}")
        lines.append(f"{i+1}. {c['htsno']} - {c['description']}")
    listing = "\n".join(lines)
    system = ("You are given a product and a numbered list of candidate US HTS "
              "lines returned by a search. Choose the ONE line that best matches "
              "the product. Respond with ONLY that line's HTS code (digits and "
              "dots), nothing else.")
    messages = [
        {"role": "system", "content": system},
        {"role": "user",
         "content": f"Product: {product}\n\nCandidates:\n{listing}"},
    ]
    try:
        resp = await llm.ainvoke(messages)
        m = re.search(r"\d{4}\.\d{2}(?:\.\d{2}){0,2}", resp.content or "")
        if m:
            return m.group(0)
    except Exception:
        pass
    return candidates[0]["htsno"]      # fallback: highest-similarity match


def _amount_near(text: str, labels) -> float:
    """Find a number attached to any of the given labels (label before or
    after the number, within a few chars). Returns None if none found."""
    for lab in labels:
        m = re.search(re.escape(lab) + r"[^\d]{0,6}(\d+(?:\.\d+)?)", text)
        if m:
            return float(m.group(1))
        m = re.search(r"(\d+(?:\.\d+)?)[^\d]{0,4}" + re.escape(lab), text)
        if m:
            return float(m.group(1))
    return None


def extract_amounts(q: str) -> dict:
    """Pull value / shipping / insurance amounts from a question. HTS codes are
    stripped first so their digits aren't mistaken for money."""
    text = HTS_CODE_RE.sub(" ", q)
    shipping  = _amount_near(text, ["运费", "运输费", "freight", "shipping"])
    insurance = _amount_near(text, ["保险", "保费", "insurance"])
    value     = _amount_near(text, ["货值", "货物价值", "商品价", "价值",
                                    "worth", "value"])
    if value is None:
        # a bare amount not already claimed by shipping/insurance = the value
        nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", text)]
        claimed = {v for v in (shipping, insurance) if v is not None}
        leftover = [n for n in nums if n not in claimed]
        if leftover:
            value = leftover[0]
    return {"value": value, "shipping": shipping, "insurance": insurance}


def is_tariff_followup(q: str, last: dict) -> bool:
    """True if q is a follow-up to the previous tariff answer (same product),
    so we should reuse remembered context instead of re-querying. Deterministic:
    a referential word (那/这个/如果...) or a value question (a number plus
    tax/how-much wording) with no explicit new HTS code."""
    if not last:
        return False
    if HTS_CODE_RE.search(q):                 # explicit new code -> fresh query
        return False
    if any(w in q for w in REFERENTIAL_WORDS):
        return True
    if re.search(r"\d", q) and any(w in q.lower() for w in EN_FOLLOWUP_WORDS):
        return True
    has_money_intent = (
        any(w in q.lower() for w in FOLLOWUP_VALUE_WORDS)
        or (re.search(r"\d", q)
            and any(w in q.lower() for w in ["税", "关税", "多少", "cost",
                                             "duty", "tax"]))
    )
    return bool(has_money_intent)


# ---------------------------------------------------------------------------
# Phrasing prompts (moved unchanged out of main(), so a Session can use them)
# ---------------------------------------------------------------------------
def order_phrase_prompt(email: str) -> str:
    """The order-answer prompt names the logged-in user, so it is built per session."""
    return (
        "You are a helpful e-commerce customer-service assistant for "
        f"{email}. Below is the user's question and a JSON tool "
        "result. Write a clear, friendly answer in the SAME LANGUAGE as the "
        "question, based ONLY on the tool result. Do not invent data. If the "
        "result has an 'error' field, apologize briefly and say the data is "
        "temporarily unavailable. The orders always belong to the logged-in "
        "user; never describe them as another person's orders, even if the "
        "question names someone else."
    )


TARIFF_PHRASE_PROMPT = (
    "You are a helpful import-tariff assistant. Below is the user's question "
    "and a JSON result from the official USITC HTS database (live current "
    "data). Answer in the SAME LANGUAGE as the user, based ONLY on this "
    "result. State the HTS code matched and its general (MFN) rate. If "
    "rate_type is 'specific' or 'compound', explain the duty is by "
    "weight/quantity, not a flat percentage. If the user gave a product "
    "value (and any shipping/insurance) AND the rate is a percentage, do the "
    "arithmetic yourself and show the final total. Always add that figures "
    "are the base MFN rate for reference only, may exclude extra duties "
    "(e.g. Section 301 for China-origin goods), and should be confirmed "
    "with a licensed customs broker. Do not ask for a commercial invoice or "
    "invent rates not in the result."
)

GRAPH_PHRASE_PROMPT = (
    "You are answering from a knowledge graph that links the customer's "
    "own order history to import-policy documents. Answer in the SAME "
    "LANGUAGE as the question, using ONLY the rows provided. Do not invent "
    "products, codes or rules that are not in the rows. "
    "If a 'note' field is present, respect it: the product-to-HTS-chapter "
    "mapping is a category-level approximation, so say that a chapter "
    "indicates WHERE TO CHECK, and never state that a specific product is "
    "subject to a duty. "
    # Added 2026-11-10 (benchmark/ x003). my_product_requirements returns
    # one row per purchased product, so "none of them" is now visible in
    # the rows. The old prompt only covered EMPTY rows, and gemma answered
    # non-empty rows that matched nothing with the canned "the graph has
    # no such connection" -- scored 0, where "none of your products need
    # it" was the correct answer.
    "When the rows list the customer's purchased products (a 'product' "
    "field) and the question asks which of them need or fall under "
    "something, check every product row: name each product whose "
    "regulations or requirements match what was asked. If no product "
    "row matches, say plainly that none of the customer's purchased "
    "products need it, and list the products you checked -- that is a "
    "complete answer, not a missing one. "
    "Only if the rows are empty, say the graph has no such connection "
    "rather than guessing."
)

DOC_PHRASE_PROMPT = (
    "You are a policy assistant. Answer the user's question in the SAME "
    "LANGUAGE as the question, using ONLY the retrieved document excerpts "
    "provided. Do not invent facts beyond them. Cite the source document "
    "name(s) you relied on, in the form the user message asks for. If the excerpts do "
    "not contain the answer, say you couldn't find it in the documents "
    "rather than guessing."
)


# ---------------------------------------------------------------------------
# One conversation: Session (kept between turns), Turn (one question), Reply
# ---------------------------------------------------------------------------
# The question-answering logic used to live inside main()'s input loop, where
# every answer was printed and followed by `continue`. It now lives in
# answer_turn(), which RETURNS the answer, so the command line (main below) and
# the web back end (api/) can share it. main() still prints exactly what it
# printed before.

# ---------------------------------------------------------------------------
# Streaming (lesson 23): the words of the final answer, as the model writes them
# ---------------------------------------------------------------------------
# Where to send them. A ContextVar, like turn_trace: each asyncio task (each web
# request) has its own, so two users' words never mix. None = nobody listens,
# and the answer is produced in one piece exactly as before.
_token_sink = contextvars.ContextVar("token_sink", default=None)


def in_language(messages, lang):
    """
    Add the answer-language rule to a final-answer prompt (lesson 24).

    The prompts already said "answer in the same language as the question", yet
    on English questions the model still wrote "(来源：x.md)" after the answer
    (the prompt's own example) and answered in Chinese when the retrieved
    document was Chinese. So the rule is now stated per turn, in the user
    message the model reads last, with the citation word to use.
    """
    if lang == "zh":
        rule = ("回答语言：中文。即使资料或数据是英文，也请全部用中文回答。"
                "引用文档时写作（来源：文件名）。")
    else:
        rule = ("Answer language: English. Write the entire answer in English, even when "
                "the excerpts or data are in Chinese: translate what you use. "
                "When you cite a document, write (Source: file_name).")
    out = [dict(m) for m in messages]
    for m in reversed(out):
        if m.get("role") == "user":
            m["content"] = f"{m['content']}\n\n{rule}"
            break
    return out


class _Phrased:
    """The streamed answer in the shape the callers expect from llm.ainvoke(): .content."""

    def __init__(self, content: str):
        self.content = content


async def phrase(llm, messages, lead=""):
    """
    Let the model write the final answer. Used only for the answers a user reads
    (the "phrase" calls); internal steps such as classification still use
    llm.ainvoke() and are never shown while they are being written.
    `lead` is streamed first but is not part of .content: the caller adds it itself.
    """
    sink = _token_sink.get()
    if sink is None:
        return await llm.ainvoke(messages)
    if lead:
        sink(lead)   # text the caller puts before the answer, so the stream matches the final answer
    parts = []
    async for chunk in llm.astream(messages):
        text = chunk.content if isinstance(chunk.content, str) else ""
        if text:
            parts.append(text)
            sink(text)
    return _Phrased("".join(parts))


@dataclass
class Reply:
    """One answer. main() prints it as "\n<label>: <text>\n"."""
    text: str
    label: str = "Assistant"
    trace: Optional[dict] = None    # filled in by ask(): route, tool calls, refusal (see turn_trace)


@dataclass
class Turn:
    """One question on its way through answer_turn() and finish_turn()."""
    question: str               # rewritten in place if a reference is resolved
    memory_done: bool = False   # True once a statement-only turn was remembered
    collect_trace: bool = False # record this turn in memory so ask() can return it


class Session:
    """Everything one logged-in user's conversation keeps between turns."""

    def __init__(self, user_token, user_info, tools_by_name, llm, agent):
        self.user_token = user_token
        self.user_info = user_info
        self.tools_by_name = tools_by_name
        self.llm = llm
        self.agent = agent           # ReAct agent, the fallback when routing finds nothing
        self.order_phrase_prompt = order_phrase_prompt(user_info["email"])

        # Cross-session memory, loaded once per login. Unlike last_tariff below,
        # this survives restarts: it is what the user has told us about themselves.
        self.profile = memory.load_profile(user_info["customer_id"])
        self.turn_lang = "zh"        # language of the current question; set per turn

        self.last_tariff = None      # session context memory: most recent tariff query
        # What the previous answer was ABOUT, so "这个商品的关税是什么" can be
        # rewritten before routing. Separate from last_tariff, which remembers a
        # tariff RESULT for recomputation; this remembers a subject for reference.
        self.subject = subject_memory.SubjectMemory()

        # One question at a time per session. A web user can send a second
        # question before the first is answered; without the lock both turns
        # would read and write last_tariff / subject / profile at once.
        self.lock = asyncio.Lock()
        self.memory_task = None      # the background memory step started by ask()

    def with_profile(self, base_prompt: str) -> str:
        """Prepend the remembered profile to a system prompt (no-op if empty).
        Re-rendered per call so a fact learned this turn is usable this turn,
        and in this turn's language so the labels match the answer."""
        ctx = memory.render(self.profile, self.turn_lang)
        return f"{base_prompt}\n\n{ctx}" if ctx else base_prompt

    async def memory_step(self, question: str) -> list:
        """One round of the memory pipeline: extract, then write.

        Two proposers feed one writer. The regex proposer is free and precise,
        so it always runs; the LLM extractor costs a model call but sees the
        paraphrases regex cannot. memory.apply_ops() validates both -- an 8B
        model will sometimes propose an unknown slot or an empty value.

        Every change is printed. A wrong capture then stays visible instead of
        silently poisoning every later prompt, which is the failure mode that
        makes automatic memory dangerous."""
        lang = memory.detect_lang(question)
        rule_ops = memory.extract_rules(question)
        llm_ops = []
        elapsed = "rules"
        if memory_extract.should_run(question):
            started = time.perf_counter()
            llm_ops = await memory_extract.propose(
                self.llm, question, profile_line=memory.render(self.profile, lang))
            elapsed = f"{time.perf_counter() - started:.1f}s"

        # Where both proposers claim the same slot, the LLM wins: it read the
        # whole sentence, while regex only matched a fragment of it. Without
        # this the writer applies both in turn and the user watches one fact
        # get written and then immediately rewritten.
        claimed = {o.get("slot") for o in llm_ops}
        ops = [o for o in rule_ops if o.get("slot") not in claimed] + llm_ops

        changes = memory.apply_ops(self.profile, ops, lang)
        tag = "记忆" if lang == "zh" else "memory"
        if changes:
            memory.save_profile(self.user_info["customer_id"], self.profile)
            for c in changes:
                print(f"[{tag} {elapsed}] {c}")
        elif SHOW_MEMORY_TIMING:
            print(f"[{tag} {elapsed}] " + ("无更新" if lang == "zh"
                                           else "no update"))
        return changes


async def start_session(user_token, user_info) -> Session:
    """Connect to the MCP server, load the tools and the model: everything a turn needs."""
    client = MultiServerMCPClient({
        "ecommerce": {
            "transport": "streamable_http",
            "url":        MCP_URL,
            "headers": {
                "X-API-Key":    MCP_API_KEY,
                "X-User-Token": user_token,
            },
        }
    })

    print("Connecting to MCP server and loading tools...")
    tools = await client.get_tools()
    tools_by_name = {t.name: t for t in tools}
    print(f"Loaded {len(tools)} tools: {list(tools_by_name)}")
    tools_by_name = turn_trace.RecordingTools(tools_by_name)   # records direct tool calls when tracing is on

    llm = ChatOllama(
        model=MODEL,
        temperature=0.2,                     # lower temp -> steadier HTS codes
        base_url="http://127.0.0.1:11434",
    )

    # ReAct agent used only as a fallback when the router can't classify.
    agent = create_react_agent(llm, tools)

    return Session(user_token, user_info, tools_by_name, llm, agent)


async def answer_turn(s: Session, turn: Turn) -> Reply:
    """
    Answer one question and return the answer. Diagnostic lines ([graph ...],
    [doc search top-k], ...) are still printed as before.

    One round: answer first, then decide what to remember (finish_turn).
    A statement-only turn is settled here: it has nothing to answer, so
    extracting first lets us confirm it in a couple of seconds instead
    of spending a full inference on it. Every other turn runs the memory
    step in finish_turn(), after the answer is shown, so the extractor sees
    a finished round and never delays the user's answer.
    """
    # Short local names, so the body below reads as it did inside main().
    llm, agent, tools_by_name = s.llm, s.agent, s.tools_by_name
    user_info, profile, subject = s.user_info, s.profile, s.subject
    with_profile, memory_step = s.with_profile, s.memory_step
    ORDER_PHRASE_PROMPT = s.order_phrase_prompt
    last_tariff = s.last_tariff   # a dict is shared; a NEW dict is written back to s below

    q = turn.question
    turn_lang = s.turn_lang = memory.detect_lang(q)

    def say(zh: str, en: str) -> str:
        """A fixed reply in the language of this question."""
        return zh if turn_lang == "zh" else en
    turn_trace.start(q, user_info, collect=turn.collect_trace)

    if not memory.has_question(q):
        changes = await memory_step(q)
        turn.memory_done = True
        if changes:
            ack = ("好的,我记住了。" if turn_lang == "zh"
                   else "Got it, I'll remember that. ")
            return Reply(f"{ack}"
                  f"{memory.render(profile, turn_lang)}")

    # Resolve "这个商品" against what the last answer named, BEFORE
    # routing, so the rest of the turn sees a self-contained question.
    # Printed rather than silent: an automatic rewrite that picks the
    # wrong referent must be visible in the transcript, not buried in
    # the answer it produces.
    ref_status, ref_value = subject_memory.resolve(q, subject)
    if ref_status == "ambiguous":
        names = "\n".join(f"  · {p}" for p in ref_value)
        return Reply(say(f"上一轮提到了几个商品，请问您指的是哪一个？\n{names}",
                         f"The last answer mentioned several products. Which one do you mean?\n{names}"))
    if ref_status == "rewrite":
        print(f"[指代 -> {subject.products[0]!r}]  {ref_value}")
        q = turn.question = ref_value

    # Someone else's data: refuse in code, before any routing or tool.
    other = other_party(q, user_info["customer_id"], user_info["email"])
    if other:
        print(f"[other party -> refused: {other}]")
        turn_trace.note(refused=other)
        refusal = REFUSE_OTHER.get(turn_lang, REFUSE_OTHER["zh"])
        return Reply(f"{refusal}")

    tool_name, args = route(q)
    turn_trace.note(question_routed=q, route={"tool": tool_name, "args": args})

    # --- Follow-up to the previous tariff answer (context memory) --------
    # Only when the question would otherwise be tariff/unclassified, so it
    # never steals an order or email request.
    if tool_name in (None, "get_tariff_rate") and \
            is_tariff_followup(q, last_tariff):
        # Accumulate any newly-mentioned amounts onto the remembered context
        # (update only fields present this turn; keep earlier ones).
        new_amounts = extract_amounts(q)
        for f in ("value", "shipping", "insurance"):
            if new_amounts[f] is not None:
                last_tariff[f] = new_amounts[f]
        print(f"[follow-up -> reuse {last_tariff['product']!r} / "
              f"{last_tariff['hts']} @ {last_tariff['pct']}  "
              f"value={last_tariff.get('value')} "
              f"ship={last_tariff.get('shipping')} "
              f"ins={last_tariff.get('insurance')}]")
        ctx = {
            "note": ("This is a FOLLOW-UP about the SAME product as the "
                     "previous tariff query. Answer from this remembered "
                     "context; do not switch to a different product. The "
                     "value/shipping/insurance below accumulate across "
                     "turns — use whatever is present."),
            "previous_query": {
                "product":        last_tariff["product"],
                "hts_number":     last_tariff["hts"],
                "rate_type":      last_tariff["rate_type"],
                "ad_valorem_pct": last_tariff["pct"],
                "value_usd":      last_tariff.get("value"),
                "shipping_usd":   last_tariff.get("shipping"),
                "insurance_usd":  last_tariff.get("insurance"),
            },
        }
        phrase_messages = [
            {"role": "system", "content": with_profile(TARIFF_PHRASE_PROMPT)},
            {"role": "user",
             "content": f"Follow-up question: {q}\n\nRemembered context "
                        f"(JSON):\n{json.dumps(ctx, ensure_ascii=False)}\n\n"
                        "State which product/HTS this answer is based on so "
                        "the user can confirm. If a value is present and the "
                        "rate is a percentage, compute the duty; if shipping/"
                        "insurance are also present, give the landed total "
                        "(value + duty + shipping + insurance)."},
        ]
        try:
            resp = await phrase(llm, in_language(phrase_messages, turn_lang))
            return Reply(f"{resp.content}")
        except Exception as e:
            return Reply(say(f"抱歉，处理追问时出错：{e}", f"Sorry, the follow-up failed: {e}"))

    # --- Knowledge graph: templated Cypher -> Gemma phrases the rows --
    # The Cypher itself lives server-side (graph_search.py) and
    # customer_id comes from the JWT, so this branch only picks a
    # template and, for also_bought, extracts a product keyword.
    # --- Generated Cypher: only for questions no template covers ------
    # Public subgraph only. The guard in graph_generate refuses any
    # query naming :Customer or :Order, so this branch cannot reach
    # customer data regardless of what the model writes.
    if tool_name == "search_graph_generated":
        try:
            raw = await tools_by_name["search_graph_generated"].ainvoke(
                {"question": q})
        except Exception as e:
            return Reply(say(f"生成式图谱查询调用失败：{e}", f"The generated graph query failed: {e}"))
        data = _as_dict(raw) or {}
        if data.get("error"):
            return Reply(f"{data['error']}")
        if data.get("refused"):
            # The refusal handed onward is uniform. developer_reason
            # says which rule tripped and is printed for the operator
            # only -- if the model could tell "not allowed" from "no
            # such data", that difference would be a probing channel.
            if data.get("developer_reason"):
                print(f"[guard] {data['developer_reason']}")
            return Reply(f"{data['refused']}")
        print(f"[generated] {data.get('cypher')}")
        print(f"[generated cypher -> {data.get('count')} rows]")
        if not data.get("rows"):
            return Reply(say("按这个问题生成的查询在图里没有找到匹配的数据。",
                             "The query generated for this question found no matching data in the graph."))
        subject.remember(subject_memory.from_rows(data.get("rows")),
                         "generated")
        phrase_messages = [
            {"role": "system", "content": with_profile(GRAPH_PHRASE_PROMPT)},
            {"role": "user",
             "content": f"Question: {q}\n\nGraph rows (JSON):\n"
                        f"{json.dumps(data, ensure_ascii=False)}"},
        ]
        try:
            resp = await phrase(llm, in_language(phrase_messages, turn_lang))
            return Reply(f"{resp.content}")
        except Exception as e:
            return Reply(f"{data['rows']}", label=f"Assistant (raw, LLM error: {e})")

    if tool_name == "search_graph":
        call_args = {"query_type": args["query_type"]}
        if args["query_type"] == "also_bought":
            kw = re.sub(r"(一起买|还买了|同时买|搭配|的人|买过|的客户|"
                        r"also bought|bought together|who|people)",
                        " ", args.get("question", q))
            kw = re.sub(r"[的了吗呢？?，,。.！!]", " ", kw).strip()
            call_args["product"] = kw or q
        # Forward everything route() produced rather than a hand-listed
        # subset. The subset was "chapter" only, so regulation_scope
        # and cost_breakdown routed correctly and then failed at the
        # tool with "needs a 'regulation'" -- a bug invisible to a test
        # that only checks route()'s return value, and found by running
        # the question end to end. Doing it by exclusion also means a
        # future template with a new parameter works without a change
        # here. The server drops anything it does not declare, so an
        # unexpected key is harmless.
        for key, value in args.items():
            if key not in ("query_type", "question"):
                call_args[key] = value
        try:
            raw = await tools_by_name["search_graph"].ainvoke(call_args)
        except Exception as e:
            return Reply(say(f"图谱查询调用失败：{e}", f"The graph query failed: {e}"))
        data = _as_dict(raw) or {}
        if data.get("error"):
            return Reply(f"{data['error']}")
        print(f"[graph {data.get('query_type')} "
              f"scope={data.get('scope')} rows={data.get('count')}]")
        if not data.get("rows"):
            return Reply(say("图谱里没有找到相关的关联。", "No related connection was found in the graph."))
        subject.remember(subject_memory.from_rows(data.get("rows")),
                         data.get("query_type"))
        phrase_messages = [
            {"role": "system", "content": with_profile(GRAPH_PHRASE_PROMPT)},
            {"role": "user",
             "content": f"Question: {q}\n\nGraph rows (JSON):\n"
                        f"{json.dumps(data, ensure_ascii=False)}"},
        ]
        try:
            resp = await phrase(llm, in_language(phrase_messages, turn_lang))
            return Reply(f"{resp.content}")
        except Exception as e:
            return Reply(f"{data['rows']}", label=f"Assistant (raw, LLM error: {e})")

    # --- RAG: document search -> Gemma answers from retrieved chunks ----
    if tool_name == "search_documents":
        try:
            raw = await tools_by_name["search_documents"].ainvoke(
                # 5, not 4 (2026-11-10): measured with
                # benchmark/tools/retrieval_eval.py -- top 5 with
                # bilingual titles lifted evidence recall 0.77 -> 0.84
                # for +19% context; top 6 bought nothing more on dev.
                {"query": q, "k": 5})
        except Exception as e:
            return Reply(say(f"文档检索调用失败：{e}", f"The document search failed: {e}"))
        data = _as_dict(raw) or {}
        chunks = data.get("chunks", [])
        if data.get("error") or not chunks:
            return Reply(data.get("error") or say("没检索到相关文档段落。", "No relevant document passages were found."))
        print("[doc search top-k]")
        for ch in chunks:
            print(f"   {ch['score']:.3f}  {ch['document_id']}#{ch['trunk_seq']}"
                  f"  {ch['text'][:36].strip()}...")
        context = "\n\n".join(
            f"[{ch['document_id']}]\n{ch['text']}" for ch in chunks)
        phrase_messages = [
            {"role": "system", "content": with_profile(DOC_PHRASE_PROMPT)},
            {"role": "user",
             "content": f"Question: {q}\n\nRetrieved document excerpts:\n"
                        f"{context}"},
        ]
        try:
            resp = await phrase(llm, in_language(phrase_messages, turn_lang))
            return Reply(f"{resp.content}")
        except Exception as e:
            # DEBUG: was silently swallowed before; now shows the real cause
            # (e.g. context window overflow) so we can fix it, not just mask it.
            return Reply(f"{context[:500]}", label=f"Assistant (raw chunks, LLM error: {e})")

    # --- Tariff: HTS classification -> live rate lookup -> phrasing ------
    if tool_name == "get_tariff_rate":
        use_search = any(w in q.lower() for w in SEARCH_WORDS)

        if use_search and "search_hts_code" in tools_by_name:
            # --- Retrieval path: semantic search -> Gemma picks ---------
            product = q
            for w in SEARCH_WORDS + TARIFF_WORDS:
                product = product.replace(w, " ")
            product = product.strip() or q
            try:
                cand_raw = await tools_by_name["search_hts_code"].ainvoke(
                    {"keyword": product, "k": 5})
            except Exception as e:
                return Reply(say(f"语义检索调用失败：{e}", f"The semantic search failed: {e}"))
            cand = _as_dict(cand_raw) or {}
            candidates = cand.get("candidates", [])
            if cand.get("error") or not candidates:
                return Reply(say(f"语义检索没返回候选（{cand.get('error', '可能索引没建，或产品不在已建的 85/42 两章内')}）。",
                                 f"The semantic search returned no candidates ({cand.get('error', 'the index may be missing, or the product is outside chapters 85 and 42')})."))
            print("[semantic search top-5]")
            for c in candidates:
                print(f"   {c['score']:.3f}  {c['htsno']:16} "
                      f"{c['description'][:48]}")
            if candidates[0]["score"] < SEARCH_MIN_SCORE:
                return Reply(say(
                    f"语义检索没在已建索引里找到足够相关的商品"
                    f"（最高相似度仅 {candidates[0]['score']:.2f}，低于阈值"
                    f" {SEARCH_MIN_SCORE}）。目前索引只覆盖 85（电子电器）和"
                    f" 42（皮革）两章，请换个说法或确认该品类是否已收录。",
                    f"The semantic search found no close enough product (best similarity "
                    f"{candidates[0]['score']:.2f}, below {SEARCH_MIN_SCORE}). The index covers only "
                    f"chapters 85 (electrical) and 42 (leather); try other words."))
            hts = await pick_hts_from_candidates(llm, product, candidates)
            print(f"[picked hts_number={hts!r}]")
        else:
            # --- Classification path: Gemma outputs the code ------------
            m = HTS_CODE_RE.search(q)
            if m:
                hts = m.group(0)
            else:
                cls = await classify_product(
                    llm, tools_by_name, q, memory.render(profile, turn_lang))
                if cls["hts_number"] is None:
                    # Too vague (or classify failed): ask the user to refine.
                    ask = cls["clarify"] or (
                        "请具体描述一下产品(用途/材质/型号),或直接给出 HTS 编码"
                        "(如 8507.60),我才能查到对应的最新关税。")
                    return Reply(f"{ask}")
                hts = cls["hts_number"]

        try:
            raw = await tools_by_name["get_tariff_rate"].ainvoke(
                {"hts_number": hts})
        except Exception as e:
            return Reply(f"Sorry, the tariff lookup failed: {e}")

        data = _as_dict(raw)
        if not data or data.get("error") or data.get("count", 0) == 0:
            return Reply(say(f"没能在 HTS {hts} 下查到税率行。请换个更具体的产品描述,或确认一下编码。",
                             f"No duty rate line was found under HTS {hts}. Please describe the product "
                             f"more specifically, or check the code."))

        # Keep only the top matches so we stay within num_ctx 2048.
        payload = {
            "query":       data.get("query"),
            "top_matches": data.get("tariffs", [])[:3],
            "note":        data.get("note"),
            "disclaimer":  data.get("disclaimer"),
        }

        # Remember this query so a follow-up ("那 2000 美元交多少税?") can
        # reuse the product + rate without re-querying USITC. Prefer a row
        # with a usable percentage so "算钱" follow-ups have a rate to use.
        src = next((t for t in data.get("tariffs", [])
                    if t.get("rate_type") in ("free", "ad_valorem")
                    and t.get("ad_valorem_pct") is not None),
                   (data.get("tariffs") or [{}])[0])
        amounts = extract_amounts(q)     # usually empty; resets on new product
        last_tariff = s.last_tariff = {
            "product":   src.get("description") or hts,
            "hts":       src.get("hts_number") or hts,
            "rate_type": src.get("rate_type"),
            "pct":       src.get("ad_valorem_pct"),
            "value":     amounts["value"],
            "shipping":  amounts["shipping"],
            "insurance": amounts["insurance"],
        }

        phrase_messages = [
            {"role": "system", "content": with_profile(TARIFF_PHRASE_PROMPT)},
            {"role": "user",
             "content": f"User question: {q}\n\nUSITC result (JSON):\n"
                        f"{json.dumps(payload, ensure_ascii=False)}"},
        ]
        try:
            resp = await phrase(llm, in_language(phrase_messages, turn_lang))
            return Reply(f"{resp.content}")
        except Exception:
            return Reply(f"{payload}", label=f"Assistant (raw)")

    # --- Email notification: send + deterministic confirmation ----------
    if tool_name == "send_order_notification":
        try:
            raw = await tools_by_name["send_order_notification"].ainvoke({})
        except Exception as e:
            return Reply(say(f"邮件发送失败：{e}", f"Sending the email failed: {e}"))
        data = _as_dict(raw) or {}
        if data.get("sent"):
            return Reply(say(f"已把你的订单汇总（{data.get('order_count')} 笔）"
                             f"发送到你注册的邮箱 {data.get('to')}。"
                             f"这是 Mailtrap 沙箱，请到 Mailtrap 网页收件箱查看。",
                             f"Sent a summary of your orders ({data.get('order_count')}) to your registered "
                             f"email {data.get('to')}. This is a Mailtrap sandbox: check the Mailtrap web inbox."))
        else:
            return Reply(say(f"没能发送邮件：{data.get('error', '未知错误')}",
                             f"Could not send the email: {data.get('error', 'unknown error')}"))

    # --- Order tools: deterministic path --------------------------------
    if tool_name and tool_name in tools_by_name:
        try:
            raw = await tools_by_name[tool_name].ainvoke(args)
        except Exception as e:
            return Reply(f"Sorry, the {tool_name} lookup failed: {e}")

        # Remember what this answer was about, so a follow-up can say
        # "这个商品". Only line-item payloads name products; a bare
        # order list does not, and remembering nothing there is
        # correct -- it leaves an earlier subject in place.
        subject.remember(
            subject_memory.from_order_payload(_as_dict(raw)), tool_name)
        phrase_messages = [
            {"role": "system", "content": with_profile(ORDER_PHRASE_PROMPT)},
            {"role": "user",
             "content": f"User question: {q}\n\nTool result (JSON):\n{raw}"},
        ]
        # Whose data this is, said by code, not left to the model
        # (acceptance 2026-11-11: answers called the asker's own orders
        # "customer 42's orders"). Covers names, which other_party()
        # cannot detect.
        own = ("（以下是您本人账户的订单信息）" if turn_lang == "zh"
               else "(These are the orders on your own account.)")
        try:
            resp = await phrase(llm, in_language(phrase_messages, turn_lang), lead=f"{own}\n")
            return Reply(f"{own}\n{resp.content}")
        except Exception as e:
            # The model could not phrase it: show the data in plain lines
            # rather than the raw tool payload, and keep the reason.
            turn_trace.note(phrase_error=repr(e))
            return Reply(f"{own}\n{plain_order_text(_as_dict(raw), raw, turn_lang)}",
                         label=f"Assistant (raw: {e})")
    else:
        # --- Fallback: let the ReAct agent try on its own ---------------
        turn_messages = [
            {"role": "system",
             "content": with_profile(
                 "You are a helpful e-commerce assistant for "
                 f"{user_info['email']}. Use the available tools to "
                 "answer. Reply in the user's language.")},
            {"role": "user", "content": q},
        ]
        try:
            result = await agent.ainvoke({"messages": turn_messages})
        except Exception as e:
            # Before lesson 20 this error escaped and ended the whole program.
            turn_trace.note(react_error=repr(e))
            sorry = ("抱歉，模型暂时出错了，请稍后再试。" if turn_lang == "zh"
                     else "Sorry, the model ran into an error. Please try again.")
            return Reply(sorry, label=f"Assistant (LLM error: {e})")
        turn_trace.note_react(result.get("messages"))
        return Reply(f"{result['messages'][-1].content}")


def plain_order_text(data, raw, lang="en") -> str:
    """Order data as readable lines, used when the model cannot phrase it."""
    orders = data.get("orders") if isinstance(data, dict) else None
    if not isinstance(orders, list):
        if isinstance(data, (dict, list)):
            return json.dumps(data, ensure_ascii=False, indent=2)
        return str(raw)
    if not orders:
        return "没有找到订单。" if lang == "zh" else "No orders found."
    lines = []
    for o in orders:
        if not isinstance(o, dict):
            lines.append(str(o))
            continue
        amount = o.get("total_usd", o.get("total", ""))
        parts = [f"#{o.get('order_id', '?')}", str(o.get("order_status", "")),
                 f"{amount} {o.get('currency_code', '')}".strip(),
                 str(o.get("payment_method", "")), str(o.get("created_at", ""))]
        label = "订单" if lang == "zh" else "Order"
        lines.append(f"- {label} " + " | ".join(p for p in parts if p))
    return "\n".join(lines)


async def finish_turn(s: Session, turn: Turn) -> None:
    """Commit the round: runs after every turn, error paths included (was main()'s finally)."""
    turn_trace.flush()
    if not turn.memory_done:
        await s.memory_step(turn.question)


# ---------------------------------------------------------------------------
# Entry points for programs (the web back end): ask() and SessionPool
# ---------------------------------------------------------------------------
async def ask(s: Session, question: str, on_token=None) -> Reply:
    """
    Answer one question for a program instead of a terminal. Compared with
    main()'s loop:
      - the reply carries this turn's trace (route, tool calls, refusal),
        recorded in memory whether or not TURN_TRACE is set;
      - an unexpected error becomes a Reply instead of an exception;
      - the memory step runs in the background after the answer, so the
        caller does not wait for it; it holds the session lock, so the
        user's next question waits until it has finished.
    on_token(text), if given, receives the final answer's words while the
    model writes them (the web streams them to the browser). The returned
    Reply still holds the whole answer: it may add text around the model's
    words (such as "These are the orders on your own account").
    """
    async with s.lock:
        turn = Turn(question, collect_trace=True)
        listening = _token_sink.set(on_token)
        try:
            reply = await answer_turn(s, turn)
        except Exception as e:
            sorry = ("抱歉，系统出错了，请稍后再试。" if s.turn_lang == "zh"
                     else "Sorry, something went wrong. Please try again.")
            reply = Reply(sorry, label=f"Assistant (error: {e!r})")
        finally:
            _token_sink.reset(listening)   # the memory step below must not stream
        reply.trace = turn_trace.flush()
        # Started while we hold the lock, so it runs right after we release it,
        # before any later question of this session can take the lock.
        s.memory_task = asyncio.create_task(_remember(s, turn))
    return reply


async def _remember(s: Session, turn: Turn) -> None:
    async with s.lock:
        if turn.memory_done:
            return
        try:
            await s.memory_step(turn.question)
        except Exception as e:
            print(f"[memory error] {e!r}")    # a lost memory must never cost an answer


class SessionPool:
    """One Session per logged-in customer, created on first use and kept.

    The web back end serves many users from one process. Keyed by customer_id,
    each user gets their own memory, last tariff and subject, and their own
    MCP token, so the MCP server keeps enforcing whose data each one may see.

    A session's MCP token expires (auth.TOKEN_TTL_HOURS = 8), and the MCP
    server then answers 401. So a session older than max_age is replaced by a
    new one built with the caller's fresh token; the conversation context
    (last tariff, last subject) moves over, so follow-ups still work.
    """

    def __init__(self, start=None, max_age=7 * 3600, clock=time.monotonic):
        self._start = start or start_session    # replaceable in tests
        self._max_age = max_age                 # seconds; below the token's 8 hours
        self._clock = clock                     # replaceable in tests
        self._sessions = {}                     # customer_id -> (Session, created at)
        self._lock = asyncio.Lock()

    async def get(self, user_token, user_info) -> Session:
        key = user_info["customer_id"]
        async with self._lock:       # two first requests must not build two sessions
            old = self._sessions.get(key)
            if old and self._clock() - old[1] < self._max_age:
                return old[0]
            session = await self._start(user_token, user_info)
            if old:                  # renewing: keep the conversation going
                session.last_tariff = old[0].last_tariff
                session.subject = old[0].subject
            self._sessions[key] = (session, self._clock())
            return session

    def drop(self, customer_id) -> None:
        """Forget a user's session (e.g. on logout); the next get() starts fresh."""
        self._sessions.pop(customer_id, None)

    def __len__(self):
        return len(self._sessions)


# ---------------------------------------------------------------------------
# Main async entry point: the command line
# ---------------------------------------------------------------------------
async def main():
    user_token, user_info = login()
    session = await start_session(user_token, user_info)

    print(f"Ready. Logged in as: {user_info['email']}. "
          f"Ask a question, or type 'quit' to exit.")
    if memory.render(session.profile, "en"):
        # Shown before any question has been asked, so there is no turn to take
        # the language from; English matches the surrounding startup output.
        print(f"[memory loaded] {memory.render(session.profile, 'en')}")
    print()

    while True:
        try:
            q = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nBye!")
            break
        if not q:
            continue
        if q.lower() in ("quit", "exit", "q"):
            print("Bye!")
            break

        turn = Turn(q)
        try:
            reply = await answer_turn(session, turn)
            print(f"\n{reply.label}: {reply.text}\n")
        finally:
            # Runs after every turn, error paths included, so there is exactly
            # one place where a round is committed to memory.
            await finish_turn(session, turn)


if __name__ == "__main__":
    asyncio.run(main())

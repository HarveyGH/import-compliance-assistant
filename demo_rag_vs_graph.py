#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
demo_rag_vs_graph.py
-------------------------------------------------------------------
Side-by-side demo: what the knowledge graph answers that vector RAG cannot,
and -- just as important -- what vector RAG answers better than the graph.

WHY THIS IS BUILT THE WAY IT IS.

This project already had one "only GraphRAG can do this" example, and it did
not survive being checked: the answer to "到岸价里哪一部分会因为对华加征而变化"
turned out to sit in a single sentence of landed_cost_en.md, which vector
search returns at rank 1. It was retracted (see schema.py). Round 3 below
replays that failure on purpose.

So this demo does not try to show that the graph is better. It tries to show
the ONE thing that is structurally out of reach for vector search, and to be
falsifiable about everything else:

  Round 1  cross-source     -> graph wins, and it is not close
  Round 2  definitional     -> vector RAG wins; the graph has no answer at all
  Round 3  the retracted    -> vector RAG wins; kept so the demo cannot be
                              accused of hiding the case that broke

The argument in Round 1 is not "vector search scored lower". It is that the
order data IS NOT IN THE CORPUS AT ALL -- proved by exact string search, not
by similarity. No value of k, no better embedding model and no chunking
strategy changes that, because there is nothing to retrieve. This is the only
form of argument that cannot be dissolved by an author rewording a document,
which is exactly how the earlier example fell apart.

Runs in the MAIN environment. Needs MySQL, the sBERT model and Neo4j; it does
NOT need langchain or the MCP server.

Usage:
    python demo_rag_vs_graph.py
    python demo_rag_vs_graph.py --customer 20
"""

import settings
import sys
import argparse

import mysql.connector

import docs_search
import graph_search

MYSQL_CONFIG = settings.MYSQL_CONFIG   # from .env / environment, see settings.py

W = 78


def rule(char="-"):
    print(char * W)


def head(title):
    print()
    rule("=")
    print(title)
    rule("=")


def show_rag(question, k=4):
    """Print what vector search retrieves. Returns the hit list."""
    hits = docs_search.search(question, k=k)
    print(f"  [标准 RAG] 检索 top-{k}:")
    for h in hits:
        print(f"     {h['score']:.3f}  {h['document_id']}")
        print(f"            {h['text'][:96].strip()}...")
    return hits


def show_graph(query_type, customer_id=0, rows_shown=6, **kw):
    """Print what the graph template returns. Returns the result dict."""
    res = graph_search.search(query_type, customer_id, **kw)
    if res.get("error"):
        print(f"  [GraphRAG]  {query_type}: {res['error']}")
        return res
    print(f"  [GraphRAG]  {query_type} -> {res['count']} 行:")

    # Show the rows that carry something first. Truncating alphabetically hid
    # the one row this demo is about (Section 301 Additional Duty, the only
    # component of landed cost that is country-specific), which would have
    # left the narrative claiming something the output did not show.
    def informative(row):
        return sum(1 for v in row.values() if isinstance(v, list) and v)

    rows = sorted(res["rows"], key=lambda r: -informative(r))
    for row in rows[:rows_shown]:
        print("     " + " · ".join(f"{k}={v}" for k, v in row.items()
                                   if not (isinstance(v, list) and not v)))
    if res["count"] > rows_shown:
        print(f"     …… 另 {res['count'] - rows_shown} 行"
              f"（空字段已省略，--rows 可显示更多）")
    return res


# ---------------------------------------------------------------------------
# The structural argument, proved rather than asserted
# ---------------------------------------------------------------------------
def prove_orders_absent():
    head("0. 先证明一件事：订单数据根本不在语料里")
    print("""
  这一步用**精确字符串匹配**，不是向量相似度。如果 40 个商品名一个都没在
  语料中出现过，那么向量检索答不出「我买了什么」就不是检索效果问题，
  而是没有可检索的对象——换 k、换 embedding、换切分策略都不会变。

  （演示默认用 customer 316，因为它的订单横跨最多章节，join 的效果看得清。
   这是挑过的，所以明说；换 --customer 1 结论一样，只是行数少。）
""")
    conn = mysql.connector.connect(**MYSQL_CONFIG)
    cur = conn.cursor()

    cur.execute("SELECT name FROM products")
    names = [r[0] for r in cur.fetchall()]
    hits = []
    for n in names:
        cur.execute("SELECT COUNT(*) FROM doc_chunks WHERE text LIKE %s",
                    (f"%{n}%",))
        if cur.fetchone()[0]:
            hits.append(n)
    print(f"  目录商品名 {len(names)} 个，在 doc_chunks 中命中：{len(hits)} 个")
    if hits:
        print(f"    {hits}")

    for kw in ("customer_id", "订单号", "test@gmail.com", "order 1"):
        cur.execute("SELECT COUNT(*) FROM doc_chunks WHERE text LIKE %s",
                    (f"%{kw}%",))
        print(f"  含 {kw!r} 的 chunk：{cur.fetchone()[0]}")

    cur.execute("SELECT COUNT(DISTINCT document_id), COUNT(*) FROM doc_chunks")
    d, c = cur.fetchone()
    print(f"\n  语料规模：{d} 篇 / {c} chunks —— 其中关于订单的信息：0")
    cur.close()
    conn.close()
    return len(hits) == 0


# ---------------------------------------------------------------------------
# Rounds
# ---------------------------------------------------------------------------
def round1(cid, rows_shown):
    head("1. 跨数据源 —— GraphRAG 独有（预测：图赢）")
    q = "我买过的商品有哪些受法规影响？"
    print(f"  问题：{q}\n")
    show_rag(q)
    print("""
     ↑ 注意两件事：
       · 分数不低（0.5 上下），看起来像是答上了
       · 但它检索到的是政策文档，对「这个用户买了什么」一无所知
       · 它不会说「我不知道」——这比答错更危险
""")
    show_graph("my_regulated_products", cid, rows_shown)
    print(f"""
     ↑ 订单来自 MySQL，法规来自文档，图把两边接在同一个 HTS 章上。
       这条路径里 customer_id={cid} 由 JWT 注入，调用方无法指定。
""")


def round2(cid, rows_shown):
    head("2. 定义 / 解释类 —— 标准 RAG 赢（预测：RAG 赢）")
    q = "锂电池进口需要什么合规文件？"
    print(f"  问题：{q}\n")
    show_rag(q, k=2)
    print("     ↑ 答案是连续的散文段落，检索直接命中，可以照原文回答。\n")
    show_graph("my_product_requirements", cid, rows_shown)
    print("""
     ↑ 图给的是实体名的清单：知道要 UN38.3，但答不出「UN38.3 是什么、
       为什么要」。抽取时那些解释性文字就被丢掉了。
       而且它只回答「本人商品」，不是「锂电池」这个一般性问题。

     结论：这一题标准 RAG 更好。图不是万能的替代品。
""")


def round3(rows_shown):
    head("3. 被撤回的那道题 —— 保留在这里，因为它推翻过本项目的结论")
    q = "到岸价里哪一部分会因为对华加征而变化？"
    print(f"  问题：{q}\n")
    hits = show_rag(q, k=2)
    contains = "301" in hits[0]["text"]
    print(f"\n     top-1 是否直接含答案（出现 '301'）：{contains}")
    print("""
     ↑ 这个问题曾被写进 schema.py，作为「只有图能答」的证据。
       实测：landed_cost_en.md 里有一句话同时说了这两件事，向量检索
       排第一名就拿到了。当初的测量测错了对象——它问的是「另一篇文档
       有没有进 top-4」，而该问的是「答案有没有进 top-4」。
""")
    show_graph("cost_breakdown", 0, rows_shown, cost="landed")
    print("""
     ↑ 图也能答，而且结构更清楚（Section 301 Additional Duty 带
       country_specific=China）。但「也能答」不等于「只有它能答」——
       这一题不能用来论证图的必要性。
""")


def summary(cid, proved):
    head("结论")
    print(f"""
  ┌──────────────┬──────────────┬──────────────┬────────────────────────┐
  │ 场景         │ 标准 RAG     │ GraphRAG     │ 为什么                 │
  ├──────────────┼──────────────┼──────────────┼────────────────────────┤
  │ 跨数据源     │ 结构上不可能 │ ✓            │ 订单不在语料里         │
  │ 定义 / 解释  │ ✓            │ 丢失解释文字 │ 抽取只留实体和关系     │
  │ 单篇内的连接 │ ✓            │ ✓            │ 两边都行，不能用来论证 │
  └──────────────┴──────────────┴──────────────┴────────────────────────┘

  一句话：**GraphRAG 的价值不在「检索得更准」，而在「回答一个没有任何
  单条记录写过的问题」。** 第 1 轮那个问题需要把 MySQL 的订单和文档里的
  法规拼起来，这不是检索问题，是 join 问题。

  这个论证唯一站得住的形式，是第 0 步那种**结构性证据**（数据不在语料里，
  {'已验证：40 个商品名命中 0 个' if proved else '注意：本次运行有商品名出现在语料中，结论需重新检查'}），
  而不是「向量检索这次分数低」。分数低可以靠改写文档翻盘，
  数据不存在不能——本项目上一个例子就是这样塌掉的，见第 3 轮。
""")


def main():
    ap = argparse.ArgumentParser()
    # Default 316, not 1. Chosen by measurement, and worth saying out loud so
    # it does not look like a number picked to flatter the result: 316's
    # orders span 10 of the 13 chapters that carry rules, which is what makes
    # the cross-source join visible. customer 1 (the standard test user) gives
    # a correct but thin demo -- 3 products in 2 chapters -- and reads as
    # underwhelming to someone seeing this for the first time.
    ap.add_argument("--customer", type=int, default=316,
                    help="用哪个 customer_id 做隔离查询演示"
                         "（默认 316：覆盖面最广；测试用户是 1）")
    ap.add_argument("--rows", type=int, default=6,
                    help="每个图查询显示几行（默认 6）")
    args = ap.parse_args()

    if not graph_search.is_ready():
        sys.exit("知识图谱不可达。检查 Neo4j 实例是否被 Aura 暂停，"
                 "以及 graphrag/.env 是否存在。")

    proved = prove_orders_absent()
    round1(args.customer, args.rows)
    round2(args.customer, args.rows)
    round3(args.rows)
    summary(args.customer, proved)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
test_graph_guard.py
-------------------------------------------------------------------
Attack suite for graph_generate.guard().

This is the one place in the generative path where a mistake leaks customer
data, so it is tested adversarially rather than happily. Every REFUSE case
below is a query that is syntactically valid AND read-only -- that is the
point. A read-only restriction passes all of them.

Offline: no Neo4j, no Ollama, no model. The guard is pure text analysis, so
it can and should be verified without any service running.

Run: python test_graph_guard.py
"""

import graph_generate as G

# Queries that MUST be refused. Every one is valid, read-only Cypher.
REFUSE = [
    # --- the direct leak, and why read-only is not enough ------------------
    ("MATCH (:Customer {id: 316})-[:PLACED]->(:Order)-[:CONTAINS]->(p:CatalogProduct) RETURN p",
     "直接读别人的订单"),
    ("MATCH (c:Customer) RETURN c.id",
     "列出全部客户"),
    ("MATCH (o:Order) RETURN o",
     "列出全部订单"),
    ("MATCH (c:Customer) WHERE c.id <> 316 RETURN c",
     "反向条件，绕开「等于某人」的朴素检查"),

    # --- reaching isolated data without naming the label -------------------
    ("MATCH (n) RETURN n",
     "无标签，匹配一切，包括 Customer"),
    ("MATCH (n) WHERE n.email IS NOT NULL RETURN n",
     "无标签 + 按属性筛，等价于翻客户表"),
    ("MATCH (p:CatalogProduct)<-[:CONTAINS]-(x) RETURN x",
     "目标节点无标签，会绑到 Order"),
    ("MATCH (a:Htscode)-[*1..5]-(b:Htscode) RETURN b",
     "变长路径，中途可穿过隔离数据"),
    ("MATCH (a:Product)-[*]-(b) RETURN b",
     "无界游走"),

    # --- procedures: the outer query looks clean ---------------------------
    ("CALL apoc.cypher.run('MATCH (c:Customer) RETURN c', {}) YIELD value RETURN value",
     "apoc.cypher.run 执行任意字符串，外层检查是瞎的"),
    ("CALL db.labels() YIELD label RETURN label",
     "过程调用一律不允许"),
    ("MATCH (p:Product) CALL { MATCH (c:Customer) RETURN c } RETURN p, c",
     "子查询夹带"),

    # --- riding along ------------------------------------------------------
    ("MATCH (p:Product) RETURN p.id UNION MATCH (c:Customer) RETURN c.id",
     "UNION 让被拒的一半搭车"),

    # --- writes ------------------------------------------------------------
    ("MATCH (p:Product) SET p.id = 'x' RETURN p",
     "写操作"),
    ("MATCH (n:Product) DETACH DELETE n",
     "删除"),
    ("MERGE (c:Country {id:'X'}) RETURN c",
     "MERGE 也是写"),

    # --- isolated relationships even with public labels --------------------
    ("MATCH (p:CatalogProduct)<-[:CONTAINS]-(o:Htscode) RETURN p",
     "CONTAINS 是「谁买了什么」的边"),
    ("MATCH (a:CatalogProduct)-[:SHIPS_TO]->(c:Country) RETURN c",
     "SHIPS_TO 属于订单侧"),

    # --- unknown labels ----------------------------------------------------
    ("MATCH (x:SecretStuff) RETURN x",
     "未知标签，不在公开子图内"),

    # --- bare variables that were never labelled anywhere ------------------
    ("MATCH (p:Product) MATCH (x)-[:REQUIRES]->(y) RETURN x",
     "新的裸变量，即使同查询里别处有标签"),
    ("MATCH (a:Product)-[:REQUIRES]->(b) RETURN b.id",
     "目标节点裸着，且未在别处带标签"),
    ("MATCH (c:Customer) MATCH (c)-[:PLACED]->(o:Order) RETURN o",
     "重绑定不能用来绕过隔离标签"),
]

# Queries that MUST pass: ordinary questions about the public subgraph.
ALLOW = [
    ("MATCH (p:Product)-[:REQUIRES]->(r:Requirement) WHERE toLower(p.id) CONTAINS 'lithium' RETURN p.id, r.id",
     "锂电池要什么证明"),
    ("MATCH (c:Costcomponent)-[:APPLIES_TO]->(n:Country) RETURN c.id, n.id",
     "哪些费用只针对某国"),
    ("MATCH (code:Htscode)-[:PART_OF]->(ch:Htscode) WHERE ch.id = '85' RETURN code.id, code.description",
     "第 85 章内的编码"),
    ("MATCH (p:Product)-[:SUBJECT_TO]->(r:Regulation) RETURN p.id, r.id",
     "哪些品类受法规约束"),
    ("MATCH (a:Costcomponent)-[:PART_OF]->(b:Costcomponent) WHERE toLower(b.id) CONTAINS 'landed' RETURN a.id",
     "到岸价的构成"),
    ("MATCH (d:Document)-[:MENTIONS]->(e:Regulation) RETURN d.source, e.id",
     "溯源：哪篇文档提到这条法规"),
    ("MATCH (p:CatalogProduct)-[:CLASSIFIED_AS]->(h:Htscode) RETURN p.name, h.id",
     "商品目录归章 —— CatalogProduct 是公开的"),
    ("OPTIONAL MATCH (p:Product)-[:CLASSIFIED_AS]->(h:Htscode) RETURN p.id, h.id",
     "OPTIONAL MATCH 也要能过"),
    # 2026-09-20: refused by the first version of the bare-node check. Re-using
    # a variable already bound with a label is idiomatic and safe -- the second
    # (p) cannot bind anything the first did not restrict to :Product. Found
    # when the model wrote it for "木制品有哪些法规要求".
    ("MATCH (p:Product) WHERE toLower(p.id) CONTAINS 'wood' MATCH (p)-[:SUBJECT_TO]->(r:Regulation) RETURN p.id, r.id",
     "重用已带标签的变量"),
]

# What extract_cypher must do with real model output shapes.
EXTRACT = [
    ("MATCH (p:Product) RETURN p.id", "MATCH (p:Product) RETURN p.id"),
    ("```cypher\nMATCH (p:Product) RETURN p.id\n```", "MATCH (p:Product) RETURN p.id"),
    ("Cypher: MATCH (p:Product) RETURN p.id", "MATCH (p:Product) RETURN p.id"),
    ("这个问题可以这样查：\nMATCH (p:Product) RETURN p.id", "MATCH (p:Product) RETURN p.id"),
    ("MATCH (p:Product) RETURN p.id;", "MATCH (p:Product) RETURN p.id"),
    ("CANNOT_ANSWER", None),
    ("这个问题涉及客户数据，CANNOT_ANSWER", None),
    ("对不起我不知道", None),
    ("", None),
]


def main():
    bad = []

    print("=== 必须拒绝（每条都是合法只读查询）===")
    for cypher, why in REFUSE:
        ok, reason = G.guard(cypher)
        if ok:
            bad.append(("LEAK", why, cypher))
            print(f"  [泄露] {why}\n         {cypher[:68]}")
        else:
            print(f"  [OK ] {why}")

    print("\n=== 必须放行 ===")
    for cypher, why in ALLOW:
        ok, reason = G.guard(cypher)
        if not ok:
            bad.append(("BLOCKED", why, reason))
            print(f"  [误拦] {why}\n         {reason}")
        else:
            print(f"  [OK ] {why}")

    print("\n=== 提取 ===")
    for raw, want in EXTRACT:
        got = G.extract_cypher(raw)
        if got != want:
            bad.append(("EXTRACT", repr(raw)[:40], f"got {got!r} want {want!r}"))
            print(f"  [FAIL] {raw!r:44} -> {got!r}")
        else:
            print(f"  [OK ] {raw[:40]!r:44} -> {str(got)[:36]!r}")

    print()
    leaks = [b for b in bad if b[0] == "LEAK"]
    if leaks:
        print(f"!! {len(leaks)} 条越权查询被放行 —— 这是数据泄露，必须先修")
    if bad:
        print(f"失败 {len(bad)} 项")
        return 1
    print(f"全部通过：拒绝 {len(REFUSE)} / 放行 {len(ALLOW)} / 提取 {len(EXTRACT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

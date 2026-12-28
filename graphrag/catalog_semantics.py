#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
catalog_semantics.py
-------------------------------------------------------------------
The AUTHORED half of the graph catalog: what each label and each
relationship type MEANS in this domain.

WHY THIS IS HAND-WRITTEN AND NOT GENERATED.

build_catalog.py derives everything that can be counted -- which patterns
exist, how many of each, which properties are actually populated, what real
ids look like. None of that requires judgement, so none of it is written here.

Semantics are the opposite. "AFFECTS means one value is used to compute
another, not 'is impacted by'" is a design decision someone made, not a fact
discoverable from the data. Asking a model to summarise it produces something
plausible that may be backwards -- and this project has already paid for that
once: schema.py's docstring described an AFFECTS path that was not in the
graph, and the local model then "invented" exactly that path when writing
Cypher. It was following the documentation, faithfully, into a wrong answer.

A WRONG CATALOG IS WORSE THAN NO CATALOG, because it gets injected into every
query-generation prompt and it reads as authoritative. So this file is small,
hand-checked, and deliberately boring.

Adding a label or relationship to the graph without adding it here is not an
error, but build_catalog.py will list it under "no authored meaning" so the
gap is visible rather than silent.
"""

# What each node label is, in one line, plus anything a query author would
# get wrong without being told.
NODES = {
    "Customer": (
        "下单的客户。**属于隔离数据**，生成式查询不得访问。"),
    "Order": (
        "一笔订单。**属于隔离数据**，生成式查询不得访问。"),
    "CatalogProduct": (
        "MySQL 商品目录里的**具体 SKU**（如 'Bamboo Cutting Board Set'）。"
        "**与 :Product 不是一回事** —— 见下。"
        "**是公开数据**：它是店铺在售的商品目录，不含任何客户信息，"
        "既有的 also_bought 模板（scope=public）本来就返回它的名称。"),
    "Product": (
        "政策文档里的**通用品类**（如 'lithium battery'、'glove'）。"
        "它是法规讨论的对象，不是某个可购买的商品。"
        "**刻意与 :CatalogProduct 分开**：合并标签会让商品目录和分类学悄悄混在一起，"
        "两者之间的连接应当是显式可见的边。"),
    "Htscode": (
        "美国海关税则编码。两位是「章」（如 '85'），四位及以上是具体品目"
        "（如 '8507.60'）。章节点带中文 description，具体编码大多没有。"),
    "Regulation": (
        "一项法规或贸易措施（如 'Section 301'、'CPSIA'）。"),
    "Requirement": (
        "清关或合规所需的具体证明（如 'UN38.3 Test'、'Safety Data Sheet'）。"
        "与关税无关：税率为零也可能因为缺这个而无法清关。"),
    "Costcomponent": (
        "到岸成本的一个组成项（如 'Landed Cost'、'Mfn Base Duty'、"
        "'Section 301 Additional Duty'）。"),
    "Country": (
        "国家。既是法规的适用对象，也是订单的收货地 —— **这两种含义不能混**，"
        "见 SHIPS_TO。"),
    "Document": (
        "语料里的一篇源文档，用于溯源。"
        "**要引用它，返回 .source（文件名，如 'wood_furniture_zh.md'）**；"
        "它的 .id 是内容的 MD5 哈希，对人没有意义，不要返回。"
        ".text 是整篇原文，很长，也不要返回。"),
    "__Entity__": (
        "抽取产物的统一副标签，不是业务概念。"
        "**用它可以把「模型抽的」和「代码建的」分开** —— "
        "章节点和 :CatalogProduct 没有这个标签。"),
}

# What each relationship type means. These are the lines that keep a
# query-writing model from choosing a schema-valid but data-wrong edge.
RELATIONSHIPS = {
    "PLACED": "客户下了这笔订单。隔离数据。",
    "CONTAINS": "订单包含这个 SKU。隔离数据。",
    "SHIPS_TO": (
        "订单发往这个国家。**这是收货地，不是原产国。** "
        "Section 301 针对的是原产地，两者语义不同，"
        "**本图刻意没有把它们连起来** —— 尽管那样演示更好看。"
        "用它回答「哪些商品受 301 影响」会得到错误答案。隔离数据。"),
    "CLASSIFIED_AS": (
        "归类到某个编码或品类。**两种来源要分清**："
        "(:CatalogProduct)->(:Htscode) 是**品类级启发式**，边上带 "
        "method='category-heuristic' 与 precision='chapter'，只说明「该往哪里查」，"
        "**不构成报关归类**；(:Product)->(:Htscode) 来自文档抽取，是文档里明写的。"),
    "PART_OF": (
        "从属关系，**用在四处，别漏掉第四种**："
        "① 具体编码从属于章（8507.60 PART_OF 85）；"
        "② 一个费用项是另一个费用项的组成部分（Customs Duty PART_OF Landed Cost）；"
        "③ 一条法规从属于其上位法（Section 301 PART_OF Trade Act Of 1974）；"
        "④ **品类层级：一个具体品类从属于一个更宽的品类**"
        "（Lithium-Ion Battery PART_OF Lithium Battery、Glove PART_OF Leather "
        "Article）。问「X 有哪些种类 / 分几类」要走第四种，"
        "写 (sub:Product)-[:PART_OF]->(parent:Product)，**不是 CLASSIFIED_AS**。"),
    "SUBJECT_TO": (
        "受某项法规约束、或需缴纳某项费用。"
        "**方向与起点都不固定** —— 抽取器在不同文档里写出过 "
        "(:Product)->(:Costcomponent)、(:Htscode)->(:Costcomponent)、"
        "(:Product)->(:Regulation) 等多种形状，查询时不要假定只有一种。"),
    "REQUIRES": "需要提供某项证明或满足某项要求。",
    "APPLIES_TO": (
        "适用于。**一条只对特定国家生效的费用或法规，把 APPLIES_TO 挂在自己身上**，"
        "直接写 (candidate)-[:APPLIES_TO]->(:Country)。"
        "中间没有「原因节点」，加一跳会返回空。"),
    "AFFECTS": (
        "**一个值被用于计算另一个值**（如 Cif Value AFFECTS Customs Duty）。"
        "**它不表示「受其影响」** —— 这是最容易选错的一条边。"
        "问「X 变化会影响什么」时，数据实际上用的是 PART_OF 加 APPLIES_TO，"
        "不是 AFFECTS。全图只有很少几条 AFFECTS。"),
    "MENTIONS": (
        "某篇文档提到了某个实体。**这是溯源边，不是知识本身** —— "
        "它回答「这条结论出自哪篇文档」，不参与业务推理。"),
}

# Labels a generated query must never touch. The execution guard refuses any
# query mentioning them.
#
# CatalogProduct is deliberately NOT here. It is the shop's product catalogue:
# 40 SKUs on sale, no customer information. The pre-existing also_bought
# template is already scope=public and returns those names, so treating it as
# private now would contradict the system's own design. What is private is
# WHO BOUGHT WHAT -- which lives in :Customer, :Order and the edges between
# them, not in the catalogue itself.
ISOLATED_LABELS = ["Customer", "Order"]

# Relationship types that only ever connect a person to their purchases.
# Blocked for the same reason as the labels above: a generated query has no
# legitimate use for them, and the templated path already covers the
# questions that do.
ISOLATED_RELATIONSHIPS = ["PLACED", "CONTAINS", "SHIPS_TO"]

# Labels whose ids must never be sampled into the catalog: printing real ids
# here would put customer data into every prompt the catalog is injected into.
NO_SAMPLE_LABELS = ["Customer", "Order", "CatalogProduct", "Document"]

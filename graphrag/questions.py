#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
questions.py
-------------------------------------------------------------------
The evaluation set, shared by baseline_dump.py and compare.py so both
halves are answering exactly the same questions.

Chosen to be HONEST rather than flattering. A set where the graph wins
every row would prove nothing except that the questions were picked to
suit it, so this deliberately includes:

  - questions the graph should win (structural, multi-hop)
  - questions vector search should win (definitional, prose answers)
  - one question neither can answer (outside the corpus)

`expect` records the prediction BEFORE running, so a surprise is visible
as a surprise instead of being quietly rationalised afterwards.
"""

QUESTIONS = [
    # (question, expect, why)
    ("到岸价里哪一部分会因为对华加征而变化？", "graph",
     "目标问题：需要 PART_OF + APPLIES_TO 两跳；向量检索实测未命中 section301"),

    ("锂电池要交哪些关税？", "graph",
     "跨文档：合规文档与 301 文档共享 Lithium-Ion Battery 节点"),

    ("CIF 价由哪些部分构成？", "graph",
     "纯结构问题，图的 PART_OF 正是为此而建"),

    ("锂电池进口需要什么合规文件？", "rag",
     "答案集中在单篇文档的连续段落里，向量检索的强项"),

    ("Section 301 是什么？", "rag",
     "定义性问题，答案是散文。图只存实体和关系，会丢掉解释性文字"),

    ("What HTS heading covers leather gloves?", "graph",
     "英文提问 + 结构化查找，验证双语"),

    ("苹果的关税是多少？", "neither",
     "语料里没有，两边都应当明确说不知道，而不是编"),
]

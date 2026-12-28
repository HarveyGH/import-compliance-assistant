#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_catalog.py
-------------------------------------------------------------------
Generate the graph catalog: the context a query-writing model needs before it
can produce Cypher that actually returns rows.

WHY A CATALOG AND NOT JUST THE SCHEMA.

langchain's graph.refresh_schema() gives labels, property names and property
types. That is the TYPE layer, and it is not enough, for three measured
reasons:

  1. It says a pattern MAY exist, not that any rows actually have it. The
     schema lists (:Costcomponent)-[:AFFECTS]->(:Costcomponent), so a model
     asked "what changes because of X" picks AFFECTS -- and gets nothing,
     because the data expresses that fact with PART_OF plus APPLIES_TO.
     Schema-valid, data-wrong.
  2. It shows no ids, so the model cannot know whether the graph spells it
     'Lithium Battery' or 'lithium-ion battery', and guesses.
  3. It shows which properties EXIST, not which are populated. Most nodes
     here have description = null, so filtering on it silently returns zero.

This file fixes all three by measuring, and merges in the hand-written
semantics from catalog_semantics.py which cannot be measured at all.

WHY NOT apoc.meta.data.

refresh_schema() samples 1000 nodes by default. This graph has 1001 :Order
and 500 :Customer nodes, so a sample of that size is mostly orders and can
miss rare patterns entirely -- AFFECTS has single-digit counts. Every query
below is an exact aggregation instead. On a graph this size that costs
nothing; on a much larger one, add a sampling flag deliberately rather than
inheriting one by accident.

PRIVACY.

Sample ids exist so the model can spell entity names correctly. Sampling ids
from :Customer or :Order would put real customer data into every prompt this
catalog is injected into, which defeats the isolation the rest of the system
is built around. Those labels are counted but never sampled -- see
NO_SAMPLE_LABELS in catalog_semantics.py.

Usage:
    python graphrag/build_catalog.py                 # write catalog.md + .json
    python graphrag/build_catalog.py --print         # stdout, write nothing

Runs in EITHER environment: needs the neo4j driver only, no langchain.
Run it AFTER link_products_to_hts.py, i.e. at the very end of a graph build.
"""

import os
import re
import json
import argparse
import datetime
import pathlib

import certifi
from dotenv import load_dotenv
from neo4j import GraphDatabase

import catalog_semantics as sem

HERE = pathlib.Path(__file__).resolve().parent
os.environ.setdefault("SSL_CERT_FILE", certifi.where())
load_dotenv(HERE / ".env")

# 6 was not enough, and alphabetical order made it worse: for 76 :Product
# nodes it showed 'Adult Exercise Equipment' through 'Battery Cell' and
# nothing else, so a model asking about books or footwear had no idea those
# existed and guessed compound phrases that match nothing. Spread the sample
# across the whole range instead of taking the head of it.
SAMPLE_PER_LABEL = 24
MIN_FILL_TO_TRUST = 0.30      # below this, warn the model off filtering on it


def connect():
    uri = os.getenv("NEO4J_URI")
    if not uri:
        raise SystemExit("NEO4J_URI not set (graphrag/.env missing?)")
    return GraphDatabase.driver(
        uri, auth=(os.getenv("NEO4J_USERNAME"), os.getenv("NEO4J_PASSWORD")))


def collect(session):
    """Everything measurable, in exact counts. Returns a plain dict."""
    q = lambda c, **p: [r.data() for r in session.run(c, **p)]

    labels = q("""
        MATCH (n) UNWIND labels(n) AS l
        RETURN l AS label, count(*) AS n ORDER BY n DESC""")

    # Patterns with real counts. This is the heart of the catalog: it
    # separates "the schema allows this" from "the data contains this".
    patterns = q("""
        MATCH (a)-[r]->(b)
        UNWIND labels(a) AS la UNWIND labels(b) AS lb
        WITH la, type(r) AS rel, lb, count(*) AS n
        WHERE la <> '__Entity__' AND lb <> '__Entity__'
        RETURN la AS start, rel, lb AS end, n ORDER BY n DESC""")

    # Property fill rate per label. "The property exists" and "the property
    # has a value" are different questions, and only the second one matters
    # when deciding what to filter on.
    props = {}
    for row in labels:
        label = row["label"]
        # Redact at the source, not at render time. An earlier version hid
        # isolated labels only in the Markdown, leaving catalog.json holding
        # Customer's field inventory -- email, lifetime_value and the rest.
        # No values, but the field list alone is a ready-made draft for an
        # unauthorised query, and the JSON is the artifact that gets committed
        # and loaded into prompts. Hiding it in one renderer was hiding it in
        # the wrong place.
        if label in sem.ISOLATED_LABELS:
            props[label] = []
            continue
        keys = q(f"""
            MATCH (n:`{label}`) UNWIND keys(n) AS k
            RETURN DISTINCT k AS key""")
        total = row["n"]
        props[label] = []
        for k in [x["key"] for x in keys]:
            filled = q(f"""
                MATCH (n:`{label}`) WHERE n.`{k}` IS NOT NULL
                RETURN count(*) AS n""")[0]["n"]
            props[label].append({"key": k, "filled": filled, "total": total,
                                 "rate": round(filled / total, 3) if total else 0})
        props[label].sort(key=lambda p: -p["rate"])

    # Sample ids, so the model can match the real spelling instead of
    # guessing. Isolated labels are counted above but never sampled here.
    samples = {}
    for row in labels:
        label = row["label"]
        if label in sem.NO_SAMPLE_LABELS or label == "__Entity__":
            continue
        got = q(f"""
            MATCH (n:`{label}`) WHERE n.id IS NOT NULL
            RETURN n.id AS id ORDER BY n.id""")
        ids = [str(g["id"]) for g in got]
        if len(ids) > SAMPLE_PER_LABEL:
            # Even stride over the sorted list: keeps the sample alphabetically
            # readable while covering the whole range rather than its head.
            step = len(ids) / SAMPLE_PER_LABEL
            ids = [ids[int(i * step)] for i in range(SAMPLE_PER_LABEL)]
        if ids:
            samples[label] = ids

    rels = q("""
        MATCH ()-[r]->() RETURN type(r) AS rel, count(*) AS n ORDER BY n DESC""")

    return {"labels": labels, "patterns": patterns, "properties": props,
            "samples": samples, "relationships": rels}


def drift(data):
    """Labels and relationships the authored half does not cover yet.

    Reported loudly on purpose. A catalog that silently goes stale is exactly
    the failure this project has hit before -- documentation describing a path
    the graph did not have, and a model following it into a wrong answer.
    """
    seen_labels = {r["label"] for r in data["labels"]}
    seen_rels = {r["rel"] for r in data["relationships"]}
    return {
        "labels_without_meaning": sorted(seen_labels - set(sem.NODES)),
        "rels_without_meaning": sorted(seen_rels - set(sem.RELATIONSHIPS)),
        "meaning_without_data": sorted(
            (set(sem.NODES) - seen_labels) | (set(sem.RELATIONSHIPS) - seen_rels)),
    }


def render(data, gaps):
    """Human- and model-readable Markdown. Every section says whether it was
    measured or written, so a reader can tell what is load-bearing."""
    now = datetime.date.today().isoformat()
    out = [f"# 图谱 Catalog\n",
           f"> 生成于 {now}。**[实测]** 段由 build_catalog.py 每次建图后重算；",
           f"> **[人工]** 段来自 catalog_semantics.py，需要人维护。\n"]

    out.append("## 节点类型  [实测 + 人工]\n")
    out.append("| 标签 | 数量 | 含义 |")
    out.append("|---|---|---|")
    for r in data["labels"]:
        meaning = sem.NODES.get(r["label"], "**（缺少人工说明）**")
        iso = " 🔒" if r["label"] in sem.ISOLATED_LABELS else ""
        out.append(f"| `{r['label']}`{iso} | {r['n']} | {meaning} |")
    out.append("\n🔒 = 隔离数据，生成式查询不得访问。\n")

    out.append("## 关系类型  [实测 + 人工]\n")
    out.append("| 关系 | 条数 | 含义 |")
    out.append("|---|---|---|")
    for r in data["relationships"]:
        meaning = sem.RELATIONSHIPS.get(r["rel"], "**（缺少人工说明）**")
        out.append(f"| `{r['rel']}` | {r['n']} | {meaning} |")

    out.append("\n## 数据中实际存在的连接模式  [实测]\n")
    out.append("**注意这里是实际条数，不是 schema 上的可能性。**"
               "条数少的模式即使在 schema 里存在，也很可能不是表达该事实的主要方式。\n")
    out.append("```")
    for r in data["patterns"]:
        out.append(f"({r['start']})-[:{r['rel']}]->({r['end']})   {r['n']}")
    out.append("```\n")

    out.append("## 实体 id 样例  [实测]\n")
    out.append("用于确认真实拼写与大小写约定。"
               "隔离标签只计数、不取样，避免把客户数据带进 prompt。\n")
    for label, ids in sorted(data["samples"].items()):
        out.append(f"- `{label}`：{', '.join(repr(i) for i in ids)}")

    out.append("\n## 属性填充率  [实测]\n")
    out.append(f"填充率低于 {int(MIN_FILL_TO_TRUST*100)}% 的属性**不要用作过滤条件**，"
               "大概率返回空结果。\n")
    out.append("隔离标签的属性清单不在此列出。这份 catalog 会被注入查询生成的 "
               "prompt，而列出 `Customer.email`、`Customer.lifetime_value` 等于"
               "告诉模型隔离数据里有哪些字段、叫什么名字 —— 那是一份现成的"
               "越权查询草稿，即使这里没有任何具体取值。\n")
    out.append("| 标签 | 属性 | 填充 | 可用于过滤 |")
    out.append("|---|---|---|---|")
    for label, plist in sorted(data["properties"].items()):
        if label in sem.ISOLATED_LABELS:
            out.append(f"| `{label}` 🔒 | *（隔离，不列出）* | — | — |")
            continue
        for p in plist:
            ok = "是" if p["rate"] >= MIN_FILL_TO_TRUST else "**否**"
            out.append(f"| `{label}` | `{p['key']}` | "
                       f"{p['filled']}/{p['total']} ({p['rate']:.0%}) | {ok} |")

    if any(gaps.values()):
        out.append("\n## ⚠ 需要人工补充\n")
        for key, title in (("labels_without_meaning", "图里有、但 catalog_semantics.py 没写的标签"),
                           ("rels_without_meaning", "图里有、但没写的关系"),
                           ("meaning_without_data", "写了说明、但图里已经没有的（可能已过时）")):
            if gaps[key]:
                out.append(f"- **{title}**：{', '.join('`'+g+'`' for g in gaps[key])}")

    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--print", dest="to_stdout", action="store_true",
                    help="打印到屏幕，不写文件")
    args = ap.parse_args()

    drv = connect()
    db = os.getenv("NEO4J_DATABASE", "neo4j")
    with drv.session(database=db) as s:
        data = collect(s)
    drv.close()

    gaps = drift(data)
    md = render(data, gaps)

    if args.to_stdout:
        print(md)
    else:
        (HERE / "catalog.md").write_text(md, encoding="utf-8")
        (HERE / "catalog.json").write_text(
            json.dumps({"generated": datetime.date.today().isoformat(),
                        "derived": data,
                        "authored": {"nodes": sem.NODES,
                                     "relationships": sem.RELATIONSHIPS,
                                     "isolated_labels": sem.ISOLATED_LABELS},
                        "gaps": gaps},
                       ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"写入 {HERE/'catalog.md'}")
        print(f"写入 {HERE/'catalog.json'}")

    n_lab = len(data["labels"])
    n_pat = len(data["patterns"])
    print(f"\n{n_lab} 个标签 / {len(data['relationships'])} 种关系 / "
          f"{n_pat} 种实际连接模式")
    for key, title in (("labels_without_meaning", "缺人工说明的标签"),
                       ("rels_without_meaning", "缺人工说明的关系"),
                       ("meaning_without_data", "说明已过时")):
        if gaps[key]:
            print(f"  ⚠ {title}: {gaps[key]}")
    if not any(gaps.values()):
        print("  人工说明与实测结构一致，无缺口")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
link_products_to_hts.py
-------------------------------------------------------------------
Connect the catalogue (:CatalogProduct, from MySQL) to the customs taxonomy
(:Htscode, from the documents), which is the edge that makes cross-source
multi-hop possible.

THIS IS A COARSE, DELIBERATE APPROXIMATION -- read before using the results.

Mapping is by (category, sub_category) to an HTS CHAPTER, not to a real
tariff line. A chapter is two digits and covers a whole class of goods;
actual customs classification needs the 6-10 digit heading and depends on
material, function and construction. Nothing here is customs advice.

Two alternatives were rejected on purpose:
  - having the local model classify all 40 products: free, but writes
    unverified model output into the graph, which contradicts the rule this
    project applies everywhere else -- do not trust the proposer.
  - classifying by hand: accurate, but not something to fake.

So the edge records how it was made:
    (:CatalogProduct)-[:CLASSIFIED_AS {method:'category-heuristic',
                                       precision:'chapter'}]->(:Htscode)
A query can therefore tell a heuristic link from a real one, and a reader of
the graph is not misled about how much the classification is worth.

IMPORTANT -- what this does NOT claim. Linking a product to chapter 85, where
lithium batteries (8507.60) also sit, does NOT mean the product is subject to
Section 301. Chapter membership narrows where to look; it does not decide
liability. No edge asserting "this product is affected" is created, and the
demo query below is phrased as "which codes in my products' chapters are
affected", not "which of my products are affected".

Usage:
    python link_products_to_hts.py --dry-run
    python link_products_to_hts.py
"""

import argparse

import conn
from langchain_neo4j import Neo4jGraph

# HTS chapters referenced below, with plain descriptions so the graph is
# readable without a tariff schedule to hand.
CHAPTERS = {
    "33": "精油、化妆品与洗护用品",
    "42": "皮革制品",
    "44": "木及木制品",
    "49": "书籍、报纸及印刷品",
    "61": "针织或钩编的服装",
    "62": "非针织非钩编的服装",
    "63": "其他纺织制成品",
    "64": "鞋靴",
    "65": "帽类",
    "73": "钢铁制品",
    "84": "机械器具（含计算机及外围设备）",
    "85": "电机、电气设备及零件",
    "94": "家具、寝具及类似填充制品",
    "95": "玩具、游戏及运动用品",
}

# (category, sub_category) -> chapter. sub_category matters: "Electronics"
# alone spans both 84 (computers and peripherals) and 85 (electrical
# apparatus), which is exactly the kind of split a category-only mapping
# would paper over.
MAPPING = {
    ("Electronics", "Audio"):          "85",
    ("Electronics", "Displays"):       "85",
    ("Electronics", "Smart Home"):     "85",
    ("Electronics", "Accessories"):    "85",
    ("Electronics", "Input Devices"):  "84",
    ("Electronics", "Storage"):        "84",

    ("Clothing", "Bottoms"):           "62",
    ("Clothing", "Outerwear"):         "62",
    ("Clothing", "Tops"):              "61",
    ("Clothing", "Activewear"):        "61",
    ("Clothing", "Footwear"):          "64",

    ("Books", "Technology"):           "49",
    ("Books", "Reference"):            "49",
    ("Books", "Language"):             "49",

    ("Home & Kitchen", "Cookware"):      "73",
    ("Home & Kitchen", "Kitchen Tools"): "44",
    ("Home & Kitchen", "Appliances"):    "85",
    ("Home & Kitchen", "Bedding"):       "63",

    ("Sports", "Fitness"):   "95",
    ("Sports", "Outdoor"):   "95",
    ("Sports", "Cycling"):   "65",
    ("Sports", "Wearable"):  "85",

    ("Beauty", "Skincare"):   "33",
    ("Beauty", "Oral Care"):  "85",
    ("Beauty", "Hair Care"):  "33",

    ("Pet Supplies", "Dogs"): "94",
    ("Pet Supplies", "Cats"): "85",
}

# Detailed codes that appear in the graph, and the chapter each belongs to.
# This hierarchy is factual, unlike the category mapping above: 8507.60 really
# is inside chapter 85, and the first two digits of a code ARE its chapter.
#
# MAINTENANCE RULE: only list a code that some document in company_docs/
# actually mentions. The load below uses MATCH on both ends, so a code no
# document produced is simply a no-op -- but an entry here that no document
# backs is a claim the graph cannot support, and it will quietly rot.
#
# Each block is the set of headings introduced by one document. Adding a
# document means adding its headings here, then re-running this script.
CODE_TO_CHAPTER = {
    # battery_compliance_zh.md / section301_zh.md
    "8507.60": "85",

    # hts_classification_en.md -- gloves, split by material
    "4203":    "42",
    "6116":    "61",
    "6216":    "62",

    # textiles_apparel_zh.md
    "6110":    "61",   # knitted tops and sweatshirts
    "6203":    "62",   # woven menswear
    "6204":    "62",   # woven womenswear
    "6302":    "63",   # bed and table linen
    "6404":    "64",   # footwear, textile uppers
    "6505":    "65",   # knitted headgear

    # computers_peripherals_en.md
    "8471":    "84",   # automatic data processing machines
    "8471.60": "84",   # input / output units
    "8471.70": "84",   # storage units

    # cosmetics_fda_zh.md
    "3304":    "33",   # beauty and make-up preparations
    "3305":    "33",   # hair preparations
    "3307":    "33",   # oral hygiene and other preparations

    # toys_sporting_goods_en.md
    "9503":    "95",   # toys
    "9506":    "95",   # general exercise and sports equipment

    # steel_derivatives_232_zh.md
    "7323":    "73",   # table and kitchen articles of iron or steel

    # footwear_headgear_en.md
    "6404":    "64",   # footwear, textile uppers
    "6505":    "65",   # knitted headgear

    # wood_furniture_zh.md
    "4419":    "44",   # tableware and kitchenware of wood or bamboo
    "9403":    "94",   # other furniture and parts
    "9404":    "94",   # mattresses, cushions and other stuffed bedding

    # printed_matter_en.md
    "4901":    "49",   # printed books and brochures
    "4905":    "49",   # maps, charts and atlases
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    conn.load_env()
    graph = Neo4jGraph(**conn.neo4j_kwargs())

    products = graph.query("""
        MATCH (p:CatalogProduct)
        RETURN p.id AS id, p.name AS name, p.category AS category,
               p.sub_category AS sub_category, p.is_digital AS is_digital
        ORDER BY p.id
    """)

    planned, skipped, unmapped = [], [], []
    for p in products:
        if p["is_digital"]:
            skipped.append(p)                 # no physical import, no HTS
            continue
        ch = MAPPING.get((p["category"], p["sub_category"]))
        if ch is None:
            unmapped.append(p)
            continue
        planned.append({"id": p["id"], "chapter": ch, "name": p["name"]})

    print(f"=== 计划 ===")
    print(f"  可映射 {len(planned)} / 数字商品跳过 {len(skipped)} / "
          f"未覆盖 {len(unmapped)}")
    by_ch = {}
    for r in planned:
        by_ch.setdefault(r["chapter"], []).append(r["name"])
    for ch in sorted(by_ch):
        print(f"    第 {ch} 章 {CHAPTERS[ch]}：{len(by_ch[ch])} 个商品")
        for n in by_ch[ch][:3]:
            print(f"        {n}")
        if len(by_ch[ch]) > 3:
            print(f"        …… 另 {len(by_ch[ch]) - 3} 个")
    if unmapped:
        print("  未覆盖（需要补映射表）：")
        for p in unmapped:
            print(f"    {p['category']} / {p['sub_category']}  {p['name']}")
    if skipped:
        print(f"  数字商品（无实物进口，不归类）：{len(skipped)} 个")

    if args.dry_run:
        print("\n--dry-run：未写入。")
        return

    print("\n=== 写入 ===")
    graph.query("""
        UNWIND $rows AS r
        MERGE (h:Htscode {id: r.chapter})
        SET h.description = r.description, h.level = 'chapter'
    """, {"rows": [{"chapter": c, "description": d}
                   for c, d in CHAPTERS.items()]})
    print(f"    章节节点 {len(CHAPTERS)} 个")

    graph.query("""
        UNWIND $rows AS r
        MATCH (code:Htscode {id: r.code}), (ch:Htscode {id: r.chapter})
        MERGE (code)-[:PART_OF]->(ch)
    """, {"rows": [{"code": c, "chapter": ch}
                   for c, ch in CODE_TO_CHAPTER.items()]})
    print(f"    既有编码挂到章下 {len(CODE_TO_CHAPTER)} 条")

    graph.query("""
        UNWIND $rows AS r
        MATCH (p:CatalogProduct {id: r.id}), (h:Htscode {id: r.chapter})
        MERGE (p)-[rel:CLASSIFIED_AS]->(h)
        SET rel.method = 'category-heuristic', rel.precision = 'chapter'
    """, {"rows": planned})
    print(f"    商品归章 {len(planned)} 条（已标注 method/precision）")

    print("\n=== 跨数据源多跳现在可以走通了 ===")
    rows = graph.query("""
        MATCH (c:Customer {id: $cid})-[:PLACED]->(:Order)
              -[:CONTAINS]->(p:CatalogProduct)
              -[:CLASSIFIED_AS]->(ch:Htscode)
        OPTIONAL MATCH (code:Htscode)-[:PART_OF]->(ch)
        OPTIONAL MATCH (code)-[:SUBJECT_TO|APPLIES_TO]->(x)
        RETURN p.name AS 商品, ch.id AS 所属章, ch.description AS 章说明,
               collect(DISTINCT code.id) AS 该章内已知编码,
               collect(DISTINCT x.id) AS 相关法规或费用
    """, {"cid": 1})
    for r in rows:
        print(f"    {r['商品']}")
        print(f"        第 {r['所属章']} 章 · {r['章说明']}")
        if r["该章内已知编码"] and r["该章内已知编码"] != [None]:
            print(f"        该章内已知编码：{r['该章内已知编码']}"
                  f"  相关：{r['相关法规或费用']}")

    print("\n注意：商品落在第 85 章、而 8507.60（锂电池）也在第 85 章，")
    print("      这只说明「该往哪里查」，不等于该商品受 301 影响。")
    print("      本脚本刻意不创建任何断言「此商品受影响」的边。")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
graph_search.py
-------------------------------------------------------------------
Query side of the knowledge graph, for use by mcp_server.py.

WHY TEMPLATES AND NOT MODEL-WRITTEN CYPHER.

graphrag/graph_qa.py lets the model write Cypher freely. That is fine there:
it is a standalone experiment over public document data. It is NOT fine here,
because this graph now also holds 500 customers and 1001 orders, and the
whole project's security rule is that isolation belongs in the data layer,
never in the model's good behaviour -- a prompt injection would otherwise be
one sentence away from reading someone else's orders.

So the queries are fixed here, server-side, exactly like the parameterised
SQL in mcp_server.py. The caller picks a template by name; customer_id is
injected from the JWT and is never accepted from the caller. The model's only
influence is choosing a template and supplying a product keyword.

The cost of this is real: only the questions with a template can be answered.
That is the same trade this project already made for tool selection, and for
the same reason.

Dependencies are deliberately light -- the neo4j driver only. Building the
graph needs langchain-neo4j and langchain-experimental, which conflict with
the main environment's langchain; those stay in graphrag/.venv-graph. Reading
it needs none of that.
"""

import os
import re

import certifi
from dotenv import load_dotenv
from neo4j import GraphDatabase

# Python on Windows builds its trust store from the Windows certificate store,
# which here cannot chain Aura's certificate. certifi's bundle can, and using
# it keeps full verification on. See graphrag/conn.py for the diagnosis.
os.environ.setdefault("SSL_CERT_FILE", certifi.where())

_ENV = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    "graphrag", ".env")
load_dotenv(_ENV)

_driver = None

# Belt and braces: every template below is a read, but the guard means a typo
# or a future edit cannot silently turn one into a write.
_MUTATING = re.compile(
    r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|FOREACH|LOAD\s+CSV)\b",
    re.IGNORECASE)


def _get_driver():
    global _driver
    if _driver is None:
        uri = os.getenv("NEO4J_URI")
        if not uri:
            raise RuntimeError("NEO4J_URI not set (graphrag/.env missing?)")
        _driver = GraphDatabase.driver(
            uri, auth=(os.getenv("NEO4J_USERNAME"), os.getenv("NEO4J_PASSWORD")))
    return _driver


def is_ready() -> bool:
    """True if the graph is reachable and has been built."""
    try:
        rows = _run("MATCH (n) RETURN count(n) AS n", {})
        return rows[0]["n"] > 0
    except Exception:
        return False


def _run(cypher: str, params: dict) -> list:
    if _MUTATING.search(cypher):
        raise ValueError("refused: template is not read-only")
    drv = _get_driver()
    db = os.getenv("NEO4J_DATABASE", "neo4j")
    with drv.session(database=db) as s:
        return [r.data() for r in s.run(cypher, **params)]


# ---------------------------------------------------------------------------
# Templates
#
# "isolated" ones read the logged-in user's own rows and MUST carry
# $customer_id. "public" ones touch no customer data at all.
# ---------------------------------------------------------------------------
TEMPLATES = {
    "my_product_chapters": {
        "scope": "isolated",
        "description": "本人订单里的商品分别属于哪些 HTS 章节",
        "cypher": """
            MATCH (:Customer {id: $customer_id})-[:PLACED]->(:Order)
                  -[:CONTAINS]->(p:CatalogProduct)-[:CLASSIFIED_AS]->(ch:Htscode)
            RETURN ch.id AS chapter, ch.description AS chapter_desc,
                   collect(DISTINCT p.name)[0..8] AS products,
                   count(DISTINCT p) AS product_count
            ORDER BY product_count DESC
        """,
    },

    "my_regulated_products": {
        "scope": "isolated",
        "description": ("本人买过的商品，其所属 HTS 章内存在受法规约束的编码"
                        "（跨数据源：订单来自 MySQL，法规来自文档）"),
        # WHY THIS IS A RULE AND NOT A LIST OF SHAPES.
        #
        # The first version required exactly
        #     (kind:Product)-[:SUBJECT_TO]->(:Costcomponent)
        # because that is what the battery documents happened to produce. As
        # the corpus grew on 2026-09-06 the extractor wrote the SAME KIND OF
        # FACT four more ways, all schema-valid -- schema.py defines
        # SUBJECT_TO as "Product/HTS -> Regulation", so the original template
        # was in fact narrower than the schema, not the other way round:
        #
        #     (:Product)-[:SUBJECT_TO]->(:Costcomponent)    battery docs
        #     (:Htscode)-[:SUBJECT_TO]->(:Costcomponent)    textiles, steel
        #     (:Product)-[:SUBJECT_TO]->(:Regulation)       toys (CPSIA, F963)
        #     (:Regulation)-[:APPLIES_TO]->(:Htscode)       computers (301/8471)
        #     (:Costcomponent)-[:APPLIES_TO]->(:Htscode)    cosmetics (301/3304)
        #
        # Chasing those one at a time is a losing game: the next document adds
        # a sixth. So the condition below is stated once, as a rule --
        #
        #     a code counts as regulated if the code itself, or a product kind
        #     classified to it, is linked by SUBJECT_TO or APPLIES_TO, IN
        #     EITHER DIRECTION, to a :Regulation or a :Costcomponent.
        #
        # Still closed (two relationship types, two target labels), just no
        # longer dependent on which direction the extractor happened to pick.
        #
        # This does NOT weaken anything that matters. Isolation is untouched
        # ($customer_id still comes from the JWT), and the claim is still only
        # "a code in your product's chapter carries a known rule" -- never
        # "your product is affected". The alternative was to reword the corpus
        # until the extractor emitted the one shape the template knew, i.e.
        # bending the documents to fit the code.
        #
        # KNOWN GAP, left alone on purpose: cosmetics_fda_zh.md also produced
        # (Cosmetics)-[:SUBJECT_TO]->(MoCRA) with (Cosmetics)-[:CLASSIFIED_AS]
        # ->(:Htscode "33") -- a rule attached to the CHAPTER, not to a code
        # inside it. Including that would change the claim from "a code in
        # your chapter is regulated" to "your chapter is regulated", which is
        # a weaker and vaguer statement. Not worth blurring the template for.
        "cypher": """
            MATCH (:Customer {id: $customer_id})-[:PLACED]->(:Order)
                  -[:CONTAINS]->(p:CatalogProduct)-[:CLASSIFIED_AS]->(ch:Htscode)
            MATCH (code:Htscode)-[:PART_OF]->(ch)
            OPTIONAL MATCH (code)-[:SUBJECT_TO|APPLIES_TO]-(direct)
                WHERE direct:Costcomponent OR direct:Regulation
            OPTIONAL MATCH (kind:Product)-[:CLASSIFIED_AS]->(code)
            OPTIONAL MATCH (kind)-[:SUBJECT_TO|APPLIES_TO]-(via)
                WHERE via:Costcomponent OR via:Regulation
            WITH p, ch, code,
                 collect(DISTINCT kind.id) AS kinds,
                 collect(DISTINCT direct.id) + collect(DISTINCT via.id) AS rules
            WHERE size(rules) > 0
            RETURN p.name AS product, ch.id AS chapter,
                   code.id AS related_code, kinds AS related_kinds,
                   rules AS related_rules
            ORDER BY product, related_code
        """,
    },

    "my_product_requirements": {
        "scope": "isolated",
        "description": ("本人买过的每一件商品，其品类涉及的法规与合规要求"
                        "（证书 / 检测 / 标签 / 申报，与关税无关）"),
        # Rewritten 2026-11-10 after the benchmark/ evaluation, where this
        # template scored 0% for both models. Three defects, all silent:
        #
        #   1. It only collected :Requirement nodes. Many answers ARE the
        #      regulation (Lacey Act, Section 232, 16 CFR 1632), and the
        #      Lacey requirement hangs off the regulation, not off the kind.
        #   2. It only followed (kind)-[:SUBJECT_TO]->(:Regulation). The
        #      extractor also wrote (:Regulation)-[:APPLIES_TO]->(kind) --
        #      8 edges, Lacey and 16 CFR 1632/1633 among them. Same lesson
        #      my_regulated_products already learned: direction is not stable,
        #      so both relationship types are read in either direction.
        #   3. "WHERE size(requirements) > 0" dropped every product with no
        #      hit. The model then answered "none of your products" whether or
        #      not that was true -- a customer who bought a bamboo board was
        #      told nothing needed a plant declaration, because the board was
        #      not in the rows at all.
        #
        # One row per purchased product, always -- including digital goods
        # with no chapter (match_by = 'none'), so "none of them" is something
        # the rows show, not something the model infers from absence.
        #
        # How much to trust each rule is reported, not hidden, via `level`:
        #   matched          a kind under the product's chapter shares a word
        #                    with the product name (Bamboo Cutting Board Set
        #                    -> Bamboo Cutting Board). The strongest link the
        #                    data offers.
        #   chapter_guess    nothing matched by name, so every specific kind
        #                    in the chapter is listed. The product may be
        #                    none of them.
        #   chapter_general  the chapter's general kind (Wood Product -> 44,
        #                    Furniture -> 94). Applies only if the product
        #                    really is one; the chapter mapping alone does
        #                    not say so.
        # Rules on a general kind reach a specific one through PART_OF
        # (Lithium-Ion Battery -> Lithium Battery), up to two hops.
        # Kinds with no rule at all are left out to keep the rows short --
        # gemma4-fast has a 4096 context.
        "cypher": """
            MATCH (:Customer {id: $customer_id})-[:PLACED]->(:Order)
                  -[:CONTAINS]->(p:CatalogProduct)
            WITH DISTINCT p
            OPTIONAL MATCH (p)-[:CLASSIFIED_AS]->(ch:Htscode)
            WITH p, ch,
                 CASE WHEN ch IS NULL THEN []
                      ELSE [(g:Product)-[:CLASSIFIED_AS]->(ch) | g] END AS general
            WITH p, ch, general,
                 CASE WHEN ch IS NULL THEN []
                      ELSE [(s:Product)-[:CLASSIFIED_AS]->(:Htscode)-[:PART_OF]->(ch)
                            WHERE NOT s IN general | s] END AS specific0,
                 [w IN split(toLower(p.name), ' ') WHERE size(w) > 2] AS ptoks
            WITH p, ch, general, ptoks,
                 reduce(acc = [], x IN specific0 |
                        CASE WHEN x IN acc THEN acc ELSE acc + x END) AS specific
            WITH p, ch, general, specific,
                 [k IN specific WHERE any(w IN split(toLower(k.id), ' ')
                                          WHERE size(w) > 2 AND w IN ptoks)] AS matched
            WITH p, ch,
                 CASE WHEN ch IS NULL THEN 'none'
                      WHEN size(matched) > 0 THEN 'name'
                      ELSE 'chapter' END AS match_by,
                 [k IN (CASE WHEN size(matched) > 0 THEN matched ELSE specific END) |
                     {k: k, level: CASE WHEN size(matched) > 0 THEN 'matched'
                                        ELSE 'chapter_guess' END}]
                 + [k IN general | {k: k, level: 'chapter_general'}] AS cands
            UNWIND (CASE WHEN size(cands) = 0 THEN [null] ELSE cands END) AS c
            WITH p, ch, match_by, c.k AS k, c.level AS level
            WITH p, ch, match_by, k, level,
                 CASE WHEN k IS NULL THEN [] ELSE
                   [(k)-[:PART_OF*0..2]->(:Product)-[:SUBJECT_TO|APPLIES_TO]-(r:Regulation)
                     | r.id] END AS regs0,
                 CASE WHEN k IS NULL THEN [] ELSE
                   [(k)-[:PART_OF*0..2]->(:Product)-[:SUBJECT_TO|APPLIES_TO|REQUIRES]-(q:Requirement)
                     | q.id]
                   + [(k)-[:PART_OF*0..2]->(:Product)-[:SUBJECT_TO|APPLIES_TO]-(:Regulation)
                        -[:REQUIRES]->(q:Requirement) | q.id] END AS reqs0
            WITH p, ch, match_by, k, level,
                 reduce(a = [], x IN regs0 | CASE WHEN x IN a THEN a ELSE a + x END) AS regs,
                 reduce(a = [], x IN reqs0 | CASE WHEN x IN a THEN a ELSE a + x END) AS reqs
            WITH p, ch, match_by,
                 collect(CASE WHEN size(regs) + size(reqs) > 0
                              THEN {kind: k.id, level: level,
                                    regulations: regs, requirements: reqs} END) AS rules
            RETURN p.name AS product, ch.id AS chapter, match_by, rules
            ORDER BY product
        """,
        # Shown to the answering model with the rows; replaces the generic
        # chapter note for this template because the rows now say more.
        "note": ("每件已购商品一行。rules 为空表示图谱中没有该商品的已知法规或要求；"
                 "chapter 为空表示数字商品或未映射，不涉及实物进口。"
                 "level=matched：按商品名匹配到的品类，最可靠；"
                 "level=chapter_guess：商品名没有匹配到任何品类，只是同一章里的品类，"
                 "商品很可能不属于它们；"
                 "level=chapter_general：该章的通用品类，只有商品确实属于这个品类时规则才适用。"
                 "回答时按这三档区分把握程度，不要把 chapter_guess 或 chapter_general "
                 "的规则直接说成该商品必须满足的要求。商品到章的映射为品类级近似，"
                 "不构成报关归类。"),
    },

    "cost_breakdown": {
        "scope": "public",
        "description": ("某项成本由哪些部分构成，以及每部分受哪条法规影响、"
                        "是否只对特定国家适用（需 'cost'，如 '到岸价' / 'landed'）"),
        # This is the template that answers, from data, the question this
        # project once used to justify the graph and then had to retract --
        # "which part of the landed cost changes because of the China
        # tariffs?" It comes back as one row: Section 301 Additional Duty is
        # PART_OF Landed Cost and APPLIES_TO China. Worth having as a template
        # rather than as prose in a design document, precisely because the
        # prose version turned out to be describing a path that did not exist.
        "cypher": """
            MATCH (whole:Costcomponent)
            WHERE toLower(toString(whole.id)) CONTAINS toLower($cost)
            OPTIONAL MATCH (part:Costcomponent)-[:PART_OF]->(whole)
            OPTIONAL MATCH (part)-[:APPLIES_TO]->(cty:Country)
            OPTIONAL MATCH (reg:Regulation)-[:AFFECTS]->(part)
            OPTIONAL MATCH (sub:Costcomponent)-[:PART_OF]->(part)
            RETURN whole.id AS cost, part.id AS component,
                   collect(DISTINCT sub.id) AS sub_components,
                   collect(DISTINCT cty.id) AS country_specific,
                   collect(DISTINCT reg.id) AS affected_by
            ORDER BY cost, component
        """,
    },

    "regulation_scope": {
        "scope": "public",
        "description": ("某条法规的范围：属于哪部上位法、适用于什么、要求什么、"
                        "谁受它约束（需 'regulation'，如 'Section 301' / 'CPSIA'）"),
        # Reads the regulation side of the graph, which no earlier template
        # entered from. Returns only public document-derived facts: no
        # customer, order or catalogue data is touched, so this needs no
        # isolation.
        "cypher": """
            MATCH (reg:Regulation)
            WHERE toLower(toString(reg.id)) CONTAINS toLower($regulation)
            OPTIONAL MATCH (reg)-[:PART_OF]->(parent:Regulation)
            OPTIONAL MATCH (reg)-[:APPLIES_TO|AFFECTS]->(scope)
            OPTIONAL MATCH (reg)-[:REQUIRES]->(req:Requirement)
            OPTIONAL MATCH (bound)-[:SUBJECT_TO]->(reg)
            RETURN reg.id AS regulation,
                   collect(DISTINCT parent.id) AS part_of,
                   collect(DISTINCT scope.id) AS applies_to,
                   collect(DISTINCT req.id) AS requires,
                   collect(DISTINCT bound.id) AS binds
            ORDER BY regulation
        """,
    },

    "also_bought": {
        "scope": "public",
        "description": "与某商品出现在同一订单中的其他商品（仅聚合计数）",
        # Aggregate only. No customer identity is returned, so this exposes a
        # co-purchase statistic rather than anyone's order history.
        "cypher": """
            MATCH (a:CatalogProduct)<-[:CONTAINS]-(o:Order)
                  -[:CONTAINS]->(b:CatalogProduct)
            WHERE toLower(a.name) CONTAINS toLower($product) AND a.id <> b.id
            RETURN b.name AS product, b.category AS category,
                   count(o) AS together_in_orders
            ORDER BY together_in_orders DESC LIMIT 8
        """,
    },

    "chapter_rules": {
        "scope": "public",
        "description": "某 HTS 章内已知的编码及其涉及的法规或费用",
        # Same rule as my_regulated_products above -- see the comment
        # there. Keeping the two templates in step matters: a user who asks
        # "第 95 章有什么规定" and one who asks "我买的东西受什么影响" must not
        # get answers built from different halves of the same data.
        "cypher": """
            MATCH (ch:Htscode {id: $chapter})
            OPTIONAL MATCH (code:Htscode)-[:PART_OF]->(ch)
            OPTIONAL MATCH (code)-[:SUBJECT_TO|APPLIES_TO]-(direct)
                WHERE direct:Costcomponent OR direct:Regulation
            OPTIONAL MATCH (kind:Product)-[:CLASSIFIED_AS]->(code)
            OPTIONAL MATCH (kind)-[:SUBJECT_TO|APPLIES_TO]-(via)
                WHERE via:Costcomponent OR via:Regulation
            RETURN ch.id AS chapter, ch.description AS chapter_desc,
                   collect(DISTINCT code.id) AS codes,
                   collect(DISTINCT kind.id) AS kinds,
                   collect(DISTINCT direct.id) + collect(DISTINCT via.id) AS rules
        """,
    },
}


def list_templates() -> dict:
    return {k: {"scope": v["scope"], "description": v["description"],
                "needs": [n for n in FREE_TEXT_PARAMS if f"${n}" in v["cypher"]]}
            for k, v in TEMPLATES.items()}


# Free-text arguments a template may declare by using $name in its Cypher.
# Data-driven on purpose: adding a template must not mean editing search().
# Every one of these is bound as a QUERY PARAMETER, never interpolated into
# the Cypher string -- the caller supplies a value, never a fragment of query.
FREE_TEXT_PARAMS = {
    "product":    "a product keyword, e.g. 'yoga mat'",
    "chapter":    "an HTS chapter, e.g. '85'",
    "cost":       "a cost name, e.g. 'landed'",
    "regulation": "a regulation name, e.g. 'Section 301'",
}


# People ask by acronym; the graph stores what the documents spelled out.
# "CPSIA 要求提供哪些东西" routed correctly to regulation_scope and then
# returned zero rows, because CONTAINS 'cpsia' finds nothing inside
# "Consumer Product Safety Improvement Act". Aliasing belongs here rather than
# in the router: it is a fact about how this graph names things, and the same
# mismatch would hit any caller, not just route().
#
# Mapped to a DISTINCTIVE SUBSTRING of the stored id, not the full name, so a
# small difference in how the extractor titled a node does not break the
# lookup -- the templates all match with CONTAINS.
ALIASES = {
    "cpsia":  "consumer product safety improvement",
    "mocra":  "modernization of cosmetics",
    "tsca":   "tsca",
    "astm":   "astm",
    "lacey":  "lacey",
    "雷斯法案":  "lacey",
    "雷斯":    "lacey",
    "301 条款": "section 301",
    "301条款":  "section 301",
    "232 条款": "section 232",
    "232条款":  "section 232",
    "佛罗伦萨协定": "florence",
}


def _expand_alias(value: str) -> str:
    """Map a user's shorthand to something the stored ids actually contain."""
    key = value.strip().lower()
    if key in ALIASES:
        return ALIASES[key]
    # Also catch an acronym embedded in a longer phrase.
    for alias, expanded in ALIASES.items():
        if alias in key:
            return expanded
    return value


def search(query_type: str, current_customer_id: int, **kwargs) -> dict:
    """Run one template. current_customer_id comes from the JWT, never from
    the caller's arguments -- that is the whole point of doing this here."""
    tpl = TEMPLATES.get(query_type)
    if tpl is None:
        return {"error": f"unknown query_type '{query_type}'",
                "available": list(TEMPLATES)}

    params = {}
    if tpl["scope"] == "isolated":
        if not current_customer_id:
            return {"error": "this query needs a logged-in user"}
        params["customer_id"] = current_customer_id
    for name, hint in FREE_TEXT_PARAMS.items():
        if f"${name}" in tpl["cypher"]:
            value = kwargs.get(name)
            if not value:
                return {"error": f"'{query_type}' needs a '{name}': {hint}"}
            params[name] = _expand_alias(str(value))

    try:
        rows = _run(tpl["cypher"], params)
    except Exception as e:
        return {"error": f"graph query failed: {e}"}

    note = tpl.get("note")
    if note is None and query_type in ("my_product_chapters",
                                       "my_regulated_products"):
        note = ("商品到 HTS 章的映射为品类级近似（method=category-heuristic，"
                "precision=chapter），仅用于指示查询方向，不构成报关归类。")
    return {"query_type": query_type, "scope": tpl["scope"],
            "count": len(rows), "rows": rows, "note": note}

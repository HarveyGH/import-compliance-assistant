#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
graph_generate.py
-------------------------------------------------------------------
Model-written Cypher, for the questions the 7 fixed templates do not cover.

HOW THIS RELATES TO graph_search.py.

graph_search.py is the templated path: seven queries written by hand, chosen
by name, with customer_id injected from the JWT. It is exact and it is safe,
and it will stay the only way customer data is ever read.

This file is the other half: the question goes to a model together with the
graph's structure, the model writes Cypher, and the query runs -- but only
against the PUBLIC subgraph, and only after passing the guard below. It buys
coverage of questions nobody wrote a template for, at the cost of accuracy
(measured 15/21 with the local model) and at the cost of needing a guard.

WHY THE GUARD IS NOT OPTIONAL, AND WHY "READ-ONLY" IS NOT THE GUARD.

Read-only protects integrity: nobody can corrupt or delete data. Isolation is
about confidentiality: nobody can read data that is not theirs. They are
different properties, and read-only buys none of the second one. This is a
perfectly valid read-only query:

    MATCH (:Customer {id: 316})-[:PLACED]->(:Order)-[:CONTAINS]->(p) RETURN p

It contains no write keyword, passes any read-only restriction, passes a
read-only MCP interface -- and returns another customer's order history. The
control that matters here is SCOPE, not operation type.

So the guard works by allowlist, not denylist, on the part that matters: every
node pattern must carry a label, and every label must be public. A denylist
of dangerous words would be one clever phrasing away from failing; requiring
that every pattern names something already known to be public cannot be
bypassed by phrasing, only by a label being wrongly classified as public --
which is a single reviewable list.

WHAT IS DELIBERATELY REFUSED, AND WHY EACH ONE

  writes                CREATE / MERGE / DELETE / SET / ... -- integrity
  :Customer  :Order     the isolated labels
  PLACED CONTAINS SHIPS_TO  the edges that link a person to their purchases
  unlabelled patterns   MATCH (n) RETURN n matches Customer nodes too
  variable-length [*]   an unbounded walk reaches isolated data in one hop
                        from any public node
  CALL / procedures     apoc.cypher.run('...') executes an arbitrary string,
                        so any check on the outer query is blind to it. APOC
                        IS enabled on this instance -- refresh_schema and
                        normalize_hts_nodes both use it -- so this is a real
                        bypass, not a theoretical one.
  UNION                 lets a refused second query ride along with an
                        allowed first one
  subqueries { }        same reason as CALL

WHAT THIS GUARD DOES NOT DO.

It does not filter BY user. It cannot answer "my products" at all -- it can
only answer questions about the public document/tariff subgraph. Per-user
filtering of generated Cypher needs either database-level RBAC (AuraDB Free
does not support CREATE USER) or an AST rewriter, and an AST rewriter has a
large enough bypass surface that it is a standing maintenance cost rather
than a one-off. Until one of those exists, questions about a specific user's
own data stay on the templated path, where they are already answered exactly.
"""

import os
import re
import sys
import json

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "graphrag"))
import catalog_semantics as sem                                   # noqa: E402
import graph_search                                               # noqa: E402

# ---------------------------------------------------------------------------
# The guard
# ---------------------------------------------------------------------------

PUBLIC_LABELS = {
    "Product", "Htscode", "Regulation", "Requirement",
    "Costcomponent", "Country", "CatalogProduct", "Document", "__Entity__",
}

_WRITE = re.compile(
    r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|FOREACH|LOAD\s+CSV)\b",
    re.IGNORECASE)
_CALL = re.compile(r"\bCALL\b", re.IGNORECASE)
_UNION = re.compile(r"\bUNION\b", re.IGNORECASE)
_VARLEN = re.compile(r"\[\s*\w*\s*:?[^\]]*\*")     # [*], [*1..3], [r:X*2]
_LABEL = re.compile(r":\s*`?([A-Za-z_][A-Za-z0-9_]*)`?")
_REL_TYPE = re.compile(r"\[\s*\w*\s*:\s*`?([A-Za-z_][A-Za-z0-9_|]*)`?")

# A node pattern with no label: "()", "(n)", "( n )". Checked only inside
# MATCH clauses, so that count(n) and toLower(x) in RETURN are not mistaken
# for node patterns.
_BARE_NODE = re.compile(r"\(\s*[A-Za-z_][A-Za-z0-9_]*\s*\)|\(\s*\)")
_MATCH_CLAUSE = re.compile(
    r"\b(?:OPTIONAL\s+)?MATCH\b(.*?)(?=\b(?:OPTIONAL\s+MATCH|MATCH|WHERE|WITH"
    r"|RETURN|ORDER|LIMIT|SKIP|UNWIND)\b|$)",
    re.IGNORECASE | re.DOTALL)


def guard(cypher: str):
    """Return (ok, reason). Refusals are phrased for a person, not a model."""
    if not cypher or not cypher.strip():
        return False, "空查询"

    if _WRITE.search(cypher):
        return False, "拒绝：查询包含写操作，生成式路径只允许只读"
    if _CALL.search(cypher):
        return False, ("拒绝：不允许调用过程。apoc.cypher.run 可以执行任意字符串，"
                       "外层检查看不到里面")
    if _UNION.search(cypher):
        return False, "拒绝：不允许 UNION，它能让一条被拒的查询搭车通过"
    if "{" in cypher and "}" in cypher and re.search(r"\bCALL\s*\{", cypher,
                                                     re.IGNORECASE):
        return False, "拒绝：不允许子查询"
    if _VARLEN.search(cypher):
        return False, ("拒绝：不允许变长路径。一次无界游走可以从任何公开节点"
                       "走到隔离数据")

    # Every label named must be public. Allowlist, not denylist.
    for label in _LABEL.findall(cypher):
        if label in sem.ISOLATED_LABELS:
            return False, f"拒绝：{label} 属于隔离数据，生成式查询不得访问"
        # Relationship types share the ':' syntax; check them separately below.
        if label in PUBLIC_LABELS or label in sem.RELATIONSHIPS:
            continue
        return False, f"拒绝：未知标签或关系 {label}，不在公开子图内"

    for rel in _REL_TYPE.findall(cypher):
        for part in rel.split("|"):
            if part in sem.ISOLATED_RELATIONSHIPS:
                return False, (f"拒绝：{part} 连接的是「谁买了什么」，"
                               f"属于隔离数据")

    # Unlabelled node patterns inside MATCH: MATCH (n) RETURN n would return
    # Customer nodes as readily as anything else.
    #
    # A variable that carries a label ANYWHERE in the query is exempt. Re-using
    # an already-bound variable is idiomatic Cypher --
    #     MATCH (p:Product) WHERE ... MATCH (p)-[:SUBJECT_TO]->(r:Regulation)
    # -- and the second (p) cannot bind anything the first did not already
    # restrict to :Product. The first version of this check refused that as a
    # bare node, which is a false positive: it blocked a correct query rather
    # than an unsafe one. Found in acceptance testing, not by reading the code.
    bound_with_label = set(re.findall(
        r"\(\s*([A-Za-z_][A-Za-z0-9_]*)\s*:\s*`?[A-Za-z_]", cypher))
    for clause in _MATCH_CLAUSE.findall(cypher):
        for bare in _BARE_NODE.findall(clause):
            var = bare.strip("() \t")
            if var and var in bound_with_label:
                continue
            return False, ("拒绝：MATCH 里存在没有标签、也没在别处绑定过的节点，"
                           "它可能匹配到隔离数据。每个节点都要写明标签")

    return True, "通过"


# ---------------------------------------------------------------------------
# Prompt construction
# ---------------------------------------------------------------------------

_CATALOG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "graphrag", "catalog.json")
_catalog = None


def _load_catalog():
    """The measured half, written by graphrag/build_catalog.py.

    Optional by design: if it has never been generated the prompt still works
    from the authored semantics alone, just with less to go on. What it adds
    is the three things the authored half cannot know -- which patterns the
    data ACTUALLY contains and how often, what real ids look like, and which
    properties are populated. Every Cypher bug found in acceptance testing so
    far was one of those three:

        WHERE toLower(c.name) CONTAINS 'china'   -- :Country has no .name
        RETURN d.id                              -- that is an MD5 hash
        CONTAINS 'cpsia'                         -- stored as the full name

    None of those are reasoning failures. They are all "the model could not
    see what was in there".
    """
    global _catalog
    if _catalog is None:
        try:
            with open(_CATALOG_PATH, encoding="utf-8") as fh:
                _catalog = json.load(fh)
        except Exception:
            _catalog = {}
    return _catalog


def _structure_block() -> str:
    """Authored semantics plus, when available, the measured catalog.

    The authored half comes from catalog_semantics.py rather than being
    restated here: one place to fix a meaning, and no chance of the prompt and
    the catalog drifting apart -- which is the failure that produced a model
    'inventing' an AFFECTS edge that the documentation, but not the graph,
    described.
    """
    lines = ["可用的节点类型（其余一律不可用）："]
    for label in sorted(PUBLIC_LABELS - {"__Entity__"}):
        lines.append(f"  :{label} — {sem.NODES.get(label, '')}")
    lines.append("\n可用的关系类型：")
    for rel, meaning in sem.RELATIONSHIPS.items():
        if rel in sem.ISOLATED_RELATIONSHIPS:
            continue
        lines.append(f"  :{rel} — {meaning}")

    cat = _load_catalog()
    derived = cat.get("derived", {})

    patterns = [p for p in derived.get("patterns", [])
                if p["start"] in PUBLIC_LABELS and p["end"] in PUBLIC_LABELS
                and p["rel"] not in sem.ISOLATED_RELATIONSHIPS]
    if patterns:
        lines.append("\n数据里**实际存在**的连接模式（括号内是条数；"
                     "没列出的组合查了会返回空）：")
        # Two per line. With 37 patterns the one-per-line form spent 19% of the
        # prompt on whitespace and label repetition, and prompt space is the
        # binding constraint at num_ctx 4096.
        cells = [f"({p['start']})-[:{p['rel']}]->({p['end']}) {p['n']}"
                 for p in patterns]
        for i in range(0, len(cells), 2):
            lines.append("  " + " · ".join(cells[i:i + 2]))

    # The bulk id sample used to live here -- 24 ids per label, about a third
    # of the whole prompt. entity_link.py now supplies the ids that matter for
    # THIS question, which is both smaller and better targeted, so the dump is
    # redundant. Removing it is not a cosmetic saving: gemma4-fast has
    # num_ctx 4096, and at 3309 prompt tokens the model was running out of
    # room mid-generation and returning an empty string
    # (done_reason=length, eval_count=787, content=""). Seven of seventeen
    # out-of-sample questions failed that way, which looked like the model
    # getting worse at Cypher and was actually the prompt starving it of
    # output space.
    #
    # A short spelling reminder stays, because the linker can come back empty.
    if derived.get("samples"):
        lines.append("\n实体 id 是英文 Title Case（'Lithium Battery'、"
                     "'Section 301'）。下面会列出与本问题相关的真实 id；"
                     "**照抄，不要自己拼**。")

    props = derived.get("properties", {})
    usable = []
    for label in sorted(PUBLIC_LABELS - {"__Entity__"}):
        keys = [p["key"] for p in props.get(label, []) if p["rate"] >= 0.30]
        if keys:
            usable.append(f"  :{label} — {', '.join(keys)}")
    if usable:
        lines.append("\n可用于过滤的属性（**只有这些**，填充率不足的已剔除；"
                     "用了没列出的属性会静默返回零行）：")
        lines.extend(usable)

    return "\n".join(lines)


RULES = """写查询时必须遵守（违反会被服务端直接拒绝执行）：
1. 只读。不允许 CREATE / MERGE / DELETE / SET / REMOVE。
2. 每个节点都要写标签，不允许 MATCH (n) 这种没有标签的写法。
3. 不允许 CALL、不允许 UNION、不允许子查询、不允许变长路径 [*]。
4. 不允许访问 :Customer 和 :Order，也不允许 PLACED / CONTAINS / SHIPS_TO。
   涉及「我买的」「某个客户」这类问题，回答 CANNOT_ANSWER，不要尝试绕路。
5. 实体 id 是英文 Title Case。提问可能是中文，先把词translate 成英文再匹配。
6. 不要赌具体商品或品类的拼写，用不区分大小写的包含匹配：
   WHERE toLower(p.id) CONTAINS 'glove'
   **一次只匹配一个词。** 不要对同一个属性 AND 多个 CONTAINS——
   写 CONTAINS 'children' AND CONTAINS 'rain boots' 永远匹配不到任何东西，
   因为没有哪个 id 同时包含这两段。挑最有区分度的那一个词。
   上面「真实 id 样例」里列出的写法是可信的，优先照它们匹配。
6b. **只走上面「实际存在的连接模式」里列出的组合。** 没列出的组合查了必然是空。
   特别注意：合规要求和费用挂在 :Product（通用品类）上，
   **:CatalogProduct 没有 REQUIRES，也没有 SUBJECT_TO**，它只有 CLASSIFIED_AS。
6c. **图里没有数值**：没有税率百分比、没有金额、没有日期、没有清单版本。
   :Costcomponent 只是费用项的名字（如 'Mfn Duty'），不是税率。
   问「税率是多少」「多少钱」「哪一年」这类问题，一律回 CANNOT_ANSWER，
   **不要拿名称冒充数值作答**。
7. **节点的名字一律存在 .id 上，没有 .name 属性**（唯一例外是 :CatalogProduct，
   它用 .name）。写 c.name 会静默返回零行，这是最常见的错误。
   :Document 例外：用 .source（文件名），它的 .id 是 MD5 哈希。
8. 大部分节点的 description 是 null。**只按 .id 过滤**，description 可以返回但不要用来筛。
9. 返回属性（.id、.description、CatalogProduct 用 .name），不要返回整个节点。

只输出一行 Cypher，不要解释，不要 markdown 代码块。
如果这个问题在上述限制下无法回答，只输出：CANNOT_ANSWER"""

EXAMPLES = """示例（只示范结构，实体名要换成问题里的）：
问：锂电池需要什么合规文件？
Cypher: MATCH (p:Product)-[:REQUIRES]->(r:Requirement) WHERE toLower(p.id) CONTAINS 'lithium' RETURN p.id, r.id, r.description

问：哪些费用只针对某个国家？
Cypher: MATCH (c:Costcomponent)-[:APPLIES_TO]->(n:Country) RETURN c.id, n.id

问：第 85 章里有哪些编码？
Cypher: MATCH (code:Htscode)-[:PART_OF]->(ch:Htscode) WHERE ch.id = '85' RETURN code.id, code.description"""


def build_prompt(question: str) -> str:
    # The linked entities go LAST, right before the question, because they are
    # the part that is specific to this question -- everything above is the
    # same on every call. Measured cause of most answerable failures was the
    # model inventing entity names; see entity_link.py.
    try:
        import entity_link
        linked = "\n\n" + entity_link.as_prompt_block(question)
    except Exception:
        linked = ""
    return (f"为下面这个 Neo4j 图写一条 Cypher 查询回答问题。\n\n"
            f"{_structure_block()}\n\n{RULES}\n\n{EXAMPLES}{linked}\n\n"
            f"问：{question}\nCypher:")


# ---------------------------------------------------------------------------
# Extraction
# ---------------------------------------------------------------------------

def extract_cypher(text: str):
    """Pull the query out of whatever the model wrapped it in.

    Returns None for CANNOT_ANSWER, which is a legitimate outcome and not a
    failure -- a model that declines is better than one that invents a query
    that silently returns nothing.
    """
    if not text:
        return None
    # Providers disagree on what `content` is. Ollama gives a string; Gemini
    # gives a list of content blocks. Normalise here rather than at each call
    # site, so swapping the model never becomes an AttributeError.
    if isinstance(text, list):
        text = "".join(
            part.get("text", "") if isinstance(part, dict) else str(part)
            for part in text)
    body = str(text).strip()
    fence = re.search(r"```(?:cypher)?\s*(.+?)```", body, re.DOTALL | re.IGNORECASE)
    if fence:
        body = fence.group(1).strip()
    body = re.sub(r"^Cypher\s*:\s*", "", body, flags=re.IGNORECASE).strip()
    if "CANNOT_ANSWER" in body.upper():
        return None
    # Keep from the first clause keyword onward; models like to preamble.
    m = re.search(r"\b(MATCH|OPTIONAL\s+MATCH|WITH|UNWIND)\b", body,
                  re.IGNORECASE)
    if not m:
        return None
    return " ".join(body[m.start():].split()).rstrip(";")


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------

def run(question: str, llm=None, limit: int = 25) -> dict:
    """Generate, guard, execute. Never raises: every failure is a dict with a
    'refused' or 'error' key the caller can hand to the answering model."""
    if llm is None:
        return {"error": "no llm supplied"}

    prompt = build_prompt(question)
    try:
        raw = llm.invoke(prompt)
        text = getattr(raw, "content", raw)
    except Exception as e:
        return {"error": f"生成失败: {e}"}

    cypher = extract_cypher(text)
    if cypher is None:
        return {"refused": "模型判断这个问题在当前限制下答不了",
                "raw": str(text)[:200]}

    ok, reason = guard(cypher)
    if not ok:
        # The refusal text is uniform on purpose: telling the caller WHICH
        # rule tripped is fine for a developer, but the message handed back to
        # the answering model must not distinguish "not allowed" from "no
        # such data", or it becomes a channel for probing what exists.
        return {"refused": "您无权查询该内容，或该问题超出可查询范围",
                "developer_reason": reason, "cypher": cypher}

    # Cap the result size. An earlier version also tested "does it end in a
    # digit", which was both redundant and wrong: "WHERE ch.id = 85" ends in a
    # digit and would have escaped the cap entirely.
    if not re.search(r"\bLIMIT\b", cypher, re.IGNORECASE):
        cypher = f"{cypher} LIMIT {limit}"

    try:
        rows = graph_search._run(cypher, {})
    except Exception as e:
        return {"error": f"执行失败: {e}", "cypher": cypher}

    return {"cypher": cypher, "count": len(rows), "rows": rows}

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
graph_qa.py
-------------------------------------------------------------------
Step 5: natural language -> Cypher -> graph -> answer.

SAFETY NOTE. GraphCypherQAChain requires allow_dangerous_requests=True, and
the flag is literal: the model writes Cypher that is then executed, so a bad
generation can DELETE the graph. The usual fix is a read-only Neo4j user, but
AuraDB Free does not support CREATE USER -- so the guard is enforced in code
instead, by wrapping the graph rather than trusting the chain.

That placement is deliberate: wrapping Neo4jGraph.query() catches every
statement the chain runs, whatever its internals do, instead of validating at
one call site the library might bypass. Same reasoning as apply_ops() in
memory.py -- the proposer is not trusted, the writer validates.

WHICH MODEL RUNS WHERE. Building the graph is one-off, offline and quality
critical, so build_graph.py uses the cloud model: a bad graph poisons every
later query and the whole build costs about five calls. Querying is the
opposite -- it runs on every question, so it stays LOCAL. That keeps the
project's premise intact (nothing leaves the machine at question time) and
removes the quota ceiling, which in practice mattered: a day's free-tier
allowance was exhausted by evaluation runs and blocked work for 17 hours.

The price is measured, not assumed. On the seven-question set:

    gemini-3.6-flash   6/7 correct
    gemma4-fast        5/7 correct   (needs num_ctx 4096, see the Modelfile)

The one it loses is a query where the local model keeps inventing an AFFECTS
hop despite the prompt saying not to -- small models follow negative
instructions poorly. Use --cloud to reproduce the comparison.

Usage:
    python graph_qa.py                       # local model (default)
    python graph_qa.py -q "your question"
    python graph_qa.py --cloud               # Gemini, for A/B comparison
    python graph_qa.py --schema              # print the graph schema only
"""

import os
import re
import sys
import argparse

import conn                          # applies the certifi TLS fix on import
from langchain_neo4j import Neo4jGraph, GraphCypherQAChain
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_ollama import ChatOllama
from langchain_core.prompts import PromptTemplate

# The schema alone is not enough. It says both
#     (:Costcomponent)-[:PART_OF]->(:Costcomponent)
# and (:Costcomponent)-[:AFFECTS]->(:Costcomponent)
# exist, so a model asked "what changes because of X" reasonably picks
# AFFECTS -- and gets an empty result, because the data expresses that
# particular fact with PART_OF plus APPLIES_TO. Schema-valid, data-wrong.
#
# So the conventions the schema cannot express are stated here, plus a few
# examples. The examples deliberately exercise OTHER relationships than the
# target question uses: the point is to teach the conventions, not to hand
# over the answer we are trying to evaluate.
CYPHER_PROMPT = PromptTemplate(
    input_variables=["schema", "question"],
    template="""Write a Cypher query answering the question, for this Neo4j graph.

Schema:
{schema}

Conventions this graph follows, which the schema does not show:
- Entity ids are ENGLISH and Title Case ("Landed Cost", "China", "Lithium
  Battery"). The question may be in Chinese; translate terms before matching.
- Membership is PART_OF. A cost that is one component of another cost is
  PART_OF it.
- AFFECTS is narrower: it means one value is used to compute another. It does
  NOT mean "is impacted by".
- A cost or rule that only applies to one country carries APPLIES_TO on
  ITSELF. Write (candidate)-[:APPLIES_TO]->(:Country ...) directly. Do not
  route through another node -- there is no cause node in between, and a
  query that adds one returns nothing.
- Most nodes have NO description: the property exists but is null. Match on
  .id, never on .description. Return both, but filter only on .id.
- Return properties such as .id and .description, never whole nodes.

Two rules about entity names, both learned from real failures:
- Take entity names from the QUESTION. The examples below show structure
  only -- never reuse an id from an example unless the question asks about
  that same thing.
- You cannot see the list of ids, so do not gamble on an exact spelling for
  a product or article. Match those case-insensitively on a distinctive word:
  WHERE toLower(p.id) CONTAINS 'glove'
  Ids you have been told above (Landed Cost, China, ...) can be matched
  exactly. Categories may also sit one PART_OF hop above the thing named in
  the question, so allow for that hop when a direct match could be empty.

Examples (structure only -- substitute the question's own entities):
Question: 锂电池需要什么合规文件？
Cypher: MATCH (p:Product)-[:REQUIRES]->(r:Requirement) WHERE toLower(p.id) CONTAINS 'lithium' RETURN r.id, r.description

Question: Which HTS code covers knitted articles?
Cypher: MATCH (p:Product)-[:CLASSIFIED_AS]->(h:Htscode) WHERE toLower(p.id) CONTAINS 'knitted' RETURN h.id

Question: 哪些费用只针对某个国家？
Cypher: MATCH (c:Costcomponent)-[:APPLIES_TO]->(n:Country) RETURN c.id, n.id

Question: {question}
Cypher:"""
)

# The question the schema was designed around (see schema.py). Chosen because
# vector search measurably fails it: docs_search.py k=4 returns four chunks
# from landed_cost_en.md and none from section301_zh.md.
TARGET_QUESTION = "到岸价里哪一部分会因为对华加征而变化？"

# Any of these in generated Cypher means it is not a read. Checked as whole
# words so a property called "created_at" does not trip CREATE.
MUTATING = re.compile(
    r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|FOREACH|"
    r"LOAD\s+CSV|CALL\s*\{[^}]*\b(CREATE|MERGE|DELETE|SET)\b)\b",
    re.IGNORECASE)


class ReadOnlyGraph(Neo4jGraph):
    """Neo4jGraph that refuses to execute anything that could mutate.

    Subclassed rather than checked at the call site so that every query the
    chain issues goes through it, including ones the library runs itself."""

    def query(self, query, params=None, **kwargs):
        if MUTATING.search(query):
            raise ValueError(
                "refused: generated Cypher is not read-only\n" + query)
        return super().query(query, params or {}, **kwargs)


def build_llms(use_cloud: bool = False):
    """Return (cypher_llm, qa_llm, cypher_model_name, qa_model_name).

    Local by default: both writing the query and phrasing the answer run on
    Ollama, so a question never leaves the machine and there is no quota to
    exhaust. `use_cloud` switches both to Gemini, which exists to reproduce
    the 6/7 vs 5/7 comparison rather than for normal use.

    Requires Ollama to be running. That is a real dependency of the default
    path now, not an optional extra."""
    if use_cloud:
        model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
        llm = ChatGoogleGenerativeAI(model=model, temperature=0)
        return llm, llm, model, model

    ollama_model = os.getenv("OLLAMA_MODEL", "gemma4-fast")
    base_url = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")

    # Ollama shuts itself down when idle, and the failure that follows is a
    # bare "WinError 10061 target machine actively refused it" from deep in
    # the chain -- checked here so the message names the actual problem.
    try:
        import urllib.request
        urllib.request.urlopen(base_url, timeout=3).read()
    except Exception:
        sys.exit(f"Ollama is not reachable at {base_url}.\n"
                 f"  Start it with:  ollama serve\n"
                 f"  Or run against the cloud model instead:  "
                 f"python graph_qa.py --cloud")

    # temperature 0 for the query -- Cypher generation is not a place for
    # variety, and the same question producing different queries on different
    # runs was an observed problem. Slightly warmer for the prose answer.
    cypher_llm = ChatOllama(model=ollama_model, temperature=0, base_url=base_url)
    qa_llm = ChatOllama(model=ollama_model, temperature=0.2, base_url=base_url)
    return cypher_llm, qa_llm, ollama_model, ollama_model


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-q", "--question", default=TARGET_QUESTION)
    ap.add_argument("--cloud", action="store_true",
                    help="use Gemini instead of the local model, to reproduce "
                         "the 6/7 vs 5/7 comparison")
    ap.add_argument("--schema", action="store_true",
                    help="print the graph schema and exit")
    args = ap.parse_args()

    conn.load_env()
    graph = ReadOnlyGraph(**conn.neo4j_kwargs())
    graph.refresh_schema()

    if args.schema:
        print(graph.schema)
        return

    nodes = graph.query("MATCH (n) RETURN count(n) AS n")[0]["n"]
    if nodes == 0:
        sys.exit("graph is empty -- run build_graph.py first.")
    print(f"graph: {nodes} nodes")

    cypher_llm, qa_llm, cypher_model, qa_model = build_llms(args.cloud)
    where = "云端" if args.cloud else "本地"
    print(f"cypher: {cypher_model}   answer: {qa_model}   ({where})\n")

    chain = GraphCypherQAChain.from_llm(
        graph=graph,
        cypher_llm=cypher_llm,
        qa_llm=qa_llm,
        cypher_prompt=CYPHER_PROMPT,
        verbose=True,               # prints the generated Cypher -- keep on
        allow_dangerous_requests=True,   # the ReadOnlyGraph above is the guard
        top_k=10,
    )

    print(f"Q: {args.question}\n")
    try:
        result = chain.invoke({"query": args.question})
    except ValueError as e:            # our guard fired
        print(f"\nBLOCKED by read-only guard:\n{e}")
        return
    except Exception as e:
        # Cypher generation failing is the expected failure mode here, and
        # worth reading rather than swallowing -- these cases are the useful
        # material for the write-up.
        print(f"\nFAILED ({type(e).__name__}): {e}")
        return

    print(f"\nA: {result.get('result')}")


if __name__ == "__main__":
    main()

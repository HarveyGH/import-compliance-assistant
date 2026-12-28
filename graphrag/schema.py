#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
schema.py
-------------------------------------------------------------------
The graph schema, in one place because both the builder and the QA chain
depend on it.

The schema is derived from the TARGET QUESTION below, not the other way
round. That ordering matters: a schema invented before knowing what the graph
must answer produces a graph that answers nothing in particular.

TARGET QUESTION (the thing GraphRAG should do that neither plain RAG nor SQL
can do):

    "我买过的商品有哪些受影响？"
    ("Which of the things I bought are affected?")

This one is cross-source, and that is the whole point. Answering it needs
facts that live in two different systems and are never written down together:

    customer 1 bought a Smart Home Hub    [MySQL: orders]
    8507.60 carries a Section 301 duty    [documents: section301_zh.md]

No document knows what anyone bought. No SQL table has heard of Section 301.
Vector search cannot answer it at any k, because the orders are not in the
corpus at all -- this is not a retrieval problem, it is a join problem, and
the graph is where the join lives. On the graph it is four hops (see
graph_search.py, template "my_regulated_products"):

    (:Customer)-[:PLACED]->(:Order)-[:CONTAINS]->(:CatalogProduct)
    (:CatalogProduct)-[:CLASSIFIED_AS]->(ch:Htscode)     <- the seam, heuristic
    (code:Htscode)-[:PART_OF]->(ch)
    (kind:Product)-[:CLASSIFIED_AS]->(code)-[...]
    (kind)-[:SUBJECT_TO]->(:Costcomponent)

-----------------------------------------------------------------------------
WHY THE PREVIOUS TARGET QUESTION WAS RETRACTED (2026-09-05)

The target used to be "到岸价里哪一部分会因为对华加征而变化？", justified like
this: the answer supposedly needs two facts from two documents, and vector
search retrieves only one of them.

That justification does not survive checking. Three findings, all measured:

  1. The two-hop path this file claimed -- Regulation(section 301) -AFFECTS->
     CostComponent(duty) -PART_OF-> CostComponent(landed cost) -- IS NOT IN
     THE GRAPH. The :Regulation node "Section 301" has exactly two edges,
     PART_OF->Trade Act Of 1974 and APPLIES_TO->China. It touches nothing on
     the cost side. The only two AFFECTS edges in the whole graph are
     Binding Ruling->Duty Rate and Cif Value->Customs Duty.

     graph_qa.py had this right all along -- see the comment above
     CYPHER_PROMPT: "the data expresses that particular fact with PART_OF plus
     APPLIES_TO. Schema-valid, data-wrong." The two files contradicted each
     other and this one was the stale half. The real shape is
     (Section 301 Additional Duty)-[:PART_OF]->(Landed Cost) together with
     -[:APPLIES_TO]->(China), exactly as graph_qa.py describes.

  2. Section 301 was extracted as THREE unconnected nodes:
     "Section 301" (:Regulation), "Section 301 Tariff" (:Costcomponent) and
     "Section 301 Additional Duty" (:Costcomponent). NORMALISATION_HINT
     normalises language, not concepts, so nothing merged them.

  3. The answer was in ONE document the whole time. landed_cost_en.md says,
     in one sentence: "Beyond duty, landed cost can include Section 301
     additional duties for China-origin goods". Re-running the question
     through docs_search returns exactly that chunk at rank 1 (0.505).

So the original measurement measured the wrong thing. It asked "did the OTHER
document reach the top-4?" and read the answer no as failure. The question to
ask was "did the ANSWER reach the top-4?", and it did -- at rank 1, in the one
document that was retrieved. Vector search never actually lost.

The lesson is not that the graph is useless. It is that a document-only
question is a weak place to argue for it: a corpus author can always put the
connecting sentence in one paragraph, and then RAG wins on both quality and
latency. The cross-source question above cannot be dissolved that way, because
no amount of document authoring will put someone's order history into the
corpus.

Keeping the retracted example on purpose: a project whose stated rule is
"估算要换成测量" should show the measurement that overturned its own claim,
not quietly delete it.
-----------------------------------------------------------------------------

Corpus-size note, kept because it cuts the other way. When the corpus grew
from 4 documents / 15 chunks to 9 / 48, the retired question's top-4 went from
four chunks of one document to four different documents, three of them new and
topically adjacent but not containing the answer. Retrieval quality on a fixed
question is not monotonic in corpus size. That is worth remembering when
adding documents to fix a coverage gap.

Re-measured 2026-09-06 at 12 documents / 84 chunks: unchanged. section301_zh.md
is still absent from the top-4, and rank 1 is still the landed_cost_en.md chunk
that contains the answer (0.505). Tripling the corpus did not change the shape
of this question either way. The figures in the paragraph above were taken at
9 documents and are left as they were -- restating them as 12 would fake a
measurement that was never run.

Keep the type lists SHORT. Two reasons:
  1. Quality -- an unconstrained model invents Company / Organisation / ORG
     as three separate labels and the graph becomes unusable.
  2. Cost -- the schema is injected into the Cypher-generation prompt, so
     every extra label lengthens every query.
"""

# Node labels the extractor is allowed to create. Nothing else gets through.
ALLOWED_NODES = [
    "Product",        # 锂电池, batting gloves ...
    "HTSCode",        # 8507.60, 4203.21.20 ...
    "Regulation",     # Section 301, MFN ...
    "Requirement",    # UN38.3, SDS, 认证文件 ...
    "Country",        # 中国, 越南 ...
    "CostComponent",  # 货值, 运费, 保险, 关税 (for landed_cost_en.md)
]

# Relationship types the extractor is allowed to create.
ALLOWED_RELATIONSHIPS = [
    "CLASSIFIED_AS",  # Product      -> HTSCode
    "SUBJECT_TO",     # Product/HTS  -> Regulation
    "REQUIRES",       # Product      -> Requirement
    "APPLIES_TO",     # Regulation   -> Country
    "PART_OF",        # CostComponent-> CostComponent  (duty -> landed cost)
    "AFFECTS",        # Regulation   -> CostComponent  (301 -> duty)
]

# Properties the extractor may attach to a node. Keep it to one: extra
# properties are where an 8B-class model wanders off.
NODE_PROPERTIES = ["description"]

# Entity names are normalised to ENGLISH at extraction time. The corpus is
# mixed Chinese/English, and without this the graph splits into 锂电池 and
# "lithium battery" as two unconnected nodes -- which breaks precisely the
# multi-hop traversal the graph exists for.
NORMALISATION_HINT = (
    "The source documents are a mix of Chinese and English. Always emit "
    "entity ids in ENGLISH, in lowercase, singular form (e.g. 锂电池 -> "
    "'lithium battery', 中国 -> 'china', 关税 -> 'tariff'). Keep HTS codes "
    "exactly as written, including dots. If a Chinese term has no natural "
    "English equivalent, transliterate it rather than inventing a synonym."
)

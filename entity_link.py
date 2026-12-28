#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
entity_link.py
-------------------------------------------------------------------
Find which entities in the graph a question is probably about, before the
model writes any Cypher.

THE PROBLEM THIS SOLVES, MEASURED.

Generated Cypher scored 4/11 on answerable out-of-sample questions, and the
failures were not reasoning failures. They were guesses at entity names:

    "汽车电池"        -> the graph says 'Lithium Battery'
    "竹制砧板"        -> 'Bamboo Cutting Board'
    "儿童雨靴"        -> "Children'S Footwear"
    "童装和玩具的铅含量" -> "Children'S Product" and 'Toy'

Running the same questions on a much larger cloud model did not help: local
5/9 and cloud 7/9 overall, but BOTH scored 0/2 on the answerable ones. The
cloud model's gain was all in declining honestly. So the bottleneck was never
model capability -- it was that neither model could see what the graph
actually contains, and a model that cannot see the names invents plausible
ones that match nothing.

The catalog already samples 24 ids per label, but 24 of 76 :Product nodes is
not enough to cover whatever the user happens to ask about. This file closes
the gap the other way round: instead of showing the model more of the graph,
show it the handful of entities THIS question is about.

WHY THIS IS NOT "LETTING THE MODEL GUESS BETTER".

Same argument as semantic_route.py. There is no generation and no sampling:
the question is embedded, compared against a fixed list of real entity ids
pulled from the graph, and the nearest few are handed over with their scores.
Same input, same output. The model still writes the query; it just stops
having to invent the nouns.

The embedding model is the one already loaded elsewhere in this project
(paraphrase-multilingual-MiniLM-L12-v2, via local_model), so this adds no new
dependency and no network call. It is multilingual, which is the whole point:
the questions are Chinese and the ids are English.

A LOW SCORE IS INFORMATION TOO.

"芯片" scores 0.51 against its nearest neighbour, which is 'Woven Apparel' --
noise. Anything below THRESHOLD is reported as "nothing in the graph looks
like this", which is a useful hint for the honest-decline case rather than a
failure to link.
"""

import threading

# Labels whose ids may be surfaced. Mirrors the guard's public set: linking to
# a :Customer would hand a generated query the very names the guard exists to
# keep out of it.
PUBLIC_LABELS = ("Product", "Htscode", "Regulation", "Requirement",
                 "Costcomponent", "Country")

TOP_K = 6
# Below this, the nearest neighbour is noise rather than a match. Calibrated
# against a question the graph genuinely cannot answer ("芯片", best 0.51) and
# ones it can ("儿童雨靴" -> Children'S Footwear, 0.54).
THRESHOLD = 0.52

_lock = threading.Lock()
_model = None
_ids = None
_vecs = None
_labels = None


def _load():
    """Embed every public entity id once per process.

    Reads the live graph rather than catalog.json: the catalog only keeps a
    sample of ids for prompt size, and linking needs all of them.
    """
    global _model, _ids, _vecs, _labels
    if _ids is not None:
        return bool(_ids)
    with _lock:
        if _ids is not None:
            return bool(_ids)
        try:
            import local_model
            import graph_search
        except ImportError:
            _ids = []
            return False
        try:
            rows = graph_search._run(
                "MATCH (n) WHERE n.id IS NOT NULL AND any(l IN labels(n) "
                "WHERE l IN $labels) "
                "RETURN DISTINCT n.id AS id, [l IN labels(n) "
                "WHERE l IN $labels][0] AS label ORDER BY id",
                {"labels": list(PUBLIC_LABELS)})
            model = local_model.get_model()
        except Exception as e:
            # Degrade to no linking rather than failing the query. Say so:
            # a silent degrade here looks like the model got worse at Cypher.
            print(f"[entity link unavailable: {type(e).__name__}: {e}]")
            _ids = []
            return False
        _ids = [str(r["id"]) for r in rows]
        _labels = [r["label"] for r in rows]
        _vecs = model.encode(_ids, normalize_embeddings=True)
        _model = model
    return bool(_ids)


def link(question: str, top_k: int = TOP_K):
    """Entities the question is probably about.

    Returns a list of (id, label, score), best first, above THRESHOLD.
    Empty means nothing in the graph resembles the question -- which is a
    finding, not an error.
    """
    try:
        if not _load():
            return []
        vec = _model.encode([question], normalize_embeddings=True)[0]
        scores = _vecs @ vec
        order = scores.argsort()[::-1][:top_k]
        return [(_ids[i], _labels[i], float(scores[i]))
                for i in order if float(scores[i]) >= THRESHOLD]
    except Exception:
        return []


def as_prompt_block(question: str) -> str:
    """The linked entities, phrased for the query-generation prompt.

    Deliberately says "可能相关" and keeps the scores: the model should treat
    these as candidates to match against, not as facts about the answer. The
    empty case is stated explicitly rather than omitted, because "nothing in
    the graph looks like this" is exactly what should push a question towards
    CANNOT_ANSWER instead of a confident query over the wrong entity.
    """
    hits = link(question)
    if not hits:
        return ("图里没有与这个问题明显对应的实体。"
                "如果问的东西不在图中，回 CANNOT_ANSWER，不要硬凑。")
    lines = ["这个问题可能涉及图中的以下实体（**id 是真实写法，直接用，"
             "不要自己拼**）："]
    for eid, label, score in hits:
        lines.append(f"  :{label}  '{eid}'   相似度 {score:.2f}")
    return "\n".join(lines)


def is_available() -> bool:
    return _load()

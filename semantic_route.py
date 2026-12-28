#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
semantic_route.py
-------------------------------------------------------------------
A nearest-neighbour fallback for route(), used only where keyword routing
comes up empty or clearly generic.

WHY THIS IS NOT "LETTING THE MODEL PICK THE TOOL".

The project's oldest design decision is that tool selection is deterministic
and the LLM has no say in it (v8 pitfall #1: an 8B model choosing among many
tools chooses wrong). Nothing here changes that. This is not generation and
there is no sampling: a question is embedded, compared against a FIXED table
of labelled example phrasings, and the nearest label wins if it clears a
threshold. Same input, same output, every time -- as deterministic as the
substring matching it backs up, just tolerant of paraphrase.

WHY IT IS NEEDED, MEASURED RATHER THAN ASSUMED.

test_routing_phrasing.py scores keyword routing on questions phrased the way
customers actually phrase them. After closing every infix gap the suite
exposed, the in-sample score was 25/25 -- but that suite is what the fixes
were tuned against. On 15 phrasings written afterwards and never used while
fixing, keyword routing scored 8/15. The gap between those two numbers is the
argument for this file.

WHERE IT FIRES -- deliberately narrow:

  1. route() returned nothing at all, or
  2. route() returned get_customer_orders WITHOUT an explicit order-listing
     phrase, i.e. it fell through to the generic listing because words like
     商品 / 东西 also appear in the order vocabulary.

and in both cases only when the nearest anchor clears THRESHOLD and is a
graph template. Anything the keyword layer decided confidently is left alone,
because those rules encode guards that were expensive to get right.

THE FAILURE MODE TO KNOW ABOUT.

Unlike keyword matching, this never returns "no idea" on its own -- there is
always a nearest neighbour. THRESHOLD is the only thing standing between a
paraphrase and a confident wrong answer, which is why it is set high and why
misroutes belong in test_routing_phrasing.py as soon as they are found.

The model is the one already loaded elsewhere in this project
(paraphrase-multilingual-MiniLM-L12-v2, shared with HTS and document search),
so this adds no new dependency -- only a lazy load on first use.

It is loaded through local_model.py, which forces the cache-only path. The
first version of this file called SentenceTransformer directly and inherited
a Hub round trip on every process start; when that round trip failed with an
SSL error the fallback returned nothing and the question was quietly answered
from the order table instead. Offline is not an optimisation here, it is the
difference between a wrong answer and a right one.
"""

import threading

# Anchor phrasings per destination. These are DATA, not code: adding a
# phrasing that was misrouted is the intended way to improve this, and it
# needs no change to route().
#
# Keep them short and canonical. Long anchors drag similarity toward whichever
# anchor happens to share more filler words.
ANCHORS = {
    "my_regulated_products": [
        "我买过的商品有哪些受法规影响",
        "我的商品会不会被加征关税",
        "我下单的货有没有额外的税",
        "我买的东西是不是在加征清单里",
        "我这几单里有没有受管制的商品",
        "我购买的产品涉及哪些贸易措施",
        "which of my products are affected by regulations",
        "do my orders contain anything restricted",
    ],
    "my_product_chapters": [
        "我买的商品属于哪些 HTS 章节",
        "我的商品归到哪些税号",
        "我买的货走哪个税则号",
        "我的东西在海关怎么归类",
        "what chapters do my purchases fall under",
    ],
    "my_product_requirements": [
        "我买的东西需要办什么证书",
        "我的商品要什么合规文件",
        "我买的商品清关要交什么材料",
        "我这批货报关需要哪些证明",
        "what certificates do i need for what i bought",
        "what paperwork do my items need",
    ],
}

# Tuned against test_routing_phrasing.py. Raising it costs recall on
# paraphrases; lowering it lets unrelated questions be answered by whichever
# template happens to be nearest, which is the worse of the two failures.
THRESHOLD = 0.62

_model = None
_anchor_vecs = None
_anchor_labels = None
_lock = threading.Lock()


def _load():
    """Load once, on first use. Import is inside the function so that
    test_routing.py and route() itself stay importable with no ML stack."""
    global _model, _anchor_vecs, _anchor_labels
    if _model is not None:
        return True
    with _lock:
        if _model is not None:
            return True
        try:
            import local_model
        except ImportError:
            return False
        try:
            model = local_model.get_model()
        except Exception:
            # Weights not cached, or sentence-transformers missing. Routing
            # degrades to keywords only, which is correct but less tolerant of
            # paraphrase -- so say so rather than failing silently, because a
            # silent degrade here is exactly what hid the Hub round trip.
            print("[semantic route unavailable: 模型未缓存或依赖缺失，"
                  "本轮仅用关键词路由]")
            return False
        labels, texts = [], []
        for label, phrasings in ANCHORS.items():
            for phrasing in phrasings:
                labels.append(label)
                texts.append(phrasing)
        _anchor_vecs = model.encode(texts, normalize_embeddings=True)
        _anchor_labels = labels
        _model = model
    return True


def suggest(question: str):
    """Return (query_type, score) for the nearest anchor above THRESHOLD,
    else (None, score). Never raises: a router that crashes is worse than a
    router that declines."""
    try:
        if not _load():
            return (None, 0.0)
        vec = _model.encode([question], normalize_embeddings=True)[0]
        scores = _anchor_vecs @ vec          # unit vectors, so this is cosine
        best = int(scores.argmax())
        score = float(scores[best])
        return (_anchor_labels[best], score) if score >= THRESHOLD else (None, score)
    except Exception:
        return (None, 0.0)


def is_available() -> bool:
    """True if the model can be loaded. Used to skip, not to fail."""
    return _load()

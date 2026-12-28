#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
hts_search.py
-------------------------------------------------------------------
Semantic (vector) search over the local HTS index built by build_hts_index.py.

This is the "retrieval" alternative to letting Gemma classify a product into an
HTS code. A (possibly Chinese) query is embedded with the same multilingual
model and matched against the English HTS descriptions by cosine similarity, so
"锂电池" can match the English "Lithium-ion batteries" line without translation.

The model and index load lazily on first use, then stay in memory. CPU only.
"""

import numpy as np

INDEX_FILE = "hts_index.npz"

_model = None            # lazy singletons
_htsno = None
_desc  = None
_vecs  = None            # (N, D) unit-normalized float32
_model_name = None


def _load():
    """Load the index file and the embedding model once."""
    global _model, _htsno, _desc, _vecs, _model_name
    if _model is not None:
        return
    data = np.load(INDEX_FILE, allow_pickle=True)
    _htsno = list(data["htsno"])
    _desc  = list(data["description"])
    _vecs  = data["vectors"].astype("float32")
    _model_name = str(data["model"])
    # Via local_model: cache only, no Hub round trip. See local_model.py.
    import local_model
    _model = local_model.get_model(_model_name)


def is_ready() -> bool:
    """True if the index file exists (does not force a model load)."""
    import os
    return os.path.exists(INDEX_FILE)


def search(query: str, k: int = 5) -> list:
    """
    Return up to k candidates most similar to `query`:
        [{"htsno": ..., "description": ..., "score": 0..1}, ...]
    Scores are cosine similarity (higher = closer).
    """
    _load()
    q = _model.encode([query], normalize_embeddings=True).astype("float32")[0]
    sims = _vecs @ q                         # cosine similarity (both unit norm)
    k = max(1, min(k, len(_htsno)))
    top = np.argsort(-sims)[:k]              # indices of highest similarity
    return [
        {"htsno": _htsno[i],
         "description": _desc[i],
         "score": round(float(sims[i]), 4)}
        for i in top
    ]

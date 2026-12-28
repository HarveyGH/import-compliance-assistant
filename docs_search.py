#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
docs_search.py
-------------------------------------------------------------------
RAG retrieval over the chunks stored in MySQL by build_docs_index.py.

Pipeline (design diagram, left column):
    prompt -> sBERT embed -> load chunk vectors from MySQL -> cosine similarity
           -> top-k -> (returned to the agent to decorate the prompt).

MySQL 8.0 has no vector search, so we load the stored vectors and compute
cosine similarity in Python with numpy (same approach as hts_search.py). Fine
for hundreds/thousands of chunks; for very large corpora switch to a vector DB.
Cross-lingual: the same multilingual sBERT lets a Chinese query match English
chunks and vice versa.
"""

import settings
import json
import numpy as np
import mysql.connector

MODEL_NAME = "paraphrase-multilingual-MiniLM-L12-v2"

MYSQL_CONFIG = settings.MYSQL_CONFIG   # from .env / environment, see settings.py

_model = None


def _get_model():
    # Loaded through local_model so the weights come from the local cache and
    # the process never calls out to the HuggingFace Hub. See local_model.py.
    global _model
    if _model is None:
        import local_model
        _model = local_model.get_model(MODEL_NAME)
    return _model


def _load_chunks():
    """Load all chunks + vectors from MySQL. Returns (rows, matrix) or (None,None)."""
    conn = mysql.connector.connect(**MYSQL_CONFIG)
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT document_id, trunk_seq, text, embedding FROM doc_chunks")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    if not rows:
        return None, None
    mat = np.array([json.loads(r["embedding"]) for r in rows], dtype="float32")
    return rows, mat


def is_ready() -> bool:
    """True if there is at least one indexed chunk in MySQL."""
    try:
        conn = mysql.connector.connect(**MYSQL_CONFIG)
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM doc_chunks")
        n = cur.fetchone()[0]
        cur.close(); conn.close()
        return n > 0
    except Exception:
        return False


def search(query: str, k: int = 4) -> list:
    """Return up to k most similar chunks:
       [{"document_id","trunk_seq","text","score"}, ...] (score = cosine)."""
    rows, mat = _load_chunks()
    if not rows:
        return []
    q = _get_model().encode([query], normalize_embeddings=True).astype("float32")[0]
    sims = mat @ q                                # cosine (both unit-normalized)
    k = max(1, min(k, len(rows)))
    top = np.argsort(-sims)[:k]
    return [
        {"document_id": rows[i]["document_id"],
         "trunk_seq":   rows[i]["trunk_seq"],
         "text":        rows[i]["text"],
         "score":       round(float(sims[i]), 4)}
        for i in top
    ]

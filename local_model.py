#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
local_model.py
-------------------------------------------------------------------
One place to load the shared sBERT model, offline.

WHY THIS EXISTS.

This project's headline property is that question answering is fully local and
never reaches the internet. That was true of inference and false of startup:
SentenceTransformer(name) resolves the name against the HuggingFace Hub every
time a process loads it, even when the weights are already cached. The
"Warning: You are sending unauthenticated requests to the HF Hub" line printed
by every run was that round trip.

It went unnoticed because it normally succeeds and only costs a little
latency. On 2026-09-08 it did not:

    [SSL: UNEXPECTED_EOF_WHILE_READING] EOF occurred in violation of protocol
    thrown while requesting HEAD .../paraphrase-multilingual-MiniLM-L12-v2/...
    Retrying in 1s [Retry 1/5].

and the caller silently degraded -- semantic routing returned nothing, the
question fell back to a generic order listing, and the assistant answered
"I cannot tell from your order records". No error reached the user. A network
dependency that only shows up as a slightly worse answer is worse than one
that fails loudly.

HF_HUB_OFFLINE is set BEFORE the import, because huggingface_hub reads it at
import time. Setting it afterwards has no effect, which is the trap that makes
this worth putting in one file instead of repeating in four.

The weights must already be cached (they are: ~/.cache/huggingface/hub). To
refresh or install them on a new machine, run once WITHOUT the offline flag:
    python -c "from sentence_transformers import SentenceTransformer as S; S('paraphrase-multilingual-MiniLM-L12-v2')"
"""

import os

# Must precede any huggingface_hub import anywhere in the process.
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

# The one model this project uses, shared by HTS search, document search and
# semantic routing. Multilingual on purpose: Chinese questions must match
# English chunks.
MODEL_NAME = "paraphrase-multilingual-MiniLM-L12-v2"

_model = None


def get_model(name: str = MODEL_NAME):
    """Load the sBERT model once per process, from local cache only."""
    global _model
    if _model is not None:
        return _model
    from sentence_transformers import SentenceTransformer
    _model = SentenceTransformer(name, local_files_only=True)
    return _model

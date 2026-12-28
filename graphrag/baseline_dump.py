#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
baseline_dump.py
-------------------------------------------------------------------
Half one of the comparison: run the EXISTING vector RAG over the evaluation
set and dump the results to baseline.json.

Runs in the MAIN project environment, not .venv-graph -- docs_search.py needs
MySQL and sentence-transformers (which drags in torch, ~2GB), and there is no
reason to duplicate that into the graph venv. compare.py then reads this file.

Run from the project root with the main interpreter:
    python graphrag/baseline_dump.py
"""

import os
import sys
import json
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))     # so docs_search / its config resolve
sys.path.insert(0, str(HERE))            # for questions.py

import docs_search                                            # noqa: E402
from questions import QUESTIONS                               # noqa: E402

OUT = HERE / "baseline.json"
TOP_K = 4


def main():
    if not docs_search.is_ready():
        sys.exit("doc_chunks is empty -- run build_docs_index.py first")

    results = []
    for question, expect, why in QUESTIONS:
        hits = docs_search.search(question, k=TOP_K)
        docs = {}
        for h in hits:
            docs[h["document_id"]] = docs.get(h["document_id"], 0) + 1
        results.append({
            "question": question,
            "expect": expect,
            "why": why,
            "top_score": round(hits[0]["score"], 3) if hits else None,
            "documents": docs,
            "hits": [{"doc": h["document_id"], "seq": h["trunk_seq"],
                      "score": round(h["score"], 3),
                      "text": h["text"][:120].strip()} for h in hits],
        })
        print(f"  {question}")
        print(f"    覆盖 {len(docs)} 篇  top={results[-1]['top_score']}  {docs}")

    OUT.write_text(json.dumps(results, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(f"\nwritten: {OUT}")
    print("Next, in .venv-graph:  python graphrag/compare.py")


if __name__ == "__main__":
    main()

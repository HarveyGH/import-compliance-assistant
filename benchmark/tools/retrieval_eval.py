#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
benchmark/tools/retrieval_eval.py
-------------------------------------------------------------------
Offline evidence recall of search_documents, under several retrieval
settings. No gemma, no MySQL, no MCP: the index is rebuilt in memory from
company_docs/ exactly as build_docs_index.py builds it (same splitter, same
sBERT from the local cache), so it runs in under a minute on CPU.

WHY (2026-11-10). After the routing fix, every dev question that lost points
on the document path -- except one -- was missing a gold evidence sentence
from the retrieved excerpts (runs/exp3_v2_dev/llm_log.jsonl). The model was
not misreading; it was never shown the answer. So retrieval is measured
directly, against the evidence quotes in gold/questions_master.jsonl:

  quote recall  share of a question's evidence quotes present in what was
                retrieved, averaged over questions
  all quotes    questions for which EVERY quote was retrieved (multi-hop
                questions need all of theirs)
  context       characters handed to the model; gemma4-fast has a 4096-token
                window, so recall bought with a much longer context is not free

Tune on --split dev; read test only to confirm, not to choose.

Usage (project root):
  python benchmark/tools/retrieval_eval.py              # dev, test and all
  python benchmark/tools/retrieval_eval.py --detail dev # per-question misses
"""

import argparse
import glob
import json
import math
import os
import re
import sys
import collections

import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
import local_model  # noqa: E402  (sets HF offline before importing sbert)

DOCS = os.path.join(ROOT, "company_docs")
GOLD = os.path.join(ROOT, "benchmark", "gold", "questions_master.jsonl")
SEPARATORS = ["\n\n", "\n", "。", "！", "？", ". ", " ", ""]

# The titles live in build_docs_index.py (single source of truth since the
# live index adopted them on 2026-11-10); imported, not copied.
from build_docs_index import TITLE_OTHER_LANG  # noqa: E402

norm = lambda s: re.sub(r"\s+", "", s)


def load_docs():
    out = {}
    for p in sorted(glob.glob(os.path.join(DOCS, "*.md"))):
        with open(p, encoding="utf-8") as f:
            out[os.path.basename(p)] = f.read()
    return out


def split(text, size, overlap):
    try:
        from langchain_text_splitters import RecursiveCharacterTextSplitter
    except ImportError:
        from langchain.text_splitter import RecursiveCharacterTextSplitter
    return RecursiveCharacterTextSplitter(
        chunk_size=size, chunk_overlap=overlap, separators=SEPARATORS
    ).split_text(text)


def heading(text):
    m = re.search(r"^#\s+(.+)$", text, re.M)
    return m.group(1).strip() if m else ""


# --- lexical scoring (BM25 over latin words, numbers/codes, CJK bigrams) ---
def lex_tokens(s):
    s = s.lower()
    toks = re.findall(r"[a-z][a-z\-]{2,}|\d{2,}(?:\.\d+)*", s)
    for run in re.findall(r"[一-鿿]+", s):
        toks += [run[i:i + 2] for i in range(len(run) - 1)] or [run]
    return toks


class BM25:
    def __init__(self, texts, k1=1.2, b=0.75):
        self.docs = [collections.Counter(lex_tokens(t)) for t in texts]
        self.len = [sum(d.values()) for d in self.docs]
        self.avg = sum(self.len) / max(1, len(self.len))
        df = collections.Counter(t for d in self.docs for t in d)
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()}
        self.k1, self.b = k1, b

    def scores(self, q):
        qt = set(lex_tokens(q))
        out = np.zeros(len(self.docs), dtype="float32")
        for i, d in enumerate(self.docs):
            s = 0.0
            for t in qt:
                f = d.get(t)
                if f:
                    s += self.idf[t] * f * (self.k1 + 1) / (
                        f + self.k1 * (1 - self.b + self.b * self.len[i] / self.avg))
            out[i] = s
        return out


class Index:
    def __init__(self, docs, size, overlap, titled):
        self.chunks = []           # (doc, text shown to the model, text embedded)
        for name, text in docs.items():
            title = heading(text)
            for c in split(text, size, overlap):
                emb = c
                if titled:
                    emb = f"[{title} / {TITLE_OTHER_LANG.get(name, '')}]\n{c}"
                self.chunks.append((name, c, emb))
        model = local_model.get_model()
        self.vec = np.asarray(model.encode([e for _, _, e in self.chunks],
                                           normalize_embeddings=True), dtype="float32")
        self.bm25 = BM25([e for _, _, e in self.chunks])
        self.model = model

    def rank(self, query, hybrid):
        q = self.model.encode([query], normalize_embeddings=True)[0].astype("float32")
        sem = self.vec @ q
        if not hybrid:
            return list(np.argsort(-sem))
        lex = self.bm25.scores(query)
        r_sem = {i: r for r, i in enumerate(np.argsort(-sem))}
        r_lex = {i: r for r, i in enumerate(np.argsort(-lex))}
        fused = {i: 1 / (60 + r_sem[i]) + (1 / (60 + r_lex[i]) if lex[i] > 0 else 0)
                 for i in range(len(sem))}
        return sorted(fused, key=lambda i: -fused[i])

    def retrieve(self, query, k, per_doc, hybrid):
        picked, count = [], collections.Counter()
        for i in self.rank(query, hybrid):
            d = self.chunks[i][0]
            if per_doc and count[d] >= per_doc:
                continue
            picked.append(i)
            count[d] += 1
            if len(picked) == k:
                break
        return "\n\n".join(f"[来源: {self.chunks[i][0]}]\n{self.chunks[i][1]}"
                           for i in picked)


SETTINGS = [
    # name,                               size, overlap, titled, k, per_doc, hybrid
    ("A  current: 400/80, top 4",           400, 80,  False, 4, 0, False),
    ("B  top 6",                            400, 80,  False, 6, 0, False),
    ("C  top 8",                            400, 80,  False, 8, 0, False),
    ("D  top 4, max 2 per doc",             400, 80,  False, 4, 2, False),
    ("E  top 6, max 2 per doc",             400, 80,  False, 6, 2, False),
    ("F  800/120, top 4",                   800, 120, False, 4, 0, False),
    ("G  bilingual title, top 4",           400, 80,  True,  4, 0, False),
    ("H  bilingual title, top 6, max 2/doc",400, 80,  True,  6, 2, False),
    ("I  hybrid, top 4",                    400, 80,  False, 4, 0, True),
    ("J  hybrid, top 6, max 2/doc",         400, 80,  False, 6, 2, True),
    ("K  hybrid + title, top 6, max 2/doc", 400, 80,  True,  6, 2, True),
    # Round 2 (2026-11-10): G and B lifted DIFFERENT dev questions, so test
    # the combination; the per-doc cap and hybrid were dropped (both hurt).
    ("L  bilingual title, top 5",           400, 80,  True,  5, 0, False),
    ("M  bilingual title, top 6",           400, 80,  True,  6, 0, False),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--detail", choices=["dev", "test"],
                    help="per-question missing quotes for one split")
    ap.add_argument("--only", help="comma-separated setting letters, e.g. A,G,L,M")
    ap.add_argument("--live", type=int, metavar="K",
                    help="instead of simulating, query the REAL MySQL index via "
                         "docs_search.search(q, K) -- run after build_docs_index.py "
                         "to confirm the live index matches the chosen setting")
    args = ap.parse_args()

    docs = load_docs()
    with open(GOLD, encoding="utf-8") as f:
        gold = [json.loads(l) for l in f]
    qs = [g for g in gold if g.get("evidence") and g["type"] in
          ("single_hop", "multi_hop", "doc_detail", "unanswerable")]
    print(f"{len(docs)} documents, {len(qs)} questions with evidence "
          f"(dev {sum(q['split'] == 'dev' for q in qs)}, "
          f"test {sum(q['split'] == 'test' for q in qs)})\n")

    if args.live:
        import docs_search
        res = {"dev": [], "test": [], "all": []}
        full = {"dev": 0, "test": 0, "all": 0}
        ctx = []
        for q in qs:
            hits_ = docs_search.search(q["question"], k=args.live)
            text = "\n\n".join(f"[来源: {h['document_id']}]\n{h['text']}" for h in hits_)
            ctx.append(len(text))
            t = norm(text)
            hits = [norm(e["quote"])[:40] in t for e in q["evidence"]]
            for s_ in (q["split"], "all"):
                res[s_].append(sum(hits) / len(hits))
                full[s_] += all(hits)
        print(f"LIVE MySQL index, top {args.live}")
        for s_ in ("dev", "test", "all"):
            print(f"  {s_:<5} recall={np.mean(res[s_]):.2f}  all quotes={full[s_]}/{len(res[s_])}")
        print(f"  context median/max = {int(np.median(ctx))}/{max(ctx)} chars")
        return

    indexes = {}
    header = f"{'setting':<40}" + "".join(
        f"{s + ' recall':>13}{s + ' all':>10}" for s in ("dev", "test", "all")) \
        + f"{'context med/max':>18}"
    print(header)
    print("-" * len(header))
    detail = {}
    only = set(args.only.split(",")) if args.only else None
    for name, size, ov, titled, k, per_doc, hybrid in SETTINGS:
        if only and name.split()[0] not in only:
            continue
        key = (size, ov, titled)
        if key not in indexes:
            indexes[key] = Index(docs, size, ov, titled)
        idx = indexes[key]
        res = {"dev": [], "test": [], "all": []}
        full = {"dev": 0, "test": 0, "all": 0}
        ctx = []
        miss = {}
        for q in qs:
            text = idx.retrieve(q["question"], k, per_doc, hybrid)
            ctx.append(len(text))
            t = norm(text)
            hits = [norm(e["quote"])[:40] in t for e in q["evidence"]]
            r = sum(hits) / len(hits)
            for s in (q["split"], "all"):
                res[s].append(r)
                full[s] += all(hits)
            if not all(hits):
                miss[q["id"]] = [e for e, h in zip(q["evidence"], hits) if not h]
        detail[name] = miss
        row = f"{name:<40}"
        for s in ("dev", "test", "all"):
            row += f"{np.mean(res[s]):>13.2f}{f'{full[s]}/{len(res[s])}':>10}"
        row += f"{f'{int(np.median(ctx))}/{max(ctx)}':>18}"
        print(row, flush=True)

    if args.detail:
        ids = {q["id"] for q in qs if q["split"] == args.detail}
        for name in detail:
            print(f"\n== {name}: missing evidence on {args.detail}")
            for qid in sorted(ids & set(detail[name])):
                for e in detail[name][qid]:
                    print(f"   {qid} {e['doc']}: {e['quote'][:60]}")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
check_heading_retrieval.py -- could a semantic search over the official HTS
descriptions find the heading the model misses? Retrieval only: no Ollama,
no GPU needed, no LLM calls.

RESULT (2026-12-30, 12 products x en/zh, the right heading in the top 3):
    MiniLM (in use)  en 9/12  zh 8/12     e5-base   en 6/12  zh 4/12
    e5-large         en 8/12  zh 4/12     bge-m3    en 7/12  zh 8/12
No model put the headings the agent misses (6401 rain boots, 6506 helmets,
4820 notebooks) reliably in the top 3; the big ones were 12x slower. A first
version wired MiniLM into classify_product (up to 2 extra headings): measured
with check_classify.py it changed nothing (24/36 both ways), so it was not
kept. This script and the numbers stay as the record of that experiment.

For each embedding model: embed all ~5,700 subheading lines (the same texts as
hts_heading_index.npz), embed the 12 product names of check_classify.py in
English and Chinese, and report where the correct heading ranks. The agent
adds at most 2 new headings, so only a top-3 rank is useful in practice.

The first run of a model DOWNLOADS it from HuggingFace (MiniLM is already
cached; e5-base ~1 GB, e5-large and bge-m3 ~2.2 GB each). Vectors are cached
in benchmark/results/, so a second run takes seconds.

    python benchmark\\tools\\check_heading_retrieval.py
    python benchmark\\tools\\check_heading_retrieval.py --models minilm,e5-large
"""
import argparse
import json
import os
import pathlib
import sys
import time

# This diagnostic may download models: local_model.py would forbid it.
os.environ["HF_HUB_OFFLINE"] = "0"
os.environ["TRANSFORMERS_OFFLINE"] = "0"

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "benchmark" / "tools"))

import numpy as np

MODELS = {   # short name: (HuggingFace id, query prefix, passage prefix)
    "minilm":   ("paraphrase-multilingual-MiniLM-L12-v2", "", ""),
    "e5-base":  ("intfloat/multilingual-e5-base", "query: ", "passage: "),
    "e5-large": ("intfloat/multilingual-e5-large", "query: ", "passage: "),
    "bge-m3":   ("BAAI/bge-m3", "", ""),
}


POOL = 40          # nearest subheadings looked at before grouping them by heading
TITLE_CHARS = 200  # how much of a heading's title is added to each of its lines


def entries(by_heading: dict, subheadings_of) -> list:
    """
    One (heading, hts, text) per 6-digit subheading.

    `by_heading` is mcp_server.build_snapshot_index(items) and
    `subheadings_of(items, heading)` is mcp_server.hts_subheadings, so the
    descriptions are the same ones the model later chooses from. The heading's
    own title is added: "Other > Of rubber or plastics" means nothing without
    "Other headgear". It goes AFTER the line, shortened, because the model
    reads only about the first 128 words: some titles (4202, bags and cases)
    run to 600 characters and would push every line's own words out.
    """
    out = []
    for heading in sorted(by_heading):
        items = by_heading[heading]
        title_line = next((it for it in items
                           if "".join(ch for ch in (it.get("htsno") or "") if ch.isdigit()) == heading), None)
        title = ((title_line or {}).get("description") or "").strip().rstrip(":").strip()
        for sub in subheadings_of(items, heading):
            desc = sub.get("description") or ""
            text = desc if not title or desc.startswith(title) else f"{desc} | {title[:TITLE_CHARS]}"
            out.append((heading, sub["hts"], text))
    return out



def rank_headings(sims, headings, texts, codes, k=3, pool=POOL) -> list:
    """
    Group the `pool` nearest subheadings by heading; a heading scores as its
    best subheading. Returns up to k headings, best first:
        [{"heading", "score", "best_hts", "best_line"}, ...]
    """
    order = np.argsort(-np.asarray(sims))[:pool]
    best = {}
    for i in order:
        h = headings[i]
        if h not in best:                    # first seen = its best line
            best[h] = {"heading": h, "score": round(float(sims[i]), 4),
                       "best_hts": codes[i], "best_line": texts[i]}
        if len(best) == k:
            break
    return list(best.values())



def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default="minilm,e5-base,e5-large,bge-m3")
    a = ap.parse_args()

    from check_classify import PRODUCTS
    from mcp_server import HTS_SNAPSHOT_FILE, build_snapshot_index, hts_subheadings
    from sentence_transformers import SentenceTransformer

    with open(HTS_SNAPSHOT_FILE, encoding="utf-8") as f:
        rows = entries(build_snapshot_index(json.load(f)["items"]), hts_subheadings)
    headings = [h for h, _, _ in rows]
    codes = [c for _, c, _ in rows]
    texts = [t for _, _, t in rows]
    cache = ROOT / "benchmark" / "results"
    cache.mkdir(parents=True, exist_ok=True)

    summary = []
    for short in [m.strip() for m in a.models.split(",") if m.strip()]:
        hf_id, q_prefix, p_prefix = MODELS[short]
        print(f"\n=== {short} ({hf_id}) ===")
        started = time.time()
        model = SentenceTransformer(hf_id)
        model.max_seq_length = min(model.max_seq_length or 256, 256)
        vec_file = cache / f"hts_vectors_{short}.npy"
        if vec_file.exists() and np.load(vec_file).shape[0] == len(texts):
            vectors = np.load(vec_file)
        else:
            print(f"  embedding {len(texts)} lines on {model.device} ...")
            vectors = model.encode([p_prefix + t for t in texts], batch_size=32, show_progress_bar=True,
                                   normalize_embeddings=True).astype("float32")
            np.save(vec_file, vectors)

        for lang in ["en", "zh"]:
            ranks = []
            for name_en, name_zh, accepted in PRODUCTS:
                query = name_en if lang == "en" else name_zh
                q = model.encode([q_prefix + query], normalize_embeddings=True)[0]
                top = rank_headings(vectors @ q, headings, texts, codes, k=30, pool=600)
                order = [t["heading"] for t in top]
                want = {c[:4] for c in accepted}
                rank = next((i + 1 for i, h in enumerate(order) if h in want), None)
                ranks.append(rank)
                print(f"  {lang} {query:32} right heading {'#' + str(rank) if rank else 'not in top 30':14} "
                      "top 3: " + ", ".join(f"{t['heading']} {t['score']:.2f}" for t in top[:3]))
            hit = lambda n: sum(1 for r in ranks if r and r <= n)
            line = (f"{short:9} {lang}: top-1 {hit(1)}/12, top-3 {hit(3)}/12, top-5 {hit(5)}/12  "
                    f"({time.time() - started:.0f}s)")
            print("  " + line)
            summary.append(line)

    print("\n=== summary ===")
    for line in summary:
        print("  " + line)


if __name__ == "__main__":
    main()

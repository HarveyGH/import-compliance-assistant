#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_hts_index.py
-------------------------------------------------------------------
ONE-TIME index builder for semantic HTS search.

Pulls two HTS chapters from the live USITC API (85 = electrical/electronic,
42 = leather goods), embeds each line's English description with a MULTILINGUAL
sentence-transformer, and saves a local vector index (hts_index.npz).

Why these two chapters: they cover the items we already verified by hand
(lithium batteries -> 8507, batting gloves -> 4203.21.20), so retrieval quality
is easy to sanity-check.

First run downloads PyTorch + the model (~1-2 GB). It runs on CPU and does NOT
use the GPU, so it won't compete with gemma4-fast for the 6 GB VRAM.

Run once:
    pip install sentence-transformers requests numpy
    python build_hts_index.py
"""

import re
import sys
import requests
import numpy as np

MODEL_NAME = "paraphrase-multilingual-MiniLM-L12-v2"   # cross-lingual, CPU-fine
INDEX_FILE = "hts_index.npz"

HTS_API_BASE = "https://hts.usitc.gov/reststop"
HTS_TIMEOUT  = 30
HTS_HEADERS  = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/120.0 Safari/537.36"),
    "Accept": "application/json, text/plain, */*",
}

# (from, to) 4-digit heading ranges. exportList treats the range inclusively
# and expands to all sub-lines, so 8500->8600 covers all of chapter 85.
CHAPTER_RANGES = [
    ("8500", "8600"),   # chapter 85: electrical machinery / electronics
    ("4200", "4300"),   # chapter 42: leather articles
]


def fetch_range(frm, to):
    """Return the raw list of HTS item dicts for a heading range."""
    url = f"{HTS_API_BASE}/exportList"
    params = {"from": frm, "to": to, "format": "JSON", "styles": "false"}
    resp = requests.get(url, params=params, headers=HTS_HEADERS,
                        timeout=HTS_TIMEOUT)
    resp.raise_for_status()
    data = resp.json()
    return data if isinstance(data, list) else data.get("results", [])


def collect_rows():
    """Fetch all ranges and keep rows that have a real code + description."""
    seen, rows = set(), []
    for frm, to in CHAPTER_RANGES:
        print(f"  fetching HTS {frm}..{to} ...", flush=True)
        for it in fetch_range(frm, to):
            if not isinstance(it, dict):
                continue
            htsno = (it.get("htsno") or "").strip()
            desc  = (it.get("description") or "").strip()
            # keep only rows with a dotted code (a real sub-line) and text
            if not desc or not re.match(r"^\d{4}\.\d", htsno):
                continue
            if htsno in seen:
                continue
            seen.add(htsno)
            rows.append((htsno, desc))
    return rows


def main():
    print(f"Loading embedding model '{MODEL_NAME}' "
          "(first run downloads it) ...", flush=True)
    from sentence_transformers import SentenceTransformer
    model = SentenceTransformer(MODEL_NAME)

    print("Fetching HTS chapters from USITC ...", flush=True)
    rows = collect_rows()
    if not rows:
        sys.exit("No HTS rows fetched. Check network / USITC availability.")
    print(f"  collected {len(rows)} indexable lines.", flush=True)

    htsnos = [r[0] for r in rows]
    descs  = [r[1] for r in rows]

    print("Embedding descriptions (CPU, this can take ~1 min) ...", flush=True)
    # normalize_embeddings=True -> vectors are unit length, so a dot product
    # equals cosine similarity at search time (fast and simple).
    vectors = model.encode(descs, batch_size=64, show_progress_bar=True,
                           normalize_embeddings=True).astype("float32")

    np.savez_compressed(
        INDEX_FILE,
        htsno=np.array(htsnos, dtype=object),
        description=np.array(descs, dtype=object),
        vectors=vectors,
        model=np.array(MODEL_NAME, dtype=object),
    )
    print(f"\nSaved {INDEX_FILE}: {len(htsnos)} lines, dim={vectors.shape[1]}.")
    print("Done. You can now use semantic HTS search.")


if __name__ == "__main__":
    main()

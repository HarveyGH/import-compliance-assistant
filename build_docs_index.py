#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_docs_index.py
-------------------------------------------------------------------
RAG preprocessing (offline, run once per document change).

Pipeline (matches the design diagram, right column):
    documents -> LangChain split into N chunks -> sBERT embed each chunk
              -> write (document_id, trunk_seq, text, embedding) into MySQL.

MySQL 8.0 has no native vector type, so the embedding is stored as a JSON
array of floats; cosine similarity is computed in Python at query time
(docs_search.py). The sBERT model is the SAME multilingual model used for HTS
semantic search, so Chinese queries can match English chunks.

Setup:
    pip install sentence-transformers langchain-text-splitters mysql-connector-python
    mysql ... < create_doc_chunks.sql        # or this script creates the table
Run:
    python build_docs_index.py               # indexes everything in company_docs/
"""

import settings
import os
import glob
import json
import mysql.connector

MODEL_NAME = "paraphrase-multilingual-MiniLM-L12-v2"   # same sBERT as HTS search
DOCS_DIR   = "company_docs"
CHUNK_SIZE = 400        # characters per chunk
CHUNK_OVERLAP = 80      # overlap so meaning isn't cut at boundaries

# BILINGUAL TITLES (2026-11-10). Each chunk is EMBEDDED as
#     "[<document heading> / <heading in the other language>]\n<chunk>"
# while the chunk text stored and shown to the model stays unchanged, so the
# prompt gets no longer. A chunk deep inside an English document otherwise
# carries no Chinese at all, and the multilingual sBERT matched Chinese
# questions to it poorly. Measured on the benchmark evidence quotes
# (benchmark/tools/retrieval_eval.py): recall 0.77 -> 0.83 at the same top 4,
# 0.84 at top 5. These are plain translations of each document's own '#'
# heading -- deliberately nothing more, so the gain is not tuned to
# particular questions.
#
# A new document needs an entry here; without one it is still indexed, with
# its own heading only, and the run prints a reminder.
TITLE_OTHER_LANG = {
    "battery_compliance_zh.md":    "Lithium battery import compliance requirements",
    "computers_peripherals_en.md": "进口计算机及外围设备",
    "cosmetics_fda_zh.md":         "Cosmetics and toiletries import compliance",
    "footwear_headgear_en.md":     "进口鞋靴与帽类",
    "hts_classification_en.md":    "HTS 归类原则",
    "landed_cost_en.md":           "到岸成本构成",
    "printed_matter_en.md":        "进口书籍、地图集及其他印刷品",
    "section301_zh.md":            "US Section 301 additional tariffs on China",
    "steel_derivatives_232_zh.md": "Steel articles and Section 232 tariffs",
    "textiles_apparel_zh.md":      "Textiles, apparel, footwear and headgear import notes",
    "toys_sporting_goods_en.md":   "进口玩具与体育用品",
    "wood_furniture_zh.md":        "Wood products, furniture and bedding import notes",
}


def heading(text):
    """A document's first '# ' heading, or ''."""
    import re
    m = re.search(r"^#\s+(.+)$", text, re.M)
    return m.group(1).strip() if m else ""


def text_to_embed(doc_id, doc_text, chunk):
    """What gets embedded for one chunk (the stored text stays `chunk`)."""
    title = heading(doc_text)
    other = TITLE_OTHER_LANG.get(doc_id, "")
    label = f"{title} / {other}" if other else title
    return f"[{label}]\n{chunk}" if label else chunk

MYSQL_CONFIG = settings.MYSQL_CONFIG   # from .env / environment, see settings.py

CREATE_SQL = """
CREATE TABLE IF NOT EXISTS doc_chunks (
    id           INT AUTO_INCREMENT PRIMARY KEY,
    document_id  VARCHAR(191) NOT NULL,
    trunk_seq    INT          NOT NULL,
    text         TEXT         NOT NULL,
    embedding    JSON         NOT NULL,
    created_at   TIMESTAMP    DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_doc_seq (document_id, trunk_seq)
);
"""


def read_documents(folder):
    """Read .txt / .md files (and .pdf / .docx if the libs are installed)."""
    docs = []
    for path in sorted(glob.glob(os.path.join(folder, "*"))):
        name = os.path.basename(path)
        ext = os.path.splitext(name)[1].lower()
        text = ""
        if ext in (".txt", ".md"):
            with open(path, encoding="utf-8") as f:
                text = f.read()
        elif ext == ".pdf":
            try:
                from pypdf import PdfReader
                text = "\n".join((p.extract_text() or "") for p in
                                 PdfReader(path).pages)
            except Exception as e:
                print(f"  skip {name} (pdf read failed: {e})")
                continue
        elif ext == ".docx":
            try:
                import docx
                text = "\n".join(p.text for p in docx.Document(path).paragraphs)
            except Exception as e:
                print(f"  skip {name} (docx read failed: {e})")
                continue
        else:
            continue
        if text.strip():
            docs.append((name, text))
    return docs


def get_splitter():
    """LangChain recursive splitter (tries new package name, then old)."""
    try:
        from langchain_text_splitters import RecursiveCharacterTextSplitter
    except ImportError:
        from langchain.text_splitter import RecursiveCharacterTextSplitter
    return RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        separators=["\n\n", "\n", "。", "！", "？", ". ", " ", ""],
    )


def main():
    print("Loading sBERT model (first run downloads it) ...", flush=True)
    import local_model
    model = local_model.get_model(MODEL_NAME)

    docs = read_documents(DOCS_DIR)
    if not docs:
        raise SystemExit(f"No documents found in {DOCS_DIR}/")
    print(f"Read {len(docs)} documents.")

    splitter = get_splitter()

    conn = mysql.connector.connect(**MYSQL_CONFIG)
    cur = conn.cursor()
    cur.execute(CREATE_SQL)

    total = 0
    for doc_id, text in docs:
        chunks = splitter.split_text(text)
        if doc_id not in TITLE_OTHER_LANG:
            print(f"  NOTE: {doc_id} has no TITLE_OTHER_LANG entry; "
                  f"indexed with its own heading only")
        # normalize_embeddings=True -> unit vectors, so dot product = cosine.
        # The titled text is embedded; the plain chunk is what gets stored.
        vectors = model.encode([text_to_embed(doc_id, text, c) for c in chunks],
                               normalize_embeddings=True)
        # replace any previous chunks for this document (idempotent re-runs)
        cur.execute("DELETE FROM doc_chunks WHERE document_id = %s", (doc_id,))
        for seq, (chunk, vec) in enumerate(zip(chunks, vectors)):
            cur.execute(
                "INSERT INTO doc_chunks (document_id, trunk_seq, text, embedding) "
                "VALUES (%s, %s, %s, %s)",
                (doc_id, seq, chunk, json.dumps([round(float(x), 6) for x in vec])),
            )
        conn.commit()
        print(f"  {doc_id}: {len(chunks)} chunks")
        total += len(chunks)

    cur.close()
    conn.close()
    print(f"\nDone. Indexed {total} chunks from {len(docs)} documents into "
          f"MySQL table doc_chunks.")


if __name__ == "__main__":
    main()

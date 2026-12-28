-- Table for RAG document chunks. MySQL 8.0 has no native vector type, so the
-- embedding is stored as a JSON array of floats; similarity is computed in
-- Python at query time (see docs_search.py).
CREATE TABLE IF NOT EXISTS doc_chunks (
    id           INT AUTO_INCREMENT PRIMARY KEY,
    document_id  VARCHAR(191) NOT NULL,          -- source file name
    trunk_seq    INT          NOT NULL,          -- chunk index within the document
    text         TEXT         NOT NULL,          -- the chunk text
    embedding    JSON         NOT NULL,          -- sBERT vector as a JSON float array
    created_at   TIMESTAMP    DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_doc_seq (document_id, trunk_seq)
);

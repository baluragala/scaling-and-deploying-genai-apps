-- Athena's pgvector schema. Idempotent; safe to run repeatedly.

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS documents (
    id          BIGSERIAL PRIMARY KEY,
    source_key  TEXT        NOT NULL,
    chunk_index INTEGER     NOT NULL,
    chunk_text  TEXT        NOT NULL,
    embedding   VECTOR(1024) NOT NULL,
    created_at  TIMESTAMPTZ DEFAULT NOW()
);

-- Approximate nearest-neighbor index using IVFFLAT + cosine distance.
-- `lists` rule of thumb: rows / 1000 (capped at ~thousands). For the
-- workshop corpus (~30 chunks) the index is overkill but harmless.
CREATE INDEX IF NOT EXISTS documents_embedding_idx
    ON documents
    USING ivfflat (embedding vector_cosine_ops)
    WITH (lists = 100);

-- Helpful for "show all chunks for this file" debugging.
CREATE INDEX IF NOT EXISTS documents_source_idx
    ON documents (source_key, chunk_index);

SELECT 'pgvector ready: version ' || extversion AS status
FROM pg_extension WHERE extname = 'vector';

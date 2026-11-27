CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE documents (
    id             text PRIMARY KEY,
    entity         text,
    code           text,
    title          text NOT NULL,
    kind           text NOT NULL,
    department     text,
    version        integer NOT NULL DEFAULT 1,
    effective_date date,
    body           text NOT NULL
);

CREATE TABLE chunks (
    id          serial PRIMARY KEY,
    document_id text NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    position    integer NOT NULL,
    content     text NOT NULL,
    -- Postgres keeps this keyword-search column up to date by itself whenever content changes.
    tsv         tsvector GENERATED ALWAYS AS (to_tsvector('english', content)) STORED,
    -- The size must match the embedding model. bge-small-en-v1.5 produces 384 numbers per text.
    embedding   vector(384) NOT NULL,
    UNIQUE (document_id, position)
);

CREATE INDEX chunks_tsv_idx ON chunks USING gin (tsv);
CREATE INDEX chunks_embedding_idx ON chunks USING hnsw (embedding vector_cosine_ops);

-- A link means one document mentions the subject of another. For example, the runbook for
-- svc-ledger-08 says "owned by the Billing team", so it links to the Billing team handbook.
-- Retrieval follows these links to answer questions that need two documents.
CREATE TABLE document_links (
    source_id text NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    target_id text NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    PRIMARY KEY (source_id, target_id)
);

-- The chunks that can answer a policy question today. Meeting notes are left out because they
-- record proposals, not rules. Of each policy, only the newest version is kept, so the model
-- never has to choose between two versions.
CREATE VIEW current_chunks AS
SELECT chunks.*
FROM chunks
JOIN documents ON documents.id = chunks.document_id
WHERE documents.kind <> 'note'
  AND (documents.code IS NULL
       OR documents.version = (SELECT max(newer.version) FROM documents AS newer
                               WHERE newer.code = documents.code));

-- Optional indexes for the layered keyword modes.
-- The live string scorer reads kb.kb_leaf only and never queries these tables.
-- These indexes have no leaf FK. Include kb_figure_assets and kb_chunk_leaf_map in the same
-- TRUNCATE as kb_leaf when installed, then rebuild these three tables.

CREATE SCHEMA IF NOT EXISTS kb;

CREATE TABLE IF NOT EXISTS kb.kb_leaf_zh_doc (
    leaf_id varchar(64) PRIMARY KEY,
    document_head tsvector NOT NULL,
    document_text tsvector NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_kb_leaf_zh_head
    ON kb.kb_leaf_zh_doc USING gin (document_head);

CREATE INDEX IF NOT EXISTS idx_kb_leaf_zh_text
    ON kb.kb_leaf_zh_doc USING gin (document_text);

CREATE TABLE IF NOT EXISTS kb.kb_leaf_bm25_stat (
    leaf_id varchar(64) PRIMARY KEY,
    head_tokens integer NOT NULL CHECK (head_tokens >= 0),
    text_tokens integer NOT NULL CHECK (text_tokens >= 0)
);

CREATE TABLE IF NOT EXISTS kb.kb_leaf_bm25_posting (
    leaf_id varchar(64) NOT NULL,
    token text NOT NULL,
    field varchar(8) NOT NULL CHECK (field IN ('head', 'text')),
    tf integer NOT NULL CHECK (tf > 0),
    PRIMARY KEY (leaf_id, token, field)
);

CREATE INDEX IF NOT EXISTS idx_kb_leaf_bm25_token
    ON kb.kb_leaf_bm25_posting (token);

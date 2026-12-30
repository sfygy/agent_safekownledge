ALTER TABLE kb.kb_chunk_raw ADD COLUMN IF NOT EXISTS related_table_ids text[] NOT NULL DEFAULT ARRAY[]::text[];
ALTER TABLE kb.kb_chunk_raw ADD COLUMN IF NOT EXISTS related_figure_ids text[] NOT NULL DEFAULT ARRAY[]::text[];

CREATE TABLE IF NOT EXISTS kb.kb_figure_assets (
    chunk_id varchar(128) PRIMARY KEY REFERENCES kb.kb_chunk_raw (chunk_id),
    doc_id varchar(128) NOT NULL REFERENCES kb.kb_document (doc_id),
    figure_number text NOT NULL CHECK (length(trim(figure_number)) > 0),
    title text NOT NULL,
    part integer NOT NULL CHECK (part >= 1),
    parts integer NOT NULL CHECK (parts >= part),
    images jsonb NOT NULL CHECK (jsonb_typeof(images) = 'array' AND jsonb_array_length(images) > 0)
);
CREATE INDEX IF NOT EXISTS idx_kb_figure_assets_doc_id ON kb.kb_figure_assets (doc_id);

GRANT SELECT, INSERT, UPDATE, DELETE, TRUNCATE ON TABLE kb.kb_figure_assets TO agents_user;

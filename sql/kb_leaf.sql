-- KingbaseES leaf store.
-- Columns are the design document section 6.6 fields, plus title_name.
-- title_name is a supplemental leaf attribute for chapter and section titles.
-- Review workbook columns such as page ranges, split rules, and review
-- conclusions are intentionally absent.

CREATE SCHEMA IF NOT EXISTS kb;

CREATE TABLE IF NOT EXISTS kb.kb_document (
    doc_id varchar(64) PRIMARY KEY,
    doc_name text NOT NULL,
    level varchar(32) NOT NULL,
    valid varchar(16) NOT NULL,
    source_sha256 char(64) NOT NULL,
    page_count integer NOT NULL
);

CREATE TABLE IF NOT EXISTS kb.kb_ingest_batch (
    batch_id varchar(64) PRIMARY KEY,
    doc_id varchar(64) NOT NULL REFERENCES kb.kb_document (doc_id),
    leaf_count integer NOT NULL,
    source_file text NOT NULL,
    loaded_at timestamp NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS kb.kb_leaf (
    leaf_id varchar(64) PRIMARY KEY,
    doc_id varchar(64) NOT NULL REFERENCES kb.kb_document (doc_id),
    doc_name text NOT NULL,
    title_name text NOT NULL,
    locator text NOT NULL,
    leaf_type varchar(32) NOT NULL,
    question_types text[] NOT NULL,
    text text NOT NULL,
    keywords text[] NOT NULL,
    obligation varchar(16) NOT NULL,
    limit_name text,
    limit_value text,
    limit_unit text,
    limit_condition text,
    work_type text[] NOT NULL,
    post text[] NOT NULL,
    equipment_type text[] NOT NULL,
    area text[] NOT NULL,
    hazard text[] NOT NULL,
    safety_topic text[] NOT NULL,
    level varchar(32) NOT NULL,
    valid varchar(16) NOT NULL,
    ontology_refs jsonb NOT NULL,
    CONSTRAINT uq_kb_leaf_doc_id_locator UNIQUE (doc_id, locator)
);

COMMENT ON COLUMN kb.kb_leaf.title_name IS
    '设计文档字段之外补充的章节标题。有节时为章标题加节标题，没有节时只写章标题。';

CREATE INDEX IF NOT EXISTS idx_kb_leaf_title_name ON kb.kb_leaf (title_name);
CREATE INDEX IF NOT EXISTS idx_kb_leaf_leaf_type ON kb.kb_leaf (leaf_type);
CREATE INDEX IF NOT EXISTS idx_kb_leaf_valid ON kb.kb_leaf (valid);
CREATE INDEX IF NOT EXISTS idx_kb_leaf_level ON kb.kb_leaf (level);
CREATE INDEX IF NOT EXISTS idx_kb_leaf_limit_name ON kb.kb_leaf (limit_name);
CREATE INDEX IF NOT EXISTS idx_kb_leaf_keywords ON kb.kb_leaf USING gin (keywords);
CREATE INDEX IF NOT EXISTS idx_kb_leaf_post ON kb.kb_leaf USING gin (post);
CREATE INDEX IF NOT EXISTS idx_kb_leaf_equipment_type ON kb.kb_leaf USING gin (equipment_type);
CREATE INDEX IF NOT EXISTS idx_kb_leaf_work_type ON kb.kb_leaf USING gin (work_type);

CREATE OR REPLACE VIEW kb.v_kb_leaf_overview AS
SELECT
    leaf_id,
    doc_id,
    doc_name,
    title_name,
    locator,
    leaf_type,
    valid,
    level,
    text
FROM kb.kb_leaf;

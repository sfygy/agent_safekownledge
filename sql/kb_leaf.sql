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

CREATE TABLE IF NOT EXISTS kb.kb_chunk_raw (
    chunk_id varchar(128) PRIMARY KEY,
    doc_id varchar(128) NOT NULL,
    parent_id varchar(128),
    block_type varchar(64) NOT NULL,
    text text NOT NULL,
    heading_path text[] NOT NULL DEFAULT ARRAY[]::text[],
    locator text NOT NULL DEFAULT '',
    page_no integer,
    source_file text NOT NULL,
    category varchar(64),
    ledger_row integer,
    sub_category varchar(64),
    doc_no text,
    version varchar(64),
    publish_level varchar(64),
    issue_date text,
    effective_date text,
    status varchar(32),
    citable_as_source boolean,
    department text,
    original_format varchar(32),
    security_level varchar(32),
    business_domains text[] NOT NULL DEFAULT ARRAY[]::text[],
    notes text,
    rule_version varchar(32),
    batch_id varchar(64),
    loaded_at timestamp NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_kb_chunk_raw_doc_id ON kb.kb_chunk_raw (doc_id);
CREATE INDEX IF NOT EXISTS idx_kb_chunk_raw_parent_id ON kb.kb_chunk_raw (parent_id);
CREATE INDEX IF NOT EXISTS idx_kb_chunk_raw_doc_locator ON kb.kb_chunk_raw (doc_id, locator);
CREATE INDEX IF NOT EXISTS idx_kb_chunk_raw_status_citable ON kb.kb_chunk_raw (status, citable_as_source);

CREATE TABLE IF NOT EXISTS kb.kb_chunk_leaf_map (
    chunk_id varchar(128) PRIMARY KEY REFERENCES kb.kb_chunk_raw (chunk_id) ON DELETE CASCADE,
    leaf_id varchar(64) REFERENCES kb.kb_leaf (leaf_id) ON DELETE SET NULL,
    raw_locator text NOT NULL DEFAULT '',
    leaf_locator text,
    mapping_status varchar(32) NOT NULL CHECK (length(trim(mapping_status)) > 0),
    skip_reason text,
    mapped_at timestamp NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_kb_chunk_leaf_map_leaf_id ON kb.kb_chunk_leaf_map (leaf_id) WHERE leaf_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_kb_chunk_leaf_map_status ON kb.kb_chunk_leaf_map (mapping_status);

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

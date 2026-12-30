-- Connect to agents as the schema owner. Existing role: agents_user.
BEGIN;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'safeqa') THEN
        EXECUTE 'CREATE SCHEMA safeqa';
    END IF;
END;
$$;
SET LOCAL search_path TO safeqa, pg_catalog;

CREATE TABLE IF NOT EXISTS safeqa.kb_document (
    doc_id varchar(64) PRIMARY KEY,
    doc_name text NOT NULL,
    level varchar(32) NOT NULL,
    valid varchar(16) NOT NULL,
    source_sha256 char(64) NOT NULL,
    page_count integer NOT NULL
);

CREATE TABLE IF NOT EXISTS safeqa.kb_ingest_batch (
    batch_id varchar(64) PRIMARY KEY,
    doc_id varchar(64) NOT NULL REFERENCES safeqa.kb_document (doc_id),
    leaf_count integer NOT NULL,
    source_file text NOT NULL,
    loaded_at timestamp NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS safeqa.kb_leaf (
    leaf_id varchar(64) PRIMARY KEY,
    doc_id varchar(64) NOT NULL REFERENCES safeqa.kb_document (doc_id),
    doc_name text NOT NULL,
    title_name text NOT NULL,
    locator text NOT NULL,
    leaf_type varchar(32) NOT NULL,
    question_types text[] NOT NULL,
    text text NOT NULL,
    keywords text[] NOT NULL,
    obligation varchar(16),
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

COMMENT ON COLUMN safeqa.kb_leaf.title_name IS
    '设计文档字段之外补充的章节标题。有节时为章标题加节标题，没有节时只写章标题。';

CREATE OR REPLACE VIEW safeqa.v_kb_leaf_overview AS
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
FROM safeqa.kb_leaf;

CREATE TABLE IF NOT EXISTS safeqa.kb_leaf_zh_doc (
    leaf_id varchar(64) PRIMARY KEY,
    document_head tsvector NOT NULL,
    document_text tsvector NOT NULL
);

CREATE TABLE IF NOT EXISTS safeqa.kb_leaf_bm25_stat (
    leaf_id varchar(64) PRIMARY KEY,
    head_tokens integer NOT NULL CHECK (head_tokens >= 0),
    text_tokens integer NOT NULL CHECK (text_tokens >= 0)
);

CREATE TABLE IF NOT EXISTS safeqa.kb_leaf_bm25_posting (
    leaf_id varchar(64) NOT NULL,
    token text NOT NULL,
    field varchar(8) NOT NULL CHECK (field IN ('head', 'text')),
    tf integer NOT NULL CHECK (tf > 0),
    PRIMARY KEY (leaf_id, token, field)
);

CREATE TABLE IF NOT EXISTS safeqa.kb_chunk_raw (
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

CREATE INDEX IF NOT EXISTS idx_kb_chunk_raw_doc_id ON safeqa.kb_chunk_raw (doc_id);
CREATE INDEX IF NOT EXISTS idx_kb_chunk_raw_parent_id ON safeqa.kb_chunk_raw (parent_id);
CREATE INDEX IF NOT EXISTS idx_kb_chunk_raw_doc_locator ON safeqa.kb_chunk_raw (doc_id, locator);
CREATE INDEX IF NOT EXISTS idx_kb_chunk_raw_status_citable ON safeqa.kb_chunk_raw (status, citable_as_source);

CREATE TABLE IF NOT EXISTS safeqa.kb_chunk_leaf_map (
    chunk_id varchar(128) PRIMARY KEY REFERENCES safeqa.kb_chunk_raw (chunk_id) ON DELETE CASCADE,
    leaf_id varchar(64) REFERENCES safeqa.kb_leaf (leaf_id) ON DELETE SET NULL,
    raw_locator text NOT NULL DEFAULT '',
    leaf_locator text,
    mapping_status varchar(32) NOT NULL CHECK (length(trim(mapping_status)) > 0),
    skip_reason text,
    mapped_at timestamp NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_kb_chunk_leaf_map_leaf_id ON safeqa.kb_chunk_leaf_map (leaf_id) WHERE leaf_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_kb_chunk_leaf_map_status ON safeqa.kb_chunk_leaf_map (mapping_status);

GRANT SELECT, INSERT, UPDATE, DELETE, TRUNCATE ON TABLE
    safeqa.kb_chunk_raw, safeqa.kb_chunk_leaf_map
TO agents_user;

ALTER TABLE safeqa.kb_chunk_raw ADD COLUMN IF NOT EXISTS related_table_ids text[] NOT NULL DEFAULT ARRAY[]::text[];
ALTER TABLE safeqa.kb_chunk_raw ADD COLUMN IF NOT EXISTS related_figure_ids text[] NOT NULL DEFAULT ARRAY[]::text[];

CREATE TABLE IF NOT EXISTS safeqa.kb_figure_assets (
    chunk_id varchar(128) PRIMARY KEY REFERENCES safeqa.kb_chunk_raw (chunk_id),
    doc_id varchar(128) NOT NULL REFERENCES safeqa.kb_document (doc_id),
    figure_number text NOT NULL CHECK (length(trim(figure_number)) > 0),
    title text NOT NULL,
    part integer NOT NULL CHECK (part >= 1),
    parts integer NOT NULL CHECK (parts >= part),
    images jsonb NOT NULL CHECK (jsonb_typeof(images) = 'array' AND jsonb_array_length(images) > 0)
);
CREATE INDEX IF NOT EXISTS idx_kb_figure_assets_doc_id ON safeqa.kb_figure_assets (doc_id);

GRANT SELECT, INSERT, UPDATE, DELETE, TRUNCATE ON TABLE safeqa.kb_figure_assets TO agents_user;

CREATE TABLE IF NOT EXISTS safeqa.session_turns (
    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    turn_no BIGINT NOT NULL,
    source_message_id TEXT NOT NULL,
    turn_json TEXT NOT NULL,
    PRIMARY KEY (user_id, session_id, turn_no),
    UNIQUE (user_id, session_id, source_message_id)
);

CREATE TABLE IF NOT EXISTS safeqa.a2a_tasks (
    id TEXT PRIMARY KEY,
    context_id TEXT NOT NULL,
    state TEXT NOT NULL,
    status_message_json TEXT,
    agent_id TEXT,
    trace_id TEXT,
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    error_code TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    session_id TEXT
);

CREATE TABLE IF NOT EXISTS safeqa.a2a_messages (
    seq BIGSERIAL,
    message_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES safeqa.a2a_tasks(id),
    role TEXT NOT NULL,
    message_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS safeqa.a2a_artifacts (
    task_id TEXT NOT NULL REFERENCES safeqa.a2a_tasks(id),
    seq BIGINT NOT NULL,
    artifact_id TEXT NOT NULL,
    artifact_json TEXT NOT NULL,
    PRIMARY KEY (task_id, seq)
);

-- openGauss 7.0 supports schema-qualified index names.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_indexes WHERE schemaname = 'safeqa' AND indexname = 'idx_a2a_tasks_session_id') THEN
        -- Internal tasks write '' in PG mode and NULL in A mode.
        EXECUTE 'CREATE UNIQUE INDEX idx_a2a_tasks_session_id ON safeqa.a2a_tasks (session_id) WHERE length(session_id) > 0';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_indexes WHERE schemaname = 'safeqa' AND indexname = 'idx_kb_leaf_title_name') THEN
        EXECUTE 'CREATE INDEX safeqa.idx_kb_leaf_title_name ON safeqa.kb_leaf (title_name)';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_indexes WHERE schemaname = 'safeqa' AND indexname = 'idx_kb_leaf_leaf_type') THEN
        EXECUTE 'CREATE INDEX safeqa.idx_kb_leaf_leaf_type ON safeqa.kb_leaf (leaf_type)';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_indexes WHERE schemaname = 'safeqa' AND indexname = 'idx_kb_leaf_valid') THEN
        EXECUTE 'CREATE INDEX safeqa.idx_kb_leaf_valid ON safeqa.kb_leaf (valid)';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_indexes WHERE schemaname = 'safeqa' AND indexname = 'idx_kb_leaf_level') THEN
        EXECUTE 'CREATE INDEX safeqa.idx_kb_leaf_level ON safeqa.kb_leaf (level)';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_indexes WHERE schemaname = 'safeqa' AND indexname = 'idx_kb_leaf_limit_name') THEN
        EXECUTE 'CREATE INDEX safeqa.idx_kb_leaf_limit_name ON safeqa.kb_leaf (limit_name)';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_indexes WHERE schemaname = 'safeqa' AND indexname = 'idx_kb_leaf_keywords') THEN
        EXECUTE 'CREATE INDEX safeqa.idx_kb_leaf_keywords ON safeqa.kb_leaf USING gin (keywords)';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_indexes WHERE schemaname = 'safeqa' AND indexname = 'idx_kb_leaf_post') THEN
        EXECUTE 'CREATE INDEX safeqa.idx_kb_leaf_post ON safeqa.kb_leaf USING gin (post)';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_indexes WHERE schemaname = 'safeqa' AND indexname = 'idx_kb_leaf_equipment_type') THEN
        EXECUTE 'CREATE INDEX safeqa.idx_kb_leaf_equipment_type ON safeqa.kb_leaf USING gin (equipment_type)';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_indexes WHERE schemaname = 'safeqa' AND indexname = 'idx_kb_leaf_work_type') THEN
        EXECUTE 'CREATE INDEX safeqa.idx_kb_leaf_work_type ON safeqa.kb_leaf USING gin (work_type)';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_indexes WHERE schemaname = 'safeqa' AND indexname = 'idx_kb_leaf_zh_head') THEN
        EXECUTE 'CREATE INDEX safeqa.idx_kb_leaf_zh_head ON safeqa.kb_leaf_zh_doc USING gin (document_head)';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_indexes WHERE schemaname = 'safeqa' AND indexname = 'idx_kb_leaf_zh_text') THEN
        EXECUTE 'CREATE INDEX safeqa.idx_kb_leaf_zh_text ON safeqa.kb_leaf_zh_doc USING gin (document_text)';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_indexes WHERE schemaname = 'safeqa' AND indexname = 'idx_kb_leaf_bm25_token') THEN
        EXECUTE 'CREATE INDEX safeqa.idx_kb_leaf_bm25_token ON safeqa.kb_leaf_bm25_posting (token)';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_indexes WHERE schemaname = 'safeqa' AND indexname = 'idx_a2a_messages_task_seq') THEN
        EXECUTE 'CREATE INDEX safeqa.idx_a2a_messages_task_seq ON safeqa.a2a_messages (task_id, seq)';
    END IF;
END;
$$;

DO $$
BEGIN
    GRANT CONNECT ON DATABASE agents TO agents_user;
EXCEPTION WHEN insufficient_privilege THEN
    RAISE NOTICE 'DBA must verify CONNECT on agents for agents_user';
END;
$$;
GRANT USAGE ON SCHEMA safeqa TO agents_user;
GRANT SELECT, INSERT ON TABLE safeqa.session_turns TO agents_user;
GRANT SELECT ON TABLE safeqa.v_kb_leaf_overview TO agents_user;
GRANT SELECT, INSERT, UPDATE, DELETE, TRUNCATE ON TABLE
    safeqa.kb_document, safeqa.kb_ingest_batch, safeqa.kb_leaf,
    safeqa.kb_leaf_zh_doc, safeqa.kb_leaf_bm25_stat, safeqa.kb_leaf_bm25_posting
    TO agents_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE safeqa.a2a_tasks,
    safeqa.a2a_messages, safeqa.a2a_artifacts TO agents_user;
DO $$
DECLARE
    message_sequence text;
BEGIN
    message_sequence := pg_get_serial_sequence('safeqa.a2a_messages', 'seq');
    IF message_sequence IS NULL THEN
        RAISE EXCEPTION 'No owned sequence for safeqa.a2a_messages.seq';
    END IF;
    EXECUTE 'GRANT USAGE, SELECT ON SEQUENCE ' || message_sequence || ' TO agents_user';
END;
$$;
COMMIT;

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

GRANT SELECT, INSERT, UPDATE, DELETE, TRUNCATE ON TABLE
    kb.kb_chunk_raw, kb.kb_chunk_leaf_map
TO agents_user;

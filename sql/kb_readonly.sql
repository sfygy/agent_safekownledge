-- Read-only grants for the DBeaver login kb_reader.
-- Create or refresh the password with scripts/grant_kb_reader.py.
-- This file has no password.

GRANT CONNECT ON DATABASE lng_kb TO kb_reader;
GRANT USAGE ON SCHEMA kb TO kb_reader;
REVOKE ALL ON TABLE kb.kb_leaf FROM kb_reader;
GRANT SELECT ON TABLE kb.kb_leaf TO kb_reader;
REVOKE ALL ON TABLE kb.kb_document FROM kb_reader;
GRANT SELECT ON TABLE kb.kb_document TO kb_reader;
REVOKE ALL ON TABLE kb.kb_ingest_batch FROM kb_reader;
GRANT SELECT ON TABLE kb.kb_ingest_batch TO kb_reader;
REVOKE ALL ON TABLE kb.v_kb_leaf_overview FROM kb_reader;
GRANT SELECT ON TABLE kb.v_kb_leaf_overview TO kb_reader;
REVOKE ALL ON TABLE kb.kb_leaf_zh_doc FROM kb_reader;
GRANT SELECT ON TABLE kb.kb_leaf_zh_doc TO kb_reader;
REVOKE ALL ON TABLE kb.kb_leaf_bm25_stat FROM kb_reader;
GRANT SELECT ON TABLE kb.kb_leaf_bm25_stat TO kb_reader;
REVOKE ALL ON TABLE kb.kb_leaf_bm25_posting FROM kb_reader;
GRANT SELECT ON TABLE kb.kb_leaf_bm25_posting TO kb_reader;

REVOKE ALL ON TABLE kb.kb_chunk_raw FROM kb_reader;
GRANT SELECT ON TABLE kb.kb_chunk_raw TO kb_reader;
REVOKE ALL ON TABLE kb.kb_chunk_leaf_map FROM kb_reader;
GRANT SELECT ON TABLE kb.kb_chunk_leaf_map TO kb_reader;
REVOKE ALL ON TABLE kb.kb_figure_assets FROM kb_reader;
GRANT SELECT ON TABLE kb.kb_figure_assets TO kb_reader;

-- Idempotent migration (R-01): replace global UNIQUE (locator) with composite
-- UNIQUE (doc_id, locator) on kb.kb_leaf so multi-document ingestion can share
-- clause locators such as '第一条' across different documents.
--
-- For manual execution on existing KingbaseES / PostgreSQL databases only.
-- Safe to run multiple times.

DO $$
DECLARE
    constraint_name text;
BEGIN
    -- Drop any single-column UNIQUE constraint on kb.kb_leaf(locator).
    FOR constraint_name IN
        SELECT con.conname
        FROM pg_constraint AS con
        JOIN pg_class AS rel ON rel.oid = con.conrelid
        JOIN pg_namespace AS nsp ON nsp.oid = rel.relnamespace
        WHERE nsp.nspname = 'kb'
          AND rel.relname = 'kb_leaf'
          AND con.contype = 'u'
          AND (
              SELECT array_agg(att.attname::text ORDER BY key_pos.ord)
              FROM unnest(con.conkey) WITH ORDINALITY AS key_pos(attnum, ord)
              JOIN pg_attribute AS att
                ON att.attrelid = con.conrelid AND att.attnum = key_pos.attnum
          ) = ARRAY['locator']
    LOOP
        EXECUTE format('ALTER TABLE kb.kb_leaf DROP CONSTRAINT %I', constraint_name);
    END LOOP;

    -- Add composite UNIQUE (doc_id, locator) if not already present.
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint AS con
        JOIN pg_class AS rel ON rel.oid = con.conrelid
        JOIN pg_namespace AS nsp ON nsp.oid = rel.relnamespace
        WHERE nsp.nspname = 'kb'
          AND rel.relname = 'kb_leaf'
          AND con.contype = 'u'
          AND (
              SELECT array_agg(att.attname::text ORDER BY key_pos.ord)
              FROM unnest(con.conkey) WITH ORDINALITY AS key_pos(attnum, ord)
              JOIN pg_attribute AS att
                ON att.attrelid = con.conrelid AND att.attnum = key_pos.attnum
          ) = ARRAY['doc_id', 'locator']
    ) THEN
        ALTER TABLE kb.kb_leaf
            ADD CONSTRAINT uq_kb_leaf_doc_id_locator UNIQUE (doc_id, locator);
    END IF;
END
$$;

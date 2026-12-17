-- Run as schema owner before upgrading an existing safeqa installation.
-- Preserve explicit bindings. Ambiguous new bindings abort the entire migration.
BEGIN;
LOCK TABLE safeqa.a2a_tasks IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'safeqa' AND table_name = 'a2a_tasks' AND column_name = 'session_id'
    ) THEN
        ALTER TABLE safeqa.a2a_tasks ADD COLUMN session_id TEXT;
    ELSE
        ALTER TABLE safeqa.a2a_tasks ALTER COLUMN session_id DROP NOT NULL;
        ALTER TABLE safeqa.a2a_tasks ALTER COLUMN session_id DROP DEFAULT;
    END IF;
    -- Replace the legacy predicate (session_id <> ''), which excludes every row in A mode.
    IF EXISTS (
        SELECT 1 FROM pg_indexes WHERE schemaname = 'safeqa' AND tablename = 'a2a_tasks'
          AND indexname = 'idx_a2a_tasks_session_id'
    ) THEN
        DROP INDEX safeqa.idx_a2a_tasks_session_id;
    END IF;
END;
$$;

UPDATE safeqa.a2a_tasks
SET session_id = NULLIF(regexp_replace(session_id, '^[[:space:]]+|[[:space:]]+$', '', 'g'), '')
WHERE length(session_id) = 0 OR session_id ~ '^[[:space:]]|[[:space:]]$';

WITH first_messages AS (
    SELECT task_id, message_json::json -> 'parts' -> 0 -> 'data' AS payload
    FROM safeqa.a2a_messages m
    WHERE seq = (SELECT min(seq) FROM safeqa.a2a_messages WHERE task_id = m.task_id)
), candidates AS (
    SELECT task_id,
           NULLIF(regexp_replace(payload ->> 'session_id', '^[[:space:]]+|[[:space:]]+$', '', 'g'), '') AS session_id
    FROM first_messages
    WHERE payload ->> 'schema' = 'lng.station.channel.input/v1'
)
UPDATE safeqa.a2a_tasks t
SET session_id = c.session_id
FROM candidates c
WHERE t.id = c.task_id AND t.session_id IS NULL AND c.session_id IS NOT NULL
  -- Do not undo a previous manual reconciliation of historical tasks.
  AND NOT EXISTS (SELECT 1 FROM safeqa.a2a_tasks bound WHERE bound.session_id = c.session_id);

DO $$
BEGIN
    IF EXISTS (
        SELECT session_id FROM safeqa.a2a_tasks WHERE session_id IS NOT NULL
        GROUP BY session_id HAVING count(*) > 1
    ) THEN
        RAISE EXCEPTION 'Duplicate A2A session_id. Reconcile historical bindings before retrying.';
    END IF;
END;
$$;

-- Internal tasks write '' in PG mode and NULL in A mode.
CREATE UNIQUE INDEX idx_a2a_tasks_session_id ON safeqa.a2a_tasks (session_id)
    WHERE length(session_id) > 0;
COMMIT;

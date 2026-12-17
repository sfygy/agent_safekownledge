-- Run as schema owner before upgrading an existing safeqa installation.
-- A duplicate normalized session aborts the transaction. Never delete a task here.
BEGIN;
LOCK TABLE safeqa.a2a_tasks IN ACCESS EXCLUSIVE MODE;
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'safeqa' AND table_name = 'a2a_tasks' AND column_name = 'session_id'
    ) THEN
        ALTER TABLE safeqa.a2a_tasks ADD COLUMN session_id TEXT NOT NULL DEFAULT '';
    END IF;
END;
$$;

UPDATE safeqa.a2a_tasks
SET session_id = regexp_replace(session_id, '^[[:space:]]+|[[:space:]]+$', '', 'g')
WHERE session_id ~ '^[[:space:]]|[[:space:]]$';

WITH first_messages AS (
    SELECT task_id, message_json::json -> 'parts' -> 0 -> 'data' AS payload
    FROM safeqa.a2a_messages m
    WHERE seq = (SELECT min(seq) FROM safeqa.a2a_messages WHERE task_id = m.task_id)
)
UPDATE safeqa.a2a_tasks t
SET session_id = regexp_replace(f.payload ->> 'session_id', '^[[:space:]]+|[[:space:]]+$', '', 'g')
FROM first_messages f
WHERE t.id = f.task_id AND t.session_id = ''
  AND f.payload ->> 'schema' = 'lng.station.channel.input/v1'
  AND f.payload ->> 'session_id' IS NOT NULL;

DO $$
BEGIN
    IF EXISTS (
        SELECT session_id FROM safeqa.a2a_tasks WHERE session_id <> ''
        GROUP BY session_id HAVING count(*) > 1
    ) THEN
        RAISE EXCEPTION 'Duplicate A2A session_id. Reconcile historical bindings before retrying.';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_indexes WHERE schemaname = 'safeqa' AND indexname = 'idx_a2a_tasks_session_id') THEN
        EXECUTE 'CREATE UNIQUE INDEX safeqa.idx_a2a_tasks_session_id ON safeqa.a2a_tasks (session_id) WHERE session_id <> ''''';
    END IF;
END;
$$;
COMMIT;

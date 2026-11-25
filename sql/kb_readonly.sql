-- Read-only grants for the DBeaver login kb_reader.
-- Create or refresh the password with scripts/grant_kb_reader.py.
-- This file has no password.

GRANT CONNECT ON DATABASE lng_kb TO kb_reader;
GRANT USAGE ON SCHEMA kb TO kb_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA kb TO kb_reader;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA kb FROM kb_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA kb GRANT SELECT ON TABLES TO kb_reader;

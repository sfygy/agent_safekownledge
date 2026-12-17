"""PostgreSQL dialect for the durable A2A task store."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.db_schema import schema_name
from app.a2a.store.sql_common import _RelationalTaskStore

_POSTGRES_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS a2a_tasks (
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
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS a2a_messages (
        seq BIGINT GENERATED ALWAYS AS IDENTITY,
        message_id TEXT PRIMARY KEY,
        task_id TEXT NOT NULL REFERENCES a2a_tasks(id),
        role TEXT NOT NULL,
        message_json TEXT NOT NULL
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_a2a_messages_task_seq
        ON a2a_messages (task_id, seq)
    """,
    """
    CREATE TABLE IF NOT EXISTS a2a_artifacts (
        task_id TEXT NOT NULL REFERENCES a2a_tasks(id),
        seq BIGINT NOT NULL,
        artifact_id TEXT NOT NULL,
        artifact_json TEXT NOT NULL,
        PRIMARY KEY (task_id, seq)
    )
    """,
)


def _connect_postgres(dsn: str):
    from app import db_driver as psycopg
    from app.db_driver import dict_row

    return psycopg.connect(
        dsn,
        autocommit=True,
        row_factory=dict_row,
        connect_timeout=10,
    )


class PostgresTaskStore(_RelationalTaskStore):
    """One PostgreSQL connection. Existing task rows are locked with FOR UPDATE.

    A process may set ``PGOPTIONS`` read-only so Kingbase retrieval cannot write.
    This session stores A2A tasks and turns that session setting off.
    ``psycopg_pool`` is not used.
    """

    _task_table = "a2a_tasks"
    _message_table = "a2a_messages"
    _artifact_table = "a2a_artifacts"
    _order_column = "seq"
    _row_lock_sql = " FOR UPDATE"
    _write_begin = "BEGIN"
    _read_begin = "BEGIN"
    _placeholder = "%s"

    def __init__(
        self,
        dsn: str,
        ids: Callable[[], str] | None = None,
        *,
        connect: Callable[[str], Any] | None = None,
        default_schema: str = "",
    ) -> None:
        cleaned = dsn.strip()
        if not cleaned:
            raise ValueError("A2A_OPENGAUSS_DSN 不能为空")
        schema = schema_name("A2A_OPENGAUSS_SCHEMA", default_schema)
        self._prefix = f"{schema}." if schema else ""
        self._task_table = self._prefix + "a2a_tasks"
        self._message_table = self._prefix + "a2a_messages"
        self._artifact_table = self._prefix + "a2a_artifacts"
        self._init_runtime(ids)
        connector = connect or _connect_postgres
        self._conn = connector(cleaned)
        try:
            self._conn.execute("SET default_transaction_read_only TO off")
            self._ensure_schema()
        except Exception:
            self.close()
            raise

    def _ensure_schema(self) -> None:
        if self._prefix:
            # Site schemas are provisioned by the DBA. Avoid requiring CREATE
            # privileges or PostgreSQL advisory locks for the runtime role.
            for table in (self._task_table, self._message_table, self._artifact_table):
                self._conn.execute(f"SELECT 1 FROM {table} WHERE 1 = 0")
            self._conn.execute(f"SELECT session_id FROM {self._task_table} WHERE 1 = 0")
            index = self._conn.execute(
                "SELECT indexdef FROM pg_indexes WHERE schemaname = %s "
                "AND tablename = 'a2a_tasks' AND indexname = 'idx_a2a_tasks_session_id' "
                "AND indexdef LIKE 'CREATE UNIQUE INDEX%%' AND indexdef LIKE '%%(session_id)%%' "
                # The original A database stores empty strings as NULL.
                "AND (indexdef LIKE '%%WHERE (length(session_id) > 0)' "
                "OR (indexdef LIKE '%%WHERE (session_id IS NOT NULL)' "
                "AND EXISTS (SELECT 1 FROM pg_settings "
                "WHERE name = 'sql_compatibility' AND setting = 'A')))",
                (self._prefix[:-1],),
            ).fetchone()
            if index is None:
                raise RuntimeError("Missing session index. Run the A2A session migration first.")
            return
        # CREATE TABLE IF NOT EXISTS can still collide when two connections
        # create the row type together. The advisory lock serializes that.
        self._conn.execute("SELECT pg_advisory_lock(825025)").fetchone()
        try:
            for statement in _POSTGRES_SCHEMA:
                self._conn.execute(statement)
            self._ensure_session_column()
        finally:
            self._conn.execute("SELECT pg_advisory_unlock(825025)").fetchone()

    def _ensure_session_column(self) -> None:
        try:
            self._conn.execute(f"SELECT session_id FROM {self._task_table} WHERE 1 = 0")
        except Exception as exc:
            from app.db_driver import sqlstate

            if sqlstate(exc) != "42703":
                raise
            self._conn.execute(
                f"ALTER TABLE {self._task_table} ADD COLUMN session_id TEXT"
            )
        self._transaction(self._migrate_sessions, write=True)

    def _migrate_sessions(self) -> None:
        self._backfill_sessions()
        self._conn.execute(
            f"CREATE UNIQUE INDEX IF NOT EXISTS idx_a2a_tasks_session_id "
            f"ON {self._task_table} (session_id) WHERE length(session_id) > 0"
        )

    def __repr__(self) -> str:
        state = "closed" if self._closed else "connected"
        return f"PostgresTaskStore({state})"

    def _integrity_errors(self) -> tuple[type[BaseException], ...]:
        from app import db_driver as psycopg

        return (psycopg.IntegrityError,)

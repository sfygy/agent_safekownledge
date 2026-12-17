"""SQLite dialect for the durable A2A task store."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path

from app.a2a.store.sql_common import _RelationalTaskStore


class SqliteTaskStore(_RelationalTaskStore):
    """WAL SQLite store. A second instance on the same file sees committed rows."""

    def __init__(self, path: str | Path, ids: Callable[[], str] | None = None) -> None:
        self._init_runtime(ids)
        self._path = Path(path)
        if self._path.parent != Path(""):
            self._path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(
            self._path,
            timeout=5.0,
            check_same_thread=False,
            isolation_level=None,
        )
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS tasks (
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
                session_id TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS messages (
                message_id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL REFERENCES tasks(id),
                role TEXT NOT NULL,
                message_json TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_messages_task ON messages(task_id);
            CREATE TABLE IF NOT EXISTS artifacts (
                task_id TEXT NOT NULL REFERENCES tasks(id),
                seq INTEGER NOT NULL,
                artifact_id TEXT NOT NULL,
                artifact_json TEXT NOT NULL,
                PRIMARY KEY (task_id, seq)
            );
            """
        )
        try:
            self._transaction(self._ensure_session_column, write=True)
        except Exception:
            self.close()
            raise

    def _ensure_session_column(self) -> None:
        columns = {
            row[1] for row in self._conn.execute("PRAGMA table_info(tasks)").fetchall()
        }
        if "session_id" not in columns:
            self._conn.execute(
                "ALTER TABLE tasks ADD COLUMN session_id TEXT NOT NULL DEFAULT ''"
            )
        self._backfill_sessions()
        self._conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_tasks_session_id "
            "ON tasks(session_id) WHERE session_id <> ''"
        )

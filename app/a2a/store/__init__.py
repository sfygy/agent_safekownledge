"""Durable A2A task store.

SQLite remains available for tests and deployments without PostgreSQL.
``PostgresTaskStore`` keeps the same transitions in ``a2a_tasks``,
``a2a_messages``, and ``a2a_artifacts``. Each ``begin``, ``start``, ``finish``,
``append_working``, ``cancel``, and per-task restart is one transaction.
Artifact rows are committed with the state they belong to.
The database does not keep ``Authorization`` or Bearer values.
"""

from app.a2a.store.postgres_store import PostgresTaskStore, _POSTGRES_SCHEMA, _connect_postgres
from app.a2a.store.protocol import TaskStore, _Stored
from app.a2a.store.records import WORKING_TEXT
from app.a2a.store.sql_common import _RelationalTaskStore
from app.a2a.store.sqlite_store import SqliteTaskStore

__all__ = [
    "PostgresTaskStore",
    "SqliteTaskStore",
    "TaskStore",
    "WORKING_TEXT",
    "_POSTGRES_SCHEMA",
    "_RelationalTaskStore",
    "_Stored",
    "_connect_postgres",
]

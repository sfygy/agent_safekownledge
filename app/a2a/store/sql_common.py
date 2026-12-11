"""Shared relational store core: connection, dialect, and transactions.

The mixins in ``sql_intake``, ``sql_outcomes``, ``sql_reads``, and
``sql_rows`` add the task transitions and the row mapping on top of this
core. Each ``begin``, ``start``, ``finish``, ``append_working``, ``cancel``,
and per-task restart is one transaction.
"""

from __future__ import annotations

import sqlite3
import threading
import uuid
from collections.abc import Callable
from typing import Any

from app.a2a.store.sql_intake import _TaskIntake
from app.a2a.store.sql_outcomes import _TaskOutcomes
from app.a2a.store.sql_reads import _TaskReads
from app.a2a.store.sql_rows import _RowMapping


class _SqlCore:
    """One connection, its SQL dialect, and the transaction boundary."""

    _task_table = "tasks"
    _message_table = "messages"
    _artifact_table = "artifacts"
    _order_column = "rowid"
    _row_lock_sql = ""
    _write_begin = "BEGIN IMMEDIATE"
    _read_begin = "BEGIN"
    _placeholder = "?"

    def _init_runtime(self, ids: Callable[[], str] | None) -> None:
        self._ids = ids or (lambda: str(uuid.uuid4()))
        self._lock = threading.Lock()
        self._closed = False

    def _integrity_errors(self) -> tuple[type[BaseException], ...]:
        return (sqlite3.IntegrityError,)

    def _sql(self, sql: str) -> str:
        rendered = (
            sql.replace("{tasks}", self._task_table)
            .replace("{messages}", self._message_table)
            .replace("{artifacts}", self._artifact_table)
            .replace("{order}", self._order_column)
        )
        if self._placeholder != "?":
            rendered = rendered.replace("?", self._placeholder)
        return rendered

    def _exec(self, sql: str, params: tuple = ()):
        return self._conn.execute(self._sql(sql), params)

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._conn.close()

    def __enter__(self) -> _RelationalTaskStore:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _transaction(self, work: Callable[[], Any], *, write: bool):
        self._conn.execute(self._write_begin if write else self._read_begin)
        try:
            result = work()
        except Exception:
            self._conn.execute("ROLLBACK")
            raise
        self._conn.execute("COMMIT")
        return result


class _RelationalTaskStore(_TaskIntake, _TaskOutcomes, _TaskReads, _RowMapping, _SqlCore):
    """Shared transitions. Subclasses own the connection and the SQL dialect."""

"""Read-only task queries: views by id or message, and persisted history.

Mixed into ``_RelationalTaskStore``; uses its ``_exec``, ``_transaction``,
``_load``, and ``_view``.
"""

from __future__ import annotations

import json
from typing import Any

from app.a2a.store.protocol import _Stored
from app.a2a.store.records import _history_payload, _history_text
from app.a2a.task_types import MachineError, TaskView


class _TaskReads:
    """Return stored tasks and history without writing."""

    def get(self, task_id: str) -> TaskView:
        with self._lock:
            return self._transaction(lambda: self._load_view(task_id), write=False)

    def get_by_message(self, message_id: str) -> TaskView:
        with self._lock:
            return self._transaction(lambda: self._load_message_view(message_id), write=False)

    def read_history(self, task_id: str) -> dict[str, Any]:
        """Return persisted user texts and artifact payloads without writing."""

        with self._lock:
            return self._transaction(lambda: self._read_history(task_id), write=False)

    def _load_message_view(self, message_id: str) -> TaskView:
        message = self._message_row(message_id)
        if message is None:
            raise MachineError("not_found")
        return self._load_view(message["task_id"])

    def _required(self, task_id: str, *, lock: bool = False) -> _Stored:
        stored = self._load(task_id, lock=lock)
        if stored is None:
            raise MachineError("not_found")
        return stored

    def _load_view(self, task_id: str) -> TaskView:
        stored = self._required(task_id)
        return self._view(stored)

    def _read_history(self, task_id: str) -> dict[str, Any]:
        messages = []
        rows = self._exec(
            """
            SELECT message_id, role, message_json
            FROM {messages}
            WHERE task_id = ?
            ORDER BY {order}
            """,
            (task_id,),
        ).fetchall()
        for row in rows:
            body = json.loads(row["message_json"])
            messages.append(
                {
                    "message_id": row["message_id"],
                    "role": row["role"],
                    "text": _history_text(body),
                }
            )
        artifacts = []
        stored = self._exec(
            "SELECT artifact_json FROM {artifacts} WHERE task_id = ? ORDER BY seq",
            (task_id,),
        ).fetchall()
        for row in stored:
            payload = _history_payload(json.loads(row["artifact_json"]))
            if payload is not None:
                artifacts.append(payload)
        return {"messages": messages, "artifacts": artifacts}

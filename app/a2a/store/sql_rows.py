"""Row mapping between the task tables and the in-memory task records.

Mixed into ``_RelationalTaskStore``; uses its ``_exec`` and ``_ids``.
Artifact rows are committed with the state they belong to.
"""

from __future__ import annotations

import copy
import json

from app.a2a.constants import JSON_MEDIA_TYPE, TaskState
from app.a2a.store.protocol import _Stored
from app.a2a.store.records import _channel_data, _message_body, _reject_secrets
from app.a2a.task_types import TaskView, _Task


class _RowMapping:
    """Load and save one task, its messages, and its artifacts."""

    def _load(self, task_id: str, *, lock: bool = False) -> _Stored | None:
        lock_sql = self._row_lock_sql if lock else ""
        row = self._exec(
            """
            SELECT id, context_id, state, status_message_json, agent_id, trace_id,
                   cancel_requested, error_code, created_at, updated_at
            FROM {tasks}
            WHERE id = ?
            """
            + lock_sql,
            (task_id,),
        ).fetchone()
        if row is None:
            return None
        messages = self._exec(
            """
            SELECT message_id, message_json
            FROM {messages}
            WHERE task_id = ?
            ORDER BY {order}
            """,
            (task_id,),
        ).fetchall()
        first_message = json.loads(messages[0]["message_json"]) if messages else None
        artifacts = [
            json.loads(item["artifact_json"])
            for item in self._exec(
                "SELECT artifact_json FROM {artifacts} WHERE task_id = ? ORDER BY seq",
                (task_id,),
            )
        ]
        status_json = row["status_message_json"]
        return _Stored(
            task=_Task(
                id=row["id"],
                context_id=row["context_id"],
                state=TaskState(row["state"]),
                message_ids=[item["message_id"] for item in messages],
                artifacts=artifacts,
            ),
            status_message=json.loads(status_json) if status_json else None,
            agent_id=row["agent_id"],
            trace_id=row["trace_id"],
            cancel_requested=bool(row["cancel_requested"]),
            error_code=row["error_code"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            channel=_channel_data(first_message),
        )

    def _view(self, stored: _Stored) -> TaskView:
        return TaskView(
            id=stored.task.id,
            context_id=stored.task.context_id,
            state=stored.task.state,
            message_ids=tuple(stored.task.message_ids),
            artifacts=tuple(copy.deepcopy(item) for item in stored.task.artifacts),
            status_message=copy.deepcopy(stored.status_message),
            agent_id=stored.agent_id,
            trace_id=stored.trace_id,
            cancel_requested=stored.cancel_requested,
            error_code=stored.error_code,
            is_channel=stored.channel is not None,
            business_task_id=stored.channel["task_id"] if stored.channel is not None else None,
        )

    def _message_row(self, message_id: str):
        return self._exec(
            """
            SELECT message_id, task_id, message_json
            FROM {messages}
            WHERE message_id = ?
            """,
            (message_id,),
        ).fetchone()

    def _insert_task(self, task: _Task, agent_id: str | None, trace_id: str | None, now: str) -> None:
        self._exec(
            """
            INSERT INTO {tasks} (
                id, context_id, state, status_message_json, agent_id, trace_id,
                cancel_requested, error_code, created_at, updated_at
            ) VALUES (?, ?, ?, NULL, ?, ?, 0, NULL, ?, ?)
            """,
            (task.id, task.context_id, task.state.value, agent_id, trace_id, now, now),
        )

    def _save_task(self, stored: _Stored) -> None:
        status_json = (
            None
            if stored.status_message is None
            else json.dumps(stored.status_message, ensure_ascii=False)
        )
        self._exec(
            """
            UPDATE {tasks}
            SET state = ?, status_message_json = ?, cancel_requested = ?,
                error_code = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                stored.task.state.value,
                status_json,
                1 if stored.cancel_requested else 0,
                stored.error_code,
                stored.updated_at,
                stored.task.id,
            ),
        )

    def _insert_message(self, task: _Task, message_id: str, message: dict | None) -> None:
        role, body = _message_body(task, message_id, message)
        self._exec(
            """
            INSERT INTO {messages} (message_id, task_id, role, message_json)
            VALUES (?, ?, ?, ?)
            """,
            (message_id, task.id, role, json.dumps(body, ensure_ascii=False)),
        )

    def _insert_artifact(self, task_id: str, body: dict) -> dict:
        _reject_secrets(body)
        if isinstance(body.get("artifactId"), str) and isinstance(body.get("parts"), list):
            stored = copy.deepcopy(body)
            artifact_id = stored["artifactId"]
        else:
            artifact_id = self._ids()
            stored = {
                "artifactId": artifact_id,
                "parts": [{"data": copy.deepcopy(body), "mediaType": JSON_MEDIA_TYPE}],
            }
        seq = self._exec(
            "SELECT COALESCE(MAX(seq), 0) + 1 AS seq FROM {artifacts} WHERE task_id = ?",
            (task_id,),
        ).fetchone()["seq"]
        self._exec(
            """
            INSERT INTO {artifacts} (task_id, seq, artifact_id, artifact_json)
            VALUES (?, ?, ?, ?)
            """,
            (task_id, seq, artifact_id, json.dumps(stored, ensure_ascii=False)),
        )
        return stored

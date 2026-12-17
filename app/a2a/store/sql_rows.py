"""Row mapping between the task tables and the in-memory task records.

Mixed into ``_RelationalTaskStore``; uses its ``_exec`` and ``_ids``.
Artifact rows are committed with the state they belong to.
"""

from __future__ import annotations

import copy
import json

from app.db_schema import require_text

from app.a2a.constants import JSON_MEDIA_TYPE, TaskState
from app.a2a.store.protocol import _Stored
from app.a2a.store.records import _channel_data, _message_body, _reject_secrets
from app.a2a.task_types import TaskView, _Task


class _RowMapping:
    """Load and save one task, its messages, and its artifacts."""

    def _backfill_sessions(self) -> None:
        """Run under the migration write lock. Never choose a winner for duplicate sessions."""
        rows = self._exec(
            """
            SELECT t.id, t.session_id,
                   CASE WHEN t.session_id IS NULL OR length(trim(t.session_id)) = 0 THEN
                       (SELECT m.message_json FROM {messages} m
                        WHERE m.task_id = t.id ORDER BY m.{order} LIMIT 1)
                   END AS first_message
            FROM {tasks} t
            """
        ).fetchall()
        explicit = {(row["session_id"] or "").strip() for row in rows}
        owners: dict[str, str] = {}
        updates = []
        for row in rows:
            session = (row["session_id"] or "").strip()
            if not session and row["first_message"]:
                session = _clean_channel_session(_channel_data(json.loads(row["first_message"])))
                if session in explicit:
                    session = ""  # Keep the manually assigned owner.
            if session:
                if session in owners:
                    raise ValueError(f"Duplicate session_id on tasks {owners[session]} and {row['id']}")
                owners[session] = row["id"]
            if session != row["session_id"]:
                updates.append((session, row["id"]))
        for params in updates:
            self._exec("UPDATE {tasks} SET session_id = ? WHERE id = ?", params)

    def _load(self, task_id: str, *, lock: bool = False) -> _Stored | None:
        lock_sql = self._row_lock_sql if lock else ""
        row = self._exec(
            """
            SELECT id, context_id, state, status_message_json, agent_id, trace_id,
                   cancel_requested, error_code, created_at, updated_at, session_id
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
        channel = _channel_data(first_message)
        stored_session = row["session_id"] or ""
        return _Stored(
            task=_Task(
                id=row["id"],
                context_id=row["context_id"],
                state=TaskState(row["state"]),
                message_ids=[item["message_id"] for item in messages],
                artifacts=artifacts,
                session_id=stored_session,
            ),
            status_message=json.loads(status_json) if status_json else None,
            agent_id=row["agent_id"],
            trace_id=row["trace_id"],
            cancel_requested=bool(row["cancel_requested"]),
            error_code=row["error_code"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            channel=channel,
            session_id=stored_session,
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
            session_id=stored.session_id,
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
        require_text(id=task.id, context_id=task.context_id, state=task.state.value, created_at=now)
        self._exec(
            """
            INSERT INTO {tasks} (
                id, context_id, state, status_message_json, agent_id, trace_id,
                cancel_requested, error_code, created_at, updated_at, session_id
            ) VALUES (?, ?, ?, NULL, ?, ?, 0, NULL, ?, ?, ?)
            """,
            (task.id, task.context_id, task.state.value, agent_id, trace_id, now, now, task.session_id),
        )

    def _save_task(self, stored: _Stored) -> None:
        require_text(state=stored.task.state.value, updated_at=stored.updated_at)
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
        require_text(message_id=message_id, task_id=task.id, role=role)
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
        require_text(task_id=task_id, artifact_id=artifact_id)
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


def _clean_channel_session(channel: dict | None) -> str:
    if not isinstance(channel, dict):
        return ""
    value = channel.get("session_id")
    return value.strip() if isinstance(value, str) else ""

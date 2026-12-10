"""Durable A2A task store.

SQLite remains available for tests and deployments without PostgreSQL.
``PostgresTaskStore`` keeps the same transitions in ``a2a_tasks``,
``a2a_messages``, and ``a2a_artifacts``. Each ``begin``, ``start``, ``finish``,
``append_working``, ``cancel``, and per-task restart is one transaction.
Artifact rows are committed with the state they belong to.
The database does not keep ``Authorization`` or Bearer values.
"""

from __future__ import annotations

import copy
import json
import sqlite3
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

from app.a2a.machine import (
    MachineError,
    Step,
    TaskState,
    TaskView,
    _Task,
    apply_append,
    apply_cancel,
    apply_finish,
    bind_message,
    fail_if_interrupted,
    mark_started,
    new_submitted_task,
)
from app.a2a.models import (
    CHANNEL_INPUT_SCHEMA,
    JSON_MEDIA_TYPE,
    ChannelOutput,
    status_message,
    wire_dump,
)

_SECRET_KEYS = {"authorization", "bearer"}
_CANCEL_TEXT = "任务已取消"
WORKING_TEXT = "正在检索安全经验知识。"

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
        updated_at TEXT NOT NULL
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


class TaskStore(Protocol):
    """Durable task transitions shared by the service layer."""

    def begin(
        self,
        message_id: str,
        *,
        task_id: str | None = None,
        context_id: str | None = None,
        agent_id: str | None = None,
        trace_id: str | None = None,
        message: dict | None = None,
    ) -> Step: ...

    def start(self, task_id: str) -> Step: ...

    def finish(
        self,
        task_id: str,
        outcome: TaskState,
        artifact: dict,
        *,
        channel_output: ChannelOutput | None = None,
        status_text: str | None = None,
    ) -> Step: ...

    def append_working(
        self,
        task_id: str,
        artifact: dict | ChannelOutput,
        *,
        status_text: str | None = None,
    ) -> Step: ...

    def cancel(self, task_id: str) -> Step: ...

    def recover_interrupted(self, *, channel_only: bool = False) -> tuple[TaskView, ...]: ...

    def get(self, task_id: str) -> TaskView: ...

    def get_by_message(self, message_id: str) -> TaskView: ...

    def read_history(self, task_id: str) -> dict[str, Any]: ...

    def close(self) -> None: ...

    def __enter__(self) -> TaskStore: ...

    def __exit__(self, *exc: object) -> None: ...


@dataclass
class _Stored:
    task: _Task
    status_message: dict | None
    agent_id: str | None
    trace_id: str | None
    cancel_requested: bool
    error_code: str | None
    created_at: str
    updated_at: str
    channel: dict | None = None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _reject_secrets(value: object) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, str) and key.lower() in _SECRET_KEYS:
                raise ValueError("不能保存 Authorization 或 Bearer")
            _reject_secrets(item)
    elif isinstance(value, list):
        for item in value:
            _reject_secrets(item)


def _cancel_message(task: _Task, message_id: str) -> dict:
    return {
        "messageId": message_id,
        "role": "ROLE_AGENT",
        "taskId": task.id,
        "contextId": task.context_id,
        "parts": [{"text": _CANCEL_TEXT}],
    }


def _history_text(message: dict | None) -> str:
    channel = _channel_data(message)
    if channel is not None:
        text = channel.get("text")
        return text.strip() if isinstance(text, str) else ""
    if not isinstance(message, dict):
        return ""
    parts = message.get("parts")
    if isinstance(parts, list):
        for part in parts:
            if isinstance(part, dict):
                text = part.get("text")
                if isinstance(text, str) and text.strip():
                    return text.strip()
    return ""


def _history_payload(artifact: dict) -> dict | None:
    if not isinstance(artifact, dict):
        return None
    parts = artifact.get("parts")
    if isinstance(parts, list):
        for part in parts:
            if isinstance(part, dict) and isinstance(part.get("data"), dict):
                return part["data"]
        return None
    if isinstance(artifact.get("schema"), str) or isinstance(artifact.get("status"), str):
        return artifact
    return None


def _channel_data(message: dict | None) -> dict | None:
    if message is None:
        return None
    parts = message.get("parts")
    if not isinstance(parts, list) or len(parts) != 1 or not isinstance(parts[0], dict):
        return None
    data = parts[0].get("data")
    if isinstance(data, dict) and data.get("schema") == CHANNEL_INPUT_SCHEMA:
        return data
    return None


def _message_body(task: _Task, message_id: str, message: dict | None) -> tuple[str, dict]:
    if message is None:
        body = {
            "messageId": message_id,
            "role": "ROLE_USER",
            "taskId": task.id,
            "contextId": task.context_id,
        }
    else:
        _reject_secrets(message)
        body = copy.deepcopy(message)
        if "messageId" in body and body["messageId"] != message_id:
            raise MachineError("invalid_state")
        body["messageId"] = message_id
        if _channel_data(body) is None:
            body.setdefault("taskId", task.id)
        body.setdefault("contextId", task.context_id)
    role = body.get("role")
    if not isinstance(role, str) or role == "":
        role = "ROLE_USER"
        body["role"] = role
    return role, body


class _RelationalTaskStore:
    """Shared transitions. Subclasses own the connection and the SQL dialect."""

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

    def begin(
        self,
        message_id: str,
        *,
        task_id: str | None = None,
        context_id: str | None = None,
        agent_id: str | None = None,
        trace_id: str | None = None,
        message: dict | None = None,
    ) -> Step:
        with self._lock:
            try:
                return self._transaction(
                    lambda: self._begin(
                        message_id,
                        task_id=task_id,
                        context_id=context_id,
                        agent_id=agent_id,
                        trace_id=trace_id,
                        message=message,
                    ),
                    write=True,
                )
            except self._integrity_errors():
                replayed = self._transaction(
                    lambda: self._replay_if_present(message_id, task_id, context_id, message),
                    write=False,
                )
                if replayed is None:
                    raise
                return replayed

    def start(self, task_id: str) -> Step:
        with self._lock:
            return self._transaction(lambda: self._start(task_id), write=True)

    def finish(
        self,
        task_id: str,
        outcome: TaskState,
        artifact: dict,
        *,
        channel_output: ChannelOutput | None = None,
        status_text: str | None = None,
    ) -> Step:
        _reject_secrets(artifact)
        with self._lock:
            return self._transaction(
                lambda: self._finish(task_id, outcome, artifact, channel_output, status_text),
                write=True,
            )

    def append_working(
        self,
        task_id: str,
        artifact: dict | ChannelOutput,
        *,
        status_text: str | None = None,
    ) -> Step:
        if isinstance(artifact, dict):
            _reject_secrets(artifact)
        with self._lock:
            return self._transaction(
                lambda: self._append_working(task_id, artifact, status_text), write=True
            )

    def cancel(self, task_id: str) -> Step:
        with self._lock:
            return self._transaction(lambda: self._cancel(task_id), write=True)

    def recover_interrupted(self, *, channel_only: bool = False) -> tuple[TaskView, ...]:
        with self._lock:
            rows = self._exec(
                "SELECT id FROM {tasks} WHERE state IN (?, ?) ORDER BY created_at, id",
                (TaskState.SUBMITTED.value, TaskState.WORKING.value),
            ).fetchall()
            task_ids = [row["id"] for row in rows]
        changed: list[TaskView] = []
        for task_id in task_ids:
            view = self._recover_one(task_id, channel_only=channel_only)
            if view is not None:
                changed.append(view)
        return tuple(changed)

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

    def _recover_one(self, task_id: str, *, channel_only: bool) -> TaskView | None:
        with self._lock:
            return self._transaction(lambda: self._recover(task_id, channel_only), write=True)

    def _transaction(self, work: Callable[[], Any], *, write: bool):
        self._conn.execute(self._write_begin if write else self._read_begin)
        try:
            result = work()
        except Exception:
            self._conn.execute("ROLLBACK")
            raise
        self._conn.execute("COMMIT")
        return result

    def _begin(
        self,
        message_id: str,
        *,
        task_id: str | None,
        context_id: str | None,
        agent_id: str | None,
        trace_id: str | None,
        message: dict | None,
    ) -> Step:
        existing = self._message_row(message_id)
        if existing is not None:
            return self._replay(existing, task_id, context_id, message)
        channel = _channel_data(message)
        if not task_id:
            task = new_submitted_task(self._ids, message_id, context_id)
            now = _now()
            self._insert_task(task, agent_id, trace_id, now)
            self._insert_message(task, message_id, message)
            stored = _Stored(task, None, agent_id, trace_id, False, None, now, now, channel)
            return Step("created", self._view(stored))
        stored = self._load(task_id, lock=True)
        if stored is None:
            raise MachineError("not_found")
        if channel is not None:
            if stored.channel is None:
                raise MachineError("not_found")
            if channel["task_id"] != stored.channel["task_id"]:
                raise MachineError("business_task_mismatch")
        effect = bind_message(stored.task, message_id, context_id)
        if stored.channel is not None:
            self._set_channel_status(stored, WORKING_TEXT)
        stored.updated_at = _now()
        self._save_task(stored)
        self._insert_message(stored.task, message_id, message)
        return Step(effect, self._view(stored))

    def _replay_if_present(
        self,
        message_id: str,
        task_id: str | None,
        context_id: str | None,
        message: dict | None,
    ) -> Step | None:
        winner = self._message_row(message_id)
        if winner is None:
            return None
        return self._replay(winner, task_id, context_id, message)

    def _replay(
        self,
        existing: Any,
        task_id: str | None,
        context_id: str | None,
        message: dict | None,
    ) -> Step:
        stored = self._required(existing["task_id"], lock=True)
        if _channel_data(message) is not None:
            _, body = _message_body(stored.task, existing["message_id"], message)
            if (
                (task_id is not None and task_id != stored.task.id)
                or (context_id is not None and context_id != stored.task.context_id)
                or body != json.loads(existing["message_json"])
            ):
                raise MachineError("message_conflict")
        return Step("replayed", self._view(stored))

    def _start(self, task_id: str) -> Step:
        stored = self._required(task_id, lock=True)
        mark_started(stored.task)
        if stored.channel is not None:
            self._set_channel_status(stored, WORKING_TEXT)
        stored.updated_at = _now()
        self._save_task(stored)
        return Step("started", self._view(stored))

    def _finish(
        self,
        task_id: str,
        outcome: TaskState,
        artifact: dict,
        channel_output: ChannelOutput | None,
        status_text: str | None,
    ) -> Step:
        stored = self._required(task_id, lock=True)
        before = len(stored.task.artifacts)
        effect = apply_finish(stored.task, outcome, artifact)
        if effect == "finished":
            if stored.channel is not None and outcome is TaskState.COMPLETED and (
                channel_output is None or artifact.get("status") != "completed"
            ):
                raise MachineError("invalid_state")
            if channel_output is not None:
                self._require_channel_output(stored, channel_output)
                if outcome is not TaskState.COMPLETED:
                    raise MachineError("invalid_state")
                stored.task.artifacts.append(channel_output.wire())
            stored.task.artifacts[before:] = [
                self._insert_artifact(stored.task.id, item) for item in stored.task.artifacts[before:]
            ]
            if stored.channel is not None:
                stored.status_message = None
                if status_text is not None:
                    self._set_channel_status(stored, status_text)
            stored.updated_at = _now()
            self._save_task(stored)
        return Step(effect, self._view(stored))

    def _append_working(
        self, task_id: str, artifact: dict | ChannelOutput, status_text: str | None
    ) -> Step:
        stored = self._required(task_id, lock=True)
        is_output = isinstance(artifact, ChannelOutput)
        if is_output:
            self._require_channel_output(stored, artifact)
            artifact = artifact.wire()
        before = len(stored.task.artifacts)
        effect = apply_append(stored.task, artifact, channel_output=is_output)
        if effect == "appended":
            stored.task.artifacts[before:] = [
                self._insert_artifact(stored.task.id, item) for item in stored.task.artifacts[before:]
            ]
            if stored.channel is not None and status_text is not None:
                message_id = stored.task.artifacts[-1]["artifactId"]
                self._set_channel_status(stored, status_text, message_id=message_id)
            stored.updated_at = _now()
            self._save_task(stored)
        return Step(effect, self._view(stored))

    @staticmethod
    def _require_channel_output(stored: _Stored, output: ChannelOutput) -> None:
        if stored.channel is None or stored.channel["task_id"] != output.task_id:
            raise MachineError("invalid_state")

    def _set_channel_status(
        self, stored: _Stored, text: str, *, message_id: str | None = None
    ) -> None:
        stored.status_message = wire_dump(status_message(
            message_id=message_id or self._ids(),
            task_id=stored.task.id,
            context_id=stored.task.context_id,
            text=text,
        ))

    def _cancel(self, task_id: str) -> Step:
        stored = self._required(task_id, lock=True)
        effect = apply_cancel(stored.task)
        if effect == "canceled":
            stored.cancel_requested = True
            if stored.channel is not None:
                self._set_channel_status(stored, _CANCEL_TEXT)
            else:
                stored.status_message = _cancel_message(stored.task, self._ids())
            stored.updated_at = _now()
            self._save_task(stored)
        return Step(effect, self._view(stored))

    def _recover(self, task_id: str, channel_only: bool) -> TaskView | None:
        stored = self._load(task_id, lock=True)
        if stored is None or (channel_only and stored.channel is None):
            return None
        if not fail_if_interrupted(stored.task):
            return None
        before = len(stored.task.artifacts) - 1
        if stored.channel is not None:
            self._set_channel_status(stored, stored.task.artifacts[-1]["speech"])
        stored.task.artifacts[before:] = [
            self._insert_artifact(stored.task.id, item) for item in stored.task.artifacts[before:]
        ]
        stored.updated_at = _now()
        self._save_task(stored)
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
                updated_at TEXT NOT NULL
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


def _connect_postgres(dsn: str):
    import psycopg
    from psycopg.rows import dict_row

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
    ) -> None:
        cleaned = dsn.strip()
        if not cleaned:
            raise ValueError("A2A_POSTGRES_DSN 不能为空")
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
        # CREATE TABLE IF NOT EXISTS can still collide when two connections
        # create the row type together. The advisory lock serializes that.
        self._conn.execute("SELECT pg_advisory_lock(825025)").fetchone()
        try:
            for statement in _POSTGRES_SCHEMA:
                self._conn.execute(statement)
        finally:
            self._conn.execute("SELECT pg_advisory_unlock(825025)").fetchone()

    def __repr__(self) -> str:
        state = "closed" if self._closed else "connected"
        return f"PostgresTaskStore({state})"

    def _integrity_errors(self) -> tuple[type[BaseException], ...]:
        import psycopg

        return (psycopg.IntegrityError,)

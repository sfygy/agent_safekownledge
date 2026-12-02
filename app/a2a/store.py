"""SQLite task store.

Each ``begin``, ``start``, ``finish``, ``cancel``, and per-task restart is one
transaction. Artifact rows are committed with the state they belong to.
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
from typing import Protocol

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

_SECRET_KEYS = {"authorization", "bearer"}
_CANCEL_TEXT = "任务已取消"


class TaskStore(Protocol):
    """Durable task transitions shared by the later service layer."""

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

    def finish(self, task_id: str, outcome: TaskState, artifact: dict) -> Step: ...

    def append_working(self, task_id: str, artifact: dict) -> Step: ...

    def cancel(self, task_id: str) -> Step: ...

    def recover_interrupted(self) -> tuple[TaskView, ...]: ...

    def get(self, task_id: str) -> TaskView: ...

    def get_by_message(self, message_id: str) -> TaskView: ...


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


class SqliteTaskStore:
    """WAL SQLite store. A second instance on the same file sees committed rows."""

    def __init__(self, path: str | Path, ids: Callable[[], str] | None = None) -> None:
        self._path = Path(path)
        self._ids = ids or (lambda: str(uuid.uuid4()))
        self._lock = threading.Lock()
        self._closed = False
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

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._conn.close()

    def __enter__(self) -> SqliteTaskStore:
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
            except sqlite3.IntegrityError:
                winner = self._message_task_id(message_id)
                if winner is None:
                    raise
                return Step("replayed", self._load_view(winner))

    def start(self, task_id: str) -> Step:
        with self._lock:
            return self._transaction(lambda: self._start(task_id), write=True)

    def finish(self, task_id: str, outcome: TaskState, artifact: dict) -> Step:
        _reject_secrets(artifact)
        with self._lock:
            return self._transaction(lambda: self._finish(task_id, outcome, artifact), write=True)

    def append_working(self, task_id: str, artifact: dict) -> Step:
        _reject_secrets(artifact)
        with self._lock:
            return self._transaction(lambda: self._append_working(task_id, artifact), write=True)

    def cancel(self, task_id: str) -> Step:
        with self._lock:
            return self._transaction(lambda: self._cancel(task_id), write=True)

    def recover_interrupted(self) -> tuple[TaskView, ...]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id FROM tasks WHERE state IN (?, ?) ORDER BY created_at, id",
                (TaskState.SUBMITTED.value, TaskState.WORKING.value),
            ).fetchall()
            task_ids = [row["id"] for row in rows]
        changed: list[TaskView] = []
        for task_id in task_ids:
            view = self._recover_one(task_id)
            if view is not None:
                changed.append(view)
        return tuple(changed)

    def get(self, task_id: str) -> TaskView:
        with self._lock:
            return self._transaction(lambda: self._load_view(task_id), write=False)

    def get_by_message(self, message_id: str) -> TaskView:
        with self._lock:
            return self._transaction(lambda: self._load_message_view(message_id), write=False)

    def _recover_one(self, task_id: str) -> TaskView | None:
        with self._lock:
            return self._transaction(lambda: self._recover(task_id), write=True)

    def _transaction(self, work: Callable[[], Step | TaskView | None], *, write: bool):
        self._conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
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
        existing = self._message_task_id(message_id)
        if existing is not None:
            return Step("replayed", self._load_view(existing))
        if not task_id:
            task = new_submitted_task(self._ids, message_id, context_id)
            now = _now()
            self._insert_task(task, agent_id, trace_id, now)
            self._insert_message(task, message_id, message)
            stored = _Stored(task, None, agent_id, trace_id, False, None, now, now)
            return Step("created", self._view(stored))
        stored = self._load(task_id)
        if stored is None:
            raise MachineError("not_found")
        effect = bind_message(stored.task, message_id, context_id)
        stored.updated_at = _now()
        self._save_task(stored)
        self._insert_message(stored.task, message_id, message)
        return Step(effect, self._view(stored))

    def _start(self, task_id: str) -> Step:
        stored = self._required(task_id)
        mark_started(stored.task)
        stored.updated_at = _now()
        self._save_task(stored)
        return Step("started", self._view(stored))

    def _finish(self, task_id: str, outcome: TaskState, artifact: dict) -> Step:
        stored = self._required(task_id)
        before = len(stored.task.artifacts)
        effect = apply_finish(stored.task, outcome, artifact)
        if effect == "finished":
            stored.task.artifacts[before:] = [
                self._insert_artifact(stored.task.id, item) for item in stored.task.artifacts[before:]
            ]
            stored.updated_at = _now()
            self._save_task(stored)
        return Step(effect, self._view(stored))

    def _append_working(self, task_id: str, artifact: dict) -> Step:
        stored = self._required(task_id)
        before = len(stored.task.artifacts)
        effect = apply_append(stored.task, artifact)
        if effect == "appended":
            stored.task.artifacts[before:] = [
                self._insert_artifact(stored.task.id, item) for item in stored.task.artifacts[before:]
            ]
            stored.updated_at = _now()
            self._save_task(stored)
        return Step(effect, self._view(stored))

    def _cancel(self, task_id: str) -> Step:
        stored = self._required(task_id)
        effect = apply_cancel(stored.task)
        if effect == "canceled":
            stored.cancel_requested = True
            stored.status_message = _cancel_message(stored.task, self._ids())
            stored.updated_at = _now()
            self._save_task(stored)
        return Step(effect, self._view(stored))

    def _recover(self, task_id: str) -> TaskView | None:
        stored = self._load(task_id)
        if stored is None or not fail_if_interrupted(stored.task):
            return None
        before = len(stored.task.artifacts) - 1
        stored.task.artifacts[before:] = [
            self._insert_artifact(stored.task.id, item) for item in stored.task.artifacts[before:]
        ]
        stored.updated_at = _now()
        self._save_task(stored)
        return self._view(stored)

    def _load_message_view(self, message_id: str) -> TaskView:
        task_id = self._message_task_id(message_id)
        if task_id is None:
            raise MachineError("not_found")
        return self._load_view(task_id)

    def _required(self, task_id: str) -> _Stored:
        stored = self._load(task_id)
        if stored is None:
            raise MachineError("not_found")
        return stored

    def _load_view(self, task_id: str) -> TaskView:
        stored = self._required(task_id)
        return self._view(stored)

    def _load(self, task_id: str) -> _Stored | None:
        row = self._conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if row is None:
            return None
        message_ids = [
            item["message_id"]
            for item in self._conn.execute(
                "SELECT message_id FROM messages WHERE task_id = ? ORDER BY rowid",
                (task_id,),
            )
        ]
        artifacts = [
            json.loads(item["artifact_json"])
            for item in self._conn.execute(
                "SELECT artifact_json FROM artifacts WHERE task_id = ? ORDER BY seq",
                (task_id,),
            )
        ]
        status_json = row["status_message_json"]
        return _Stored(
            task=_Task(
                id=row["id"],
                context_id=row["context_id"],
                state=TaskState(row["state"]),
                message_ids=message_ids,
                artifacts=artifacts,
            ),
            status_message=json.loads(status_json) if status_json else None,
            agent_id=row["agent_id"],
            trace_id=row["trace_id"],
            cancel_requested=bool(row["cancel_requested"]),
            error_code=row["error_code"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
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
        )

    def _message_task_id(self, message_id: str) -> str | None:
        row = self._conn.execute(
            "SELECT task_id FROM messages WHERE message_id = ?",
            (message_id,),
        ).fetchone()
        if row is None:
            return None
        return row["task_id"]

    def _insert_task(self, task: _Task, agent_id: str | None, trace_id: str | None, now: str) -> None:
        self._conn.execute(
            """
            INSERT INTO tasks (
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
        self._conn.execute(
            """
            UPDATE tasks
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
        self._conn.execute(
            "INSERT INTO messages (message_id, task_id, role, message_json) VALUES (?, ?, ?, ?)",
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
                "parts": [{"data": copy.deepcopy(body), "mediaType": "application/json"}],
            }
        seq = self._conn.execute(
            "SELECT COALESCE(MAX(seq), 0) + 1 AS seq FROM artifacts WHERE task_id = ?",
            (task_id,),
        ).fetchone()["seq"]
        self._conn.execute(
            """
            INSERT INTO artifacts (task_id, seq, artifact_id, artifact_json)
            VALUES (?, ?, ?, ?)
            """,
            (task_id, seq, artifact_id, json.dumps(stored, ensure_ascii=False)),
        )
        return stored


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
        body.setdefault("taskId", task.id)
        body.setdefault("contextId", task.context_id)
    role = body.get("role")
    if not isinstance(role, str) or role == "":
        role = "ROLE_USER"
        body["role"] = role
    return role, body

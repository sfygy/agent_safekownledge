"""In-memory task state machine.

``TaskState`` values are the A2A 1.0 names. The transition rules live in
``transitions.py`` and are shared with the durable stores. This module keeps
tasks in memory under one lock and does not speak HTTP.
"""

from __future__ import annotations

import copy
import threading
import uuid
from collections.abc import Callable

from app.a2a.constants import TaskState
from app.a2a.task_types import MachineError, Step, TaskView, _Task
from app.a2a.transitions import (
    apply_append,
    apply_cancel,
    apply_finish,
    bind_message,
    fail_if_interrupted,
    mark_started,
    new_submitted_task,
)

# Re-exported so ``from app.a2a.machine import ...`` keeps working.
__all__ = [
    "MachineError",
    "Step",
    "TaskMachine",
    "TaskState",
    "TaskView",
    "_Task",
    "apply_append",
    "apply_cancel",
    "apply_finish",
    "bind_message",
    "fail_if_interrupted",
    "mark_started",
    "new_submitted_task",
]


class TaskMachine:
    """Apply the task transitions from the A2A design.

    A new task is ``begin`` then ``start``, then ``finish``. ``finish`` stores
    one artifact and moves to ``TASK_STATE_COMPLETED``, ``TASK_STATE_FAILED``,
    or ``TASK_STATE_INPUT_REQUIRED``. ``cancel`` stays canceled even if
    ``finish`` arrives later. ``recover_interrupted`` fails tasks still
    submitted or working after a process restart.
    """

    def __init__(self, ids: Callable[[], str] | None = None) -> None:
        self._ids = ids or (lambda: str(uuid.uuid4()))
        self._lock = threading.Lock()
        self._tasks: dict[str, _Task] = {}
        self._messages: dict[str, str] = {}
        self._sessions: dict[str, str] = {}

    def begin(
        self,
        message_id: str,
        *,
        task_id: str | None = None,
        context_id: str | None = None,
        session_id: str | None = None,
    ) -> Step:
        with self._lock:
            existing_id = self._messages.get(message_id)
            if existing_id is not None:
                return Step("replayed", self._view(self._tasks[existing_id]))
            incoming_session = (
                session_id.strip() if isinstance(session_id, str) else ""
            )
            if not task_id and incoming_session:
                task_id = self._sessions.get(incoming_session)
            if not task_id:
                task = new_submitted_task(
                    self._ids,
                    message_id,
                    context_id,
                    session_id=incoming_session,
                )
                self._tasks[task.id] = task
                self._messages[message_id] = task.id
                if incoming_session:
                    self._sessions[incoming_session] = task.id
                return Step("created", self._view(task))
            task = self._tasks.get(task_id)
            if task is None:
                raise MachineError("not_found")
            if session_id is not None and incoming_session != task.session_id:
                raise MachineError("session_mismatch")
            effect = bind_message(task, message_id, context_id)
            self._messages[message_id] = task.id
            return Step(effect, self._view(task))

    def start(self, task_id: str) -> Step:
        with self._lock:
            task = self._require(task_id)
            mark_started(task)
            return Step("started", self._view(task))

    def append_working(self, task_id: str, artifact: dict) -> Step:
        """Store one interim artifact without leaving ``WORKING``."""

        with self._lock:
            task = self._require(task_id)
            effect = apply_append(task, artifact)
            return Step(effect, self._view(task))

    def finish(self, task_id: str, outcome: TaskState, artifact: dict) -> Step:
        """Store one artifact and leave ``WORKING`` in the same step.

        The task state and ``artifact["status"]`` must be a legal pair. A
        canceled task keeps its state and drops the artifact.
        """

        with self._lock:
            task = self._require(task_id)
            effect = apply_finish(task, outcome, artifact)
            return Step(effect, self._view(task))

    def cancel(self, task_id: str) -> Step:
        with self._lock:
            task = self._require(task_id)
            effect = apply_cancel(task)
            return Step(effect, self._view(task))

    def recover_interrupted(self) -> tuple[TaskView, ...]:
        with self._lock:
            changed: list[TaskView] = []
            for task in self._tasks.values():
                if fail_if_interrupted(task):
                    changed.append(self._view(task))
            return tuple(changed)

    def get(self, task_id: str) -> TaskView:
        with self._lock:
            return self._view(self._require(task_id))

    def _require(self, task_id: str) -> _Task:
        task = self._tasks.get(task_id)
        if task is None:
            raise MachineError("not_found")
        return task

    def _view(self, task: _Task) -> TaskView:
        return TaskView(
            id=task.id,
            context_id=task.context_id,
            state=task.state,
            message_ids=tuple(task.message_ids),
            artifacts=tuple(copy.deepcopy(item) for item in task.artifacts),
            session_id=task.session_id,
        )

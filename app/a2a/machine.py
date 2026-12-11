"""In-memory task state machine.

``TaskState`` values are the A2A 1.0 names. The transition helpers are shared
with the SQLite store. This module does not store tasks on disk and does not
speak HTTP.
"""

from __future__ import annotations

import copy
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum


class TaskState(StrEnum):
    """A2A 1.0 task states. ``AUTH_REQUIRED`` is recognized and not entered."""

    SUBMITTED = "TASK_STATE_SUBMITTED"
    WORKING = "TASK_STATE_WORKING"
    INPUT_REQUIRED = "TASK_STATE_INPUT_REQUIRED"
    COMPLETED = "TASK_STATE_COMPLETED"
    FAILED = "TASK_STATE_FAILED"
    CANCELED = "TASK_STATE_CANCELED"
    REJECTED = "TASK_STATE_REJECTED"
    AUTH_REQUIRED = "TASK_STATE_AUTH_REQUIRED"


_TERMINAL = {TaskState.COMPLETED, TaskState.FAILED, TaskState.CANCELED, TaskState.REJECTED}
_CANCELABLE = {TaskState.SUBMITTED, TaskState.WORKING, TaskState.INPUT_REQUIRED}
_OUTCOME_STATUS = {
    TaskState.COMPLETED: {"completed", "need_clarify"},
    TaskState.FAILED: {"failed"},
    TaskState.INPUT_REQUIRED: {"need_clarify", "need_delegate"},
}
_INTERIM_SCHEMAS = frozenset({"lng.local.task_path/v0", "lng.local.task_progress/v0"})
_INTERIM_WORKER_STATUS = frozenset({"task_path", "progress"})
_WORKER_OUTPUT_SCHEMA = "lng.station.worker.output/v1"


class MachineError(Exception):
    """A state-machine request cannot be applied.

    ``code`` is ``not_found``, ``context_mismatch``, ``busy``, ``closed``,
    ``not_cancelable``, or ``invalid_state``. The HTTP layer maps these later.
    """

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class TaskView:
    id: str
    context_id: str
    state: TaskState
    message_ids: tuple[str, ...]
    artifacts: tuple[dict, ...]
    status_message: dict | None = None
    agent_id: str | None = None
    trace_id: str | None = None
    cancel_requested: bool = False
    error_code: str | None = None
    is_channel: bool = False
    business_task_id: str | None = None


@dataclass(frozen=True)
class Step:
    effect: str
    task: TaskView


@dataclass
class _Task:
    id: str
    context_id: str
    state: TaskState
    message_ids: list[str] = field(default_factory=list)
    artifacts: list[dict] = field(default_factory=list)


def new_submitted_task(allocate: Callable[[], str], message_id: str, context_id: str | None) -> _Task:
    """Create a submitted task and occupy ``message_id``."""

    return _Task(
        id=allocate(),
        context_id=context_id or allocate(),
        state=TaskState.SUBMITTED,
        message_ids=[message_id],
    )


def bind_message(task: _Task, message_id: str, context_id: str | None) -> str:
    """Attach a new message to an existing task, or reject it."""

    if context_id and context_id != task.context_id:
        raise MachineError("context_mismatch")
    if task.state is TaskState.INPUT_REQUIRED:
        task.state = TaskState.WORKING
        task.message_ids.append(message_id)
        return "continued"
    if task.state in {TaskState.SUBMITTED, TaskState.WORKING}:
        raise MachineError("busy")
    if task.state in _TERMINAL:
        raise MachineError("closed")
    raise MachineError("invalid_state")


def mark_started(task: _Task) -> None:
    if task.state is not TaskState.SUBMITTED:
        raise MachineError("invalid_state")
    task.state = TaskState.WORKING


def _append_payload(artifact: dict) -> dict:
    """Return the JSON body stored on an Artifact row."""

    if isinstance(artifact.get("parts"), list):
        for part in artifact["parts"]:
            if isinstance(part, dict) and isinstance(part.get("data"), dict):
                return part["data"]
        raise MachineError("invalid_state")
    if not isinstance(artifact, dict):
        raise MachineError("invalid_state")
    return artifact


def _interim_payload_allowed(payload: dict) -> bool:
    schema = payload.get("schema")
    if schema in _INTERIM_SCHEMAS:
        return True
    if schema == _WORKER_OUTPUT_SCHEMA:
        status = payload.get("status")
        return isinstance(status, str) and status in _INTERIM_WORKER_STATUS
    return False


def apply_append(task: _Task, artifact: dict, *, channel_output: bool = False) -> str:
    """Append one interim Artifact while the task stays ``WORKING``.

    ``CANCELED`` tasks ignore the write. Existing path, progress, and plan
    Worker envelopes are accepted as interim payloads. The store validates any
    complete channel output before applying the append.
    """

    if task.state is TaskState.CANCELED:
        return "ignored"
    if task.state is not TaskState.WORKING:
        raise MachineError("invalid_state")
    if not channel_output and not _interim_payload_allowed(_append_payload(artifact)):
        raise MachineError("invalid_state")
    task.artifacts.append(copy.deepcopy(artifact))
    return "appended"


def apply_finish(task: _Task, outcome: TaskState, artifact: dict) -> str:
    """Append ``artifact`` and leave ``WORKING``, unless the task was canceled.

    ``TASK_STATE_COMPLETED`` accepts ``completed`` or ``need_clarify``.
    ``TASK_STATE_FAILED`` accepts only ``failed``. ``TASK_STATE_INPUT_REQUIRED``
    accepts ``need_clarify`` and ``need_delegate``.
    """

    if task.state is TaskState.CANCELED:
        return "ignored"
    if task.state is not TaskState.WORKING:
        raise MachineError("invalid_state")
    try:
        chosen = TaskState(outcome)
    except ValueError:
        raise MachineError("invalid_state") from None
    allowed = _OUTCOME_STATUS.get(chosen)
    if allowed is None or artifact.get("status") not in allowed:
        raise MachineError("invalid_state")
    task.state = chosen
    task.artifacts.append(copy.deepcopy(artifact))
    return "finished"


def apply_cancel(task: _Task) -> str:
    if task.state in _CANCELABLE:
        task.state = TaskState.CANCELED
        return "canceled"
    if task.state is TaskState.CANCELED:
        return "repeated"
    raise MachineError("not_cancelable")


def fail_if_interrupted(task: _Task) -> bool:
    """Fail a task left submitted or working. Other states stay as they are."""

    if task.state not in {TaskState.SUBMITTED, TaskState.WORKING}:
        return False
    task.artifacts.append(copy.deepcopy(_RESTART_ARTIFACT))
    task.state = TaskState.FAILED
    return True


_RESTART_ARTIFACT = {
    "schema": "lng.station.worker.output/v1",
    "status": "failed",
    "output": {"error": "interrupted_by_restart"},
    "progress": {"link": "", "milestone": "", "percent": 0},
    "speech": "任务因服务重启中断",
    "options": [],
    "delegate_to": None,
}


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

    def begin(
        self,
        message_id: str,
        *,
        task_id: str | None = None,
        context_id: str | None = None,
    ) -> Step:
        with self._lock:
            existing_id = self._messages.get(message_id)
            if existing_id is not None:
                return Step("replayed", self._view(self._tasks[existing_id]))
            if not task_id:
                task = new_submitted_task(self._ids, message_id, context_id)
                self._tasks[task.id] = task
                self._messages[message_id] = task.id
                return Step("created", self._view(task))
            task = self._tasks.get(task_id)
            if task is None:
                raise MachineError("not_found")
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
        )

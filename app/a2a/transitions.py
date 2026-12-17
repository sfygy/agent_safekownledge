"""Task transition rules.

Each function applies one request to a ``_Task`` and is shared by the
in-memory machine and the durable stores. Nothing here stores tasks on disk
or speaks HTTP.
"""

from __future__ import annotations

import copy
from collections.abc import Callable

from app.a2a.constants import (
    CANCELABLE_STATES,
    INTERIM_SCHEMAS,
    INTERIM_WORKER_STATUS,
    OUTCOME_STATUS,
    RESTART_ARTIFACT,
    TERMINAL_STATES,
    WORKER_OUTPUT_SCHEMA,
    TaskState,
)
from app.a2a.task_types import MachineError, _Task


def new_submitted_task(
    allocate: Callable[[], str],
    message_id: str,
    context_id: str | None,
    *,
    session_id: str = "",
) -> _Task:
    """Create a submitted task and occupy ``message_id``."""

    return _Task(
        id=allocate(),
        context_id=context_id or allocate(),
        state=TaskState.SUBMITTED,
        message_ids=[message_id],
        session_id=session_id,
    )


def bind_message(task: _Task, message_id: str, context_id: str | None) -> str:
    """Attach a new message to an existing task, or reject it."""

    if context_id and context_id != task.context_id:
        raise MachineError("context_mismatch")
    if task.state is TaskState.INPUT_REQUIRED or task.state in TERMINAL_STATES:
        # Knowledge Q&A keeps the task open after every round. A previously
        # terminal task from older data can also be reopened by a new message
        # on the same session/task, so the window stays usable.
        task.state = TaskState.WORKING
        task.message_ids.append(message_id)
        return "continued"
    if task.state in {TaskState.SUBMITTED, TaskState.WORKING}:
        raise MachineError("busy")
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
    if schema in INTERIM_SCHEMAS:
        return True
    if schema == WORKER_OUTPUT_SCHEMA:
        status = payload.get("status")
        return isinstance(status, str) and status in INTERIM_WORKER_STATUS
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
    allowed = OUTCOME_STATUS.get(chosen)
    if allowed is None or artifact.get("status") not in allowed:
        raise MachineError("invalid_state")
    task.state = chosen
    task.artifacts.append(copy.deepcopy(artifact))
    return "finished"


def apply_cancel(task: _Task) -> str:
    if task.state in CANCELABLE_STATES:
        task.state = TaskState.CANCELED
        return "canceled"
    if task.state is TaskState.CANCELED:
        return "repeated"
    raise MachineError("not_cancelable")


def fail_if_interrupted(task: _Task) -> bool:
    """Fail a task left submitted or working. Other states stay as they are."""

    if task.state not in {TaskState.SUBMITTED, TaskState.WORKING}:
        return False
    task.artifacts.append(copy.deepcopy(RESTART_ARTIFACT))
    task.state = TaskState.FAILED
    return True

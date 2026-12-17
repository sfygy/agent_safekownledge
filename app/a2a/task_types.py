"""Task records shared by the state machine, the stores, and the service."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.a2a.constants import TaskState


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
    session_id: str = ""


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
    session_id: str = ""

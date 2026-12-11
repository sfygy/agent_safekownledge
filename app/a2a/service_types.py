"""Service-level vocabulary: agent identity, fixed texts, and error types."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from app.a2a.adapter import WorkerAdaptation
from app.a2a.constants import TaskState
from app.a2a.task_types import TaskView

AGENT_ID = "safety_experience_kb"
DELEGATE_TEXT = "本轮问题超出安全知识问答范围。"
SETTLED_STATES = frozenset(
    {
        TaskState.COMPLETED,
        TaskState.FAILED,
        TaskState.CANCELED,
        TaskState.REJECTED,
        TaskState.INPUT_REQUIRED,
    }
)
Executor = Callable[[Mapping[str, Any]], WorkerAdaptation]


class ServiceError(Exception):
    """A task operation cannot continue.

    ``code`` identifies the state-machine, input, or transport error.
    """

    def __init__(self, code: str, task_id: str | None = None) -> None:
        self.code = code
        self.task_id = task_id
        super().__init__(code)


@dataclass(frozen=True)
class Submission:
    view: TaskView
    data: dict[str, Any]
    message_id: str
    execute: bool

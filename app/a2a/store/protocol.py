"""The durable task store contract and the record held for one task."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from app.a2a.constants import TaskState
from app.a2a.models import ChannelOutput
from app.a2a.task_types import Step, TaskView, _Task


# Persist inside finish, then publish any cache update only after commit.
SaveTurn = Callable[[], Callable[[], None] | None]


class TaskStore(Protocol):
    """Durable task transitions shared by the service layer."""

    def begin(
        self,
        message_id: str,
        *,
        task_id: str | None = None,
        context_id: str | None = None,
        session_id: str | None = None,
        agent_id: str | None = None,
        trace_id: str | None = None,
        message: dict | None = None,
        session_memory: bool = False,
    ) -> Step: ...

    def start(self, task_id: str) -> Step: ...

    def finish(
        self,
        task_id: str,
        outcome: TaskState,
        artifact: dict,
        *,
        channel_output: ChannelOutput | None = None,
        expected_message_id: str | None = None,
        status_text: str | None = None,
        save_turn: SaveTurn | None = None,
    ) -> Step: ...

    def append_working(
        self,
        task_id: str,
        artifact: dict | ChannelOutput,
        *,
        expected_message_id: str | None = None,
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
    session_id: str = ""

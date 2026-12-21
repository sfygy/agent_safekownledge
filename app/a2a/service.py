"""Accept, run, query, and cancel A2A tasks.

The default executor calls ``adapt_worker``, which answers through the
existing knowledge base. Tests can inject another executor. Execution lives
in ``task_execution`` and SSE frames in ``sse_stream``.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable, Mapping
from typing import Any

from pydantic import ValidationError

from app.a2a.adapter import (
    ChannelFileNotSupported,
    WorkerAdaptation,
    WorkerInputError,
    adapt_worker,
    channel_to_worker,
    prior_turn_from_history,
    validate_worker_input,
)
from app.a2a.constants import CHANNEL_OUTPUT_SCHEMA, TaskState
from app.a2a.models import Artifact, ChannelInput, Message, SendMessageRequest, Task, TaskStatus
from app.a2a.service_types import AGENT_ID, DELEGATE_TEXT, Executor, ServiceError, Submission
from app.a2a.sse_stream import _EventStream, _artifact_data
from app.a2a.session_memory import SubjectSelector
from app.a2a.store import TaskStore
from app.a2a.store.turns import SessionTurns
from app.a2a.task_execution import _TaskExecution, _last_message_id, _worker_data_with_l1
from app.a2a.task_types import MachineError, TaskView
from app.config import DEFAULT_A2A_SSE_TIMEOUT_SECONDS

logger = logging.getLogger("app.a2a")

# ``_worker_data_with_l1`` is re-exported for existing imports.
__all__ = [
    "AGENT_ID",
    "DELEGATE_TEXT",
    "ServiceError",
    "Submission",
    "TaskService",
    "_worker_data_with_l1",
    "fake_executor",
    "knowledge_executor",
]


def knowledge_executor(data: Mapping[str, Any]) -> WorkerAdaptation:
    """Answer through the existing knowledge-base adapter."""

    return adapt_worker(data)


def fake_executor(data: Mapping[str, Any]) -> WorkerAdaptation:
    """Complete the step without calling the knowledge base."""

    return adapt_worker(data, answer=_fake_answer)


def _fake_answer(_question: str, **_kwargs: object) -> dict[str, Any]:
    return {
        "status": "completed",
        "speech": "按原文回答。",
        "output": {
            "answer_status": "answered",
            "citations": [],
            "suggest_intent": None,
        },
        "cards": [],
    }


class TaskService(_TaskExecution, _EventStream):
    """Drive one store. Execution is synchronous unless ``spawn`` is used."""

    def __init__(
        self,
        store: TaskStore,
        *,
        executor: Executor | None = None,
        wait_seconds: int = 90,
        sse_timeout_seconds: float | None = None,
        ids: Callable[[], str] | None = None,
        settings: Any = None,
        subject_selector: SubjectSelector | None = None,
    ) -> None:
        self.store = store
        self.executor = executor or knowledge_executor
        self.wait_seconds = wait_seconds
        configured_sse = (
            sse_timeout_seconds
            if sse_timeout_seconds is not None
            else getattr(settings, "a2a_sse_timeout_seconds", DEFAULT_A2A_SSE_TIMEOUT_SECONDS)
        )
        self.sse_timeout_seconds = max(0.0, float(configured_sse))
        self._ids = ids or (lambda: str(uuid.uuid4()))
        self.settings = settings
        config = getattr(settings, "memory", None)
        self.turns = SessionTurns(store, config) if config and config.enabled else None
        self.subject_selector = subject_selector

    def submit(self, request: SendMessageRequest) -> Submission:
        message = request.message
        try:
            payload = message.parts[0].data
            if self.turns and isinstance(payload, dict) and payload.get("task_id") == "":
                payload = {**payload, "task_id": None}
            channel = ChannelInput.model_validate(payload)
            data = channel_to_worker(channel, trace_id=self._ids())
            trace_id, _actor = validate_worker_input(data)
        except ChannelFileNotSupported as exc:
            raise ServiceError("content_type_not_supported") from exc
        except (ValidationError, WorkerInputError) as exc:
            raise ServiceError("invalid_argument") from exc

        body = message.model_dump(mode="json", exclude_none=True)
        body["parts"][0]["data"] = channel.model_dump(mode="json", by_alias=True)
        try:
            step = self.store.begin(
                message.messageId,
                task_id=message.taskId,
                context_id=message.contextId,
                session_id=channel.session_id,
                agent_id=AGENT_ID,
                trace_id=trace_id,
                message=body,
                **({"session_memory": True} if self.turns else {}),
            )
        except MachineError as exc:
            raise ServiceError(exc.code, message.taskId) from exc
        except ValueError as exc:
            raise ServiceError("invalid_argument", message.taskId) from exc
        view = step.task
        execute = False
        if step.effect == "created":
            try:
                view = self.store.start(view.id).task
                execute = True
                reason = "started"
            except MachineError as exc:
                view = self.store.get(view.id)
                reason = exc.code
        elif step.effect == "continued":
            execute = view.state is TaskState.WORKING
            reason = step.effect
            if execute:
                prior = prior_turn_from_history(
                    self.store.read_history(view.id),
                    current_message_id=message.messageId,
                    delegate_text=DELEGATE_TEXT,
                )
                if prior is not None:
                    data["step_input"]["prior_turn"] = prior
        elif step.effect == "replayed":
            reason = step.effect
        else:
            raise ServiceError("invalid_state", view.id)
        self._log(view, message.messageId, reason, session_id=channel.session_id)
        data["_a2a_message_id"] = message.messageId
        return Submission(view, data, message.messageId, execute)

    def get(self, task_id: str) -> TaskView:
        return self._get(task_id)

    def cancel(self, task_id: str) -> TaskView:
        self._get(task_id)
        try:
            step = self.store.cancel(task_id)
        except MachineError as exc:
            raise ServiceError(exc.code, task_id) from exc
        self._log(step.task, _last_message_id(step.task), step.effect)
        return step.task

    def as_task(self, view: TaskView) -> Task:
        message = Message.model_validate(view.status_message) if view.status_message else None
        return Task(
            id=view.id,
            contextId=view.context_id,
            status=TaskStatus(state=view.state, message=message),
            artifacts=[
                Artifact.model_validate(item)
                for item in view.artifacts
                if _artifact_data(item).get("schema") == CHANNEL_OUTPUT_SCHEMA
            ],
        )

    def _get(self, task_id: str) -> TaskView:
        try:
            view = self.store.get(task_id)
        except MachineError as exc:
            raise ServiceError(exc.code, task_id) from exc
        if not view.is_channel:
            raise ServiceError("not_found", task_id)
        return view

    def _log(self, view: TaskView, message_id: str, reason: str, *, session_id: str = "") -> None:
        logger.info(
            "agent_id=%s messageId=%s task.id=%s trace_id=%s state=%s reason=%s session_id=%r",
            view.agent_id or AGENT_ID,
            message_id,
            view.id,
            view.trace_id or "",
            view.state.value,
            reason,
            session_id,
        )

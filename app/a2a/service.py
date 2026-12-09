"""Accept, run, query, and cancel A2A tasks.

The default executor calls ``adapt_worker``, which answers through the
existing knowledge base. Tests can inject another executor.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any

import anyio

from app.a2a.adapter import (
    FAILED_SPEECH,
    WorkerAdaptation,
    WorkerInputError,
    adapt_worker,
    validate_worker_input,
)
from app.a2a.events import artifact_frame, status_frame, task_frame
from app.a2a.machine import MachineError, TaskState, TaskView
from app.a2a.models import (
    Artifact,
    InboundMessage,
    Message,
    SendMessageRequest,
    StreamEvent,
    Task,
    TaskStatus,
    status_message,
)
from app.a2a.store import TaskStore

logger = logging.getLogger("app.a2a")

AGENT_ID = "safety_experience_kb"
WORKING_TEXT = "正在检索安全经验知识。"
_SETTLED = {
    TaskState.COMPLETED,
    TaskState.FAILED,
    TaskState.CANCELED,
    TaskState.REJECTED,
    TaskState.INPUT_REQUIRED,
}
Executor = Callable[[Mapping[str, Any]], WorkerAdaptation]


class ServiceError(Exception):
    """A task operation cannot continue.

    ``code`` matches ``MachineError`` or is ``deadline`` or ``invalid_argument``.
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


class TaskService:
    """Drive one store. Execution is synchronous unless ``spawn`` is used."""

    def __init__(
        self,
        store: TaskStore,
        *,
        executor: Executor | None = None,
        wait_seconds: int = 90,
        ids: Callable[[], str] | None = None,
        settings: Any = None,
    ) -> None:
        self.store = store
        self.executor = executor or knowledge_executor
        self.wait_seconds = wait_seconds
        self._ids = ids or (lambda: str(uuid.uuid4()))
        self.settings = settings

    def submit(self, request: SendMessageRequest) -> Submission:
        message = request.message
        data = _worker_data(message)
        try:
            trace_id, _actor = validate_worker_input(data)
        except WorkerInputError as exc:
            raise ServiceError("invalid_argument") from exc
        body = message.model_dump(mode="json", exclude_none=True)
        try:
            step = self.store.begin(
                message.messageId,
                task_id=message.taskId,
                context_id=message.contextId,
                agent_id=AGENT_ID,
                trace_id=trace_id,
                message=body,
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
        elif step.effect == "replayed":
            reason = step.effect
        else:
            raise ServiceError("invalid_state", view.id)
        self._log(view, message.messageId, reason)
        return Submission(view, dict(data), message.messageId, execute)

    def run(self, task_id: str, data: Mapping[str, Any]) -> TaskView:
        """Execute after ``WORKING`` is committed. A canceled task drops the result.

        A store rejection or unexpected error still leaves a failed artifact when
        the task is working, so the thread does not exit with the task stuck.
        """

        try:
            return self._execute(task_id, data)
        except Exception:
            logger.exception("a2a internal")
            return self._mark_failed(task_id)

    def _execute(self, task_id: str, data: Mapping[str, Any]) -> TaskView:
        current = self._get(task_id)
        if current.state is not TaskState.WORKING:
            self._log(current, _last_message_id(current), "discarded")
            return current
        def publish(body: Mapping[str, Any]) -> None:
            self.store.append_working(task_id, dict(body))

        def l2_abort() -> bool:
            try:
                return self._get(task_id).state is not TaskState.WORKING
            except Exception:
                return False

        run_data = _worker_data_with_l1(data, publish, self.settings, l2_abort=l2_abort)
        try:
            adapted = self.executor(run_data)
        except Exception:
            adapted = _failed_adaptation(current.trace_id)
        if not isinstance(adapted, WorkerAdaptation):
            adapted = _failed_adaptation(current.trace_id)
        current = self._get(task_id)
        if current.state is not TaskState.WORKING:
            self._log(current, _last_message_id(current), "discarded")
            return current
        try:
            step = self.store.finish(task_id, adapted.task_outcome, adapted.artifact_data)
        except MachineError:
            current = self._get(task_id)
            self._log(current, _last_message_id(current), "discarded")
            return current
        except Exception:
            self._log(current, _last_message_id(current), "finish_rejected")
            return self._mark_failed(task_id)
        self._log(step.task, _last_message_id(step.task), step.effect)
        return step.task

    def _mark_failed(self, task_id: str) -> TaskView:
        try:
            current = self.store.get(task_id)
        except Exception:
            logger.exception("a2a internal")
            raise
        if current.state is not TaskState.WORKING:
            return current
        try:
            step = self.store.finish(
                task_id,
                TaskState.FAILED,
                _failed_adaptation(current.trace_id).artifact_data,
            )
        except Exception:
            logger.exception("a2a internal")
            return current
        self._log(step.task, _last_message_id(step.task), step.effect)
        return step.task

    def spawn(self, task_id: str, data: Mapping[str, Any]) -> None:
        threading.Thread(
            target=self.run,
            args=(task_id, dict(data)),
            name=f"a2a-{task_id}",
            daemon=True,
        ).start()

    def wait_for(self, task_id: str) -> TaskView:
        deadline = time.monotonic() + self.wait_seconds
        while True:
            view = self._get(task_id)
            if view.state in _SETTLED:
                return view
            if time.monotonic() >= deadline:
                self._log(view, _last_message_id(view), "deadline")
                raise ServiceError("deadline", task_id)
            time.sleep(0.01)

    def get(self, task_id: str) -> TaskView:
        return self._get(task_id)

    def cancel(self, task_id: str) -> TaskView:
        try:
            step = self.store.cancel(task_id)
        except MachineError as exc:
            raise ServiceError(exc.code, task_id) from exc
        self._log(step.task, _last_message_id(step.task), step.effect)
        return step.task

    def iter_events(self, submission: Submission) -> Iterator[StreamEvent]:
        """Push the opening snapshot, then artifacts committed by the background run.

        The caller starts ``spawn`` before iterating. Closing this iterator does
        not stop that run.
        """

        yield task_frame(self.as_task(submission.view))
        if not submission.execute:
            return
        seen = len(submission.view.artifacts)
        while True:
            events, seen, done = self._poll(submission.view.id, seen)
            yield from events
            if done:
                return
            time.sleep(0.01)

    async def watch(self, submission: Submission) -> AsyncIterator[StreamEvent]:
        """Same frames as ``iter_events``, waiting without blocking the event loop."""

        yield task_frame(self.as_task(submission.view))
        if not submission.execute:
            return
        seen = len(submission.view.artifacts)
        while True:
            events, seen, done = await anyio.to_thread.run_sync(self._poll, submission.view.id, seen)
            for event in events:
                yield event
            if done:
                return
            await anyio.sleep(0.01)

    def _poll(self, task_id: str, seen: int) -> tuple[list[StreamEvent], int, bool]:
        view = self._get(task_id)
        if len(view.artifacts) > seen:
            frames = [
                artifact_frame(view.id, view.context_id, Artifact.model_validate(artifact))
                for artifact in view.artifacts[seen:]
            ]
            return frames, len(view.artifacts), False
        if view.state in _SETTLED:
            return [status_frame(self.as_task(view))], seen, True
        return [], seen, False

    def as_task(self, view: TaskView) -> Task:
        if view.status_message is not None:
            message = Message.model_validate(view.status_message)
        else:
            message = status_message(
                message_id=self._ids(),
                task_id=view.id,
                context_id=view.context_id,
                text=_status_text(view),
            )
        return Task(
            id=view.id,
            contextId=view.context_id,
            status=TaskStatus(state=view.state, message=message),
            artifacts=[Artifact.model_validate(item) for item in view.artifacts],
        )

    def _get(self, task_id: str) -> TaskView:
        try:
            return self.store.get(task_id)
        except MachineError as exc:
            raise ServiceError(exc.code, task_id) from exc

    def _log(self, view: TaskView, message_id: str, reason: str) -> None:
        logger.info(
            "agent_id=%s messageId=%s task.id=%s trace_id=%s state=%s reason=%s",
            view.agent_id or AGENT_ID,
            message_id,
            view.id,
            view.trace_id or "",
            view.state.value,
            reason,
        )


def _worker_data_with_l1(
    data: Mapping[str, Any],
    publish: Any,
    settings: Any = None,
    l2_abort: Any = None,
) -> dict[str, Any]:
    body = dict(data)
    config = dict(body.get("config") or {})
    configurable = dict(config.get("configurable") or {})
    configurable["l1_publish"] = publish
    if settings is not None:
        configurable["l2_settings"] = settings
    if callable(l2_abort):
        configurable["l2_abort"] = l2_abort
    config["configurable"] = configurable
    body["config"] = config
    return body


def _worker_data(message: InboundMessage) -> dict[str, Any]:
    for part in message.parts:
        if part.data is not None and part.mediaType == "application/json":
            return part.data
    raise ServiceError("invalid_argument")


def _status_text(view: TaskView) -> str:
    if view.state in {TaskState.SUBMITTED, TaskState.WORKING}:
        return WORKING_TEXT
    if not view.artifacts:
        return ""
    parts = view.artifacts[-1].get("parts")
    if not isinstance(parts, list) or not parts or not isinstance(parts[-1], dict):
        return ""
    data = parts[-1].get("data")
    speech = data.get("speech") if isinstance(data, dict) else None
    return speech if isinstance(speech, str) else ""


def _last_message_id(view: TaskView) -> str:
    if view.message_ids:
        return view.message_ids[-1]
    return ""


def _failed_adaptation(trace_id: str | None) -> WorkerAdaptation:
    return WorkerAdaptation(
        task_outcome=TaskState.FAILED,
        artifact_data={
            "schema": "lng.station.worker.output/v1",
            "status": "failed",
            "output": {"error": "worker_failed"},
            "progress": {"link": "", "milestone": "", "percent": 0},
            "speech": FAILED_SPEECH,
            "options": [],
            "delegate_to": None,
        },
        trace_id=trace_id,
        actor={},
    )

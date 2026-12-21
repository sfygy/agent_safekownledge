"""Run the worker for one working task and commit its outcome.

Mixed into ``TaskService``; uses its ``store``, ``executor``, ``settings``,
``wait_seconds``, ``_get``, and ``_log``.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Mapping
from typing import Any

from app.a2a.adapter import (
    FAILED_SPEECH,
    OUTPUT_SCHEMA,
    WorkerAdaptation,
    channel_answer,
    worker_progress_text,
)
from app.a2a.citation_display import InvalidCitation
from app.a2a.constants import TaskState
from app.a2a.service_types import DELEGATE_TEXT, SETTLED_STATES, ServiceError
from app.a2a.session_memory import compact_turn, rewrite
from app.a2a.task_types import TaskView
from app.query.context import contextualize_question

logger = logging.getLogger("app.a2a")


class _TaskExecution:
    """Execute a WORKING task, in the caller's thread or a spawned one."""

    def run(self, task_id: str, data: Mapping[str, Any]) -> TaskView:
        """Execute after ``WORKING`` is committed. A canceled task drops the result.

        A store rejection or unexpected error still records a failure when
        the task is working, so the thread does not exit with the task stuck.
        """

        worker_data = dict(data)
        message_id = worker_data.pop("_a2a_message_id")
        try:
            return self._execute(task_id, worker_data, message_id)
        except Exception:
            logger.exception("a2a internal")
            return self._mark_failed(task_id, message_id)

    def _execute(self, task_id: str, data: Mapping[str, Any], message_id: str) -> TaskView:
        current = self._get(task_id)
        if current.state is not TaskState.WORKING or _last_message_id(current) != message_id:
            self._log(current, _last_message_id(current), "discarded")
            return current

        def publish(body: Mapping[str, Any]) -> None:
            self.store.append_working(
                task_id, dict(body), expected_message_id=message_id, status_text=worker_progress_text(body)
            )

        def l2_abort() -> bool:
            try:
                view = self._get(task_id)
                return view.state is not TaskState.WORKING or _last_message_id(view) != message_id
            except Exception:
                return False

        run_data = _worker_data_with_l1(data, publish, self.settings, l2_abort=l2_abort)
        record_turn = self.turns is not None
        try:
            if self.turns:
                key = (data["actor"]["user_id"], current.session_id)
                step_input = dict(data["step_input"])
                raw = question = step_input["question"]
                if step_input.get("prior_turn"):
                    question = contextualize_question(raw, step_input["prior_turn"])
                else:
                    try:
                        history = self.turns.recent(key)
                    except Exception as exc:
                        logger.warning("session memory read failed: %s", type(exc).__name__)
                        # A broken turn table must not roll back the answer at finish.
                        record_turn = False
                    else:
                        question = rewrite(raw, history, self.subject_selector)
                        step_input["question"] = question
                run_data["step_input"] = step_input
            adapted = self.executor(run_data)
        except Exception:
            adapted = _failed_adaptation(current.trace_id)
        if not isinstance(adapted, WorkerAdaptation):
            adapted = _failed_adaptation(current.trace_id)
        current = self._get(task_id)
        if current.state is not TaskState.WORKING or _last_message_id(current) != message_id:
            self._log(current, _last_message_id(current), "discarded")
            return current
        try:
            worker = adapted.artifact_data
            output = None
            status_text = None
            if adapted.task_outcome is TaskState.COMPLETED or (
                adapted.task_outcome is TaskState.INPUT_REQUIRED and worker.get("status") == "completed"
            ):
                output = channel_answer(worker, business_task_id=current.business_task_id)
            elif worker.get("status") == "need_delegate":
                status_text = DELEGATE_TEXT
            else:
                speech = worker.get("speech")
                fallback = "请补充问题信息。" if adapted.task_outcome is TaskState.INPUT_REQUIRED else FAILED_SPEECH
                status_text = speech if isinstance(speech, str) and speech.strip() else fallback

            def save_turn():
                return self.turns.append(key, message_id, compact_turn(raw, question, worker))

            step = self.store.finish(
                task_id,
                adapted.task_outcome,
                worker,
                expected_message_id=message_id,
                channel_output=output,
                status_text=status_text,
                **({"save_turn": save_turn} if record_turn else {}),
            )
        except InvalidCitation as exc:
            logger.error("invalid_citation task_id=%s message_id=%s %s", task_id, message_id, exc)
            return self._mark_failed(task_id, message_id, status_text=str(exc))
        except Exception:
            self._log(current, _last_message_id(current), "finish_rejected")
            return self._mark_failed(task_id, message_id)
        self._log(step.task, _last_message_id(step.task), step.effect)
        return step.task

    def _mark_failed(
        self, task_id: str, message_id: str, *, status_text: str = FAILED_SPEECH
    ) -> TaskView:
        try:
            current = self.store.get(task_id)
        except Exception:
            logger.exception("a2a internal")
            raise
        if current.state is not TaskState.WORKING or _last_message_id(current) != message_id:
            return current
        try:
            step = self.store.finish(
                task_id,
                TaskState.FAILED,
                _failed_adaptation(current.trace_id).artifact_data,
                expected_message_id=message_id,
                status_text=status_text,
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
            if view.state in SETTLED_STATES:
                return view
            if time.monotonic() >= deadline:
                self._log(view, _last_message_id(view), "deadline")
                raise ServiceError("deadline", task_id)
            time.sleep(0.01)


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


def _last_message_id(view: TaskView) -> str:
    if view.message_ids:
        return view.message_ids[-1]
    return ""


def _failed_adaptation(trace_id: str | None) -> WorkerAdaptation:
    return WorkerAdaptation(
        task_outcome=TaskState.FAILED,
        artifact_data={
            "schema": OUTPUT_SCHEMA,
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

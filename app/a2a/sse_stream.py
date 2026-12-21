"""Server-Sent Event frames for one submitted task.

Mixed into ``TaskService``; uses its ``as_task``, ``_get``, ``_log``, and
``sse_timeout_seconds``.
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Iterator
from typing import Any

import anyio

from app.a2a.adapter import worker_progress_text
from app.a2a.constants import CHANNEL_OUTPUT_SCHEMA, TaskState
from app.a2a.events import artifact_frame, status_frame, task_frame
from app.a2a.models import (
    Artifact,
    StreamEvent,
    TaskStatus,
    TaskStatusUpdateEvent,
    status_message,
)
from app.a2a.service_types import SETTLED_STATES, Submission


class _EventStream:
    """Push the opening snapshot, then the artifacts a background run commits."""

    def iter_events(self, submission: Submission) -> Iterator[StreamEvent]:
        """Push the opening snapshot, then artifacts committed by the background run.

        The caller starts ``spawn`` before iterating. Closing this iterator does
        not stop that run.
        """

        yield task_frame(self.as_task(submission.view))
        if not submission.execute:
            return
        seen = len(submission.view.artifacts)
        deadline = time.monotonic() + self.sse_timeout_seconds
        while True:
            events, seen, done = self._poll(submission.view.id, seen)
            yield from events
            if done:
                return
            if time.monotonic() >= deadline:
                view = self._get(submission.view.id)
                self._log(view, submission.message_id, "sse_deadline")
                return
            time.sleep(0.01)

    async def watch(self, submission: Submission) -> AsyncIterator[StreamEvent]:
        """Same frames as ``iter_events``, waiting without blocking the event loop."""

        yield task_frame(self.as_task(submission.view))
        if not submission.execute:
            return
        seen = len(submission.view.artifacts)
        deadline = time.monotonic() + self.sse_timeout_seconds
        while True:
            events, seen, done = await anyio.to_thread.run_sync(self._poll, submission.view.id, seen)
            for event in events:
                yield event
            if done:
                return
            if time.monotonic() >= deadline:
                view = await anyio.to_thread.run_sync(self._get, submission.view.id)
                self._log(view, submission.message_id, "sse_deadline")
                return
            await anyio.sleep(0.01)

    def _poll(self, task_id: str, seen: int) -> tuple[list[StreamEvent], int, bool]:
        view = self._get(task_id)
        frames = []
        for artifact in view.artifacts[seen:]:
            data = _artifact_data(artifact)
            if data.get("schema") == CHANNEL_OUTPUT_SCHEMA:
                frames.append(artifact_frame(view.id, view.context_id, Artifact.model_validate(artifact)))
            elif (text := worker_progress_text(data)) is not None:
                message = status_message(
                    message_id=artifact["artifactId"],
                    task_id=view.id,
                    context_id=view.context_id,
                    state=TaskState.WORKING,
                    text=text,
                    business_task_id=view.business_task_id,
                )
                frames.append(StreamEvent(statusUpdate=TaskStatusUpdateEvent(
                    taskId=view.id,
                    contextId=view.context_id,
                    status=TaskStatus(state=TaskState.WORKING, message=message),
                )))
        done = view.state in SETTLED_STATES
        if done:
            frames.append(status_frame(self.as_task(view)))
        return frames, len(view.artifacts), done


def _artifact_data(artifact: dict) -> dict[str, Any]:
    return artifact["parts"][0]["data"]

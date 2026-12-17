"""Encode one Server-Sent Event for the A2A HTTP binding."""

from __future__ import annotations

import json

from app.a2a.models import (
    Artifact,
    StreamEvent,
    Task,
    TaskArtifactUpdateEvent,
    TaskStatusUpdateEvent,
    wire_dump,
)


def task_frame(task: Task) -> StreamEvent:
    return StreamEvent(task=task)


def status_frame(task: Task) -> StreamEvent:
    return StreamEvent(
        statusUpdate=TaskStatusUpdateEvent(
            taskId=task.id,
            contextId=task.contextId,
            status=task.status,
        )
    )


def artifact_frame(task_id: str, context_id: str, artifact: Artifact) -> StreamEvent:
    return StreamEvent(
        artifactUpdate=TaskArtifactUpdateEvent(
            taskId=task_id,
            contextId=context_id,
            artifact=artifact,
        )
    )


def encode_sse(event: StreamEvent) -> str:
    """One ``data:`` frame followed by a blank line."""

    payload = json.dumps(wire_dump(event), ensure_ascii=False, separators=(",", ":"))
    return f"data: {payload}\n\n"

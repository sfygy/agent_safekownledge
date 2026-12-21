"""Tasks, Artifacts, SSE event frames, and their wire helpers."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.a2a.constants import CHANNEL_OUTPUT_SCHEMA, JSON_MEDIA_TYPE, TaskState
from app.a2a.models.channel import ChannelOutput
from app.a2a.models.messages import Message, Part, _one_json_data_part


class TaskStatus(BaseModel):
    model_config = ConfigDict(extra="ignore")

    state: TaskState
    message: Message | None = None


class Artifact(BaseModel):
    model_config = ConfigDict(extra="ignore")

    artifactId: str = Field(min_length=1)
    parts: list[Part] = Field(min_length=1)

    @model_validator(mode="after")
    def require_channel_output(self) -> Artifact:
        ChannelOutput.model_validate(_one_json_data_part(self.parts))
        return self


class Task(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str = Field(min_length=1)
    contextId: str = Field(min_length=1)
    status: TaskStatus
    artifacts: list[Artifact] = Field(default_factory=list)
    history: list[Message] | None = None

    def wire(self, *, history_length: int | None = None) -> dict[str, Any]:
        if history_length is not None and history_length < 0:
            raise ValueError("historyLength 不能为负数")
        payload = wire_dump(self)
        if not history_length:
            payload.pop("history", None)
        elif self.history:
            payload["history"] = [wire_dump(item) for item in self.history[-history_length:]]
        return payload


class SendMessageResponse(BaseModel):
    """Phase-one ``message:send`` body. Only a task is produced."""

    model_config = ConfigDict(extra="ignore")

    task: Task

    def wire(self, *, history_length: int | None = None) -> dict[str, Any]:
        return {"task": self.task.wire(history_length=history_length)}


class TaskStatusUpdateEvent(BaseModel):
    model_config = ConfigDict(extra="ignore")

    taskId: str = Field(min_length=1)
    contextId: str = Field(min_length=1)
    status: TaskStatus


class TaskArtifactUpdateEvent(BaseModel):
    model_config = ConfigDict(extra="ignore")

    taskId: str = Field(min_length=1)
    contextId: str = Field(min_length=1)
    artifact: Artifact


class StreamEvent(BaseModel):
    """One SSE payload. Exactly one of task, status update, or artifact update."""

    model_config = ConfigDict(extra="ignore")

    task: Task | None = None
    statusUpdate: TaskStatusUpdateEvent | None = None
    artifactUpdate: TaskArtifactUpdateEvent | None = None

    @model_validator(mode="after")
    def exactly_one_event(self) -> StreamEvent:
        present = [self.task, self.statusUpdate, self.artifactUpdate]
        if sum(item is not None for item in present) != 1:
            raise ValueError("每一帧恰好包含 task、statusUpdate、artifactUpdate 之一")
        return self


def status_message(
    *,
    message_id: str,
    task_id: str,
    context_id: str,
    text: str,
    state: TaskState,
    business_task_id: str | None = None,
) -> Message:
    # WORKING progress uses channel.output so the brain can read text/blocks.
    if state is TaskState.WORKING:
        data: dict[str, Any] = {
            "schema": CHANNEL_OUTPUT_SCHEMA,
            "task_id": business_task_id,
            "text": text,
            "blocks": [{"type": "inner", "content": text}],
        }
    else:
        data = {"text": text}
    return Message(
        messageId=message_id,
        role="ROLE_AGENT",
        taskId=task_id,
        contextId=context_id,
        parts=[Part(data=data, mediaType=JSON_MEDIA_TYPE)],
    )


def wire_dump(model: BaseModel) -> dict[str, Any]:
    return model.model_dump(mode="json", exclude_none=True)

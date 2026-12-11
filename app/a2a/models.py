"""A2A 1.0 HTTP+JSON objects.

Wire names stay on the models. Short names such as ``user`` and ``working``
are rejected. Unknown fields beside a real Part content field are ignored.
"""

from __future__ import annotations

import base64
from typing import Any, Literal

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, model_validator

from app.a2a.machine import TaskState
from app.config import MAX_QUESTION_LENGTH

_CONTENT_FIELDS = ("text", "raw", "url", "data")
_RAW_LIMIT = 2 * 1024 * 1024
JSON_MEDIA_TYPE = "application/json"
CHANNEL_INPUT_SCHEMA = "lng.station.channel.input/v1"
CHANNEL_OUTPUT_SCHEMA = "lng.station.channel.output/v1"


class ChannelFile(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    url: AnyHttpUrl
    mediaType: str = Field(min_length=1)
    filename: str = Field(min_length=1)


class ChannelInput(BaseModel):
    """The scene-independent data carried by the station's inbound Part."""

    model_config = ConfigDict(extra="forbid", strict=True)

    schema_id: Literal["lng.station.channel.input/v1"] = Field(alias="schema")
    session_id: str
    task_id: str | None = Field(min_length=1)
    user_id: str = Field(min_length=1)
    text: str | None = Field(default=None, max_length=MAX_QUESTION_LENGTH)
    file: list[ChannelFile] = Field(default_factory=list)


class TextStep(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    content: str
    risk: bool


class TextBlock(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    type: Literal["text"]
    style: Literal["body", "bullets", "numbered", "emphasis"]
    content: str = Field(min_length=1)
    steps: list[TextStep] | None = None

    @model_validator(mode="after")
    def numbered_steps(self) -> TextBlock:
        if (self.style == "numbered") != (self.steps is not None):
            raise ValueError("steps 只用于 numbered 文字块")
        return self


class ChannelOutput(BaseModel):
    """Text results for the station channel Q&A profile."""

    model_config = ConfigDict(extra="forbid", strict=True)

    schema_id: Literal["lng.station.channel.output/v1"] = Field(alias="schema")
    task_id: str | None = Field(min_length=1)
    text: str | None = None
    blocks: list[TextBlock] = Field(min_length=1)

    @model_validator(mode="after")
    def non_blank_task_id(self) -> ChannelOutput:
        if self.task_id is not None and not self.task_id.strip():
            raise ValueError("非空 task_id 必须包含有效字符")
        return self

    def wire(self) -> dict[str, Any]:
        data = self.model_dump(mode="json", by_alias=True, exclude_none=True)
        data["task_id"] = self.task_id
        return data


class Part(BaseModel):
    """Exactly one of ``text``, ``raw``, ``url``, or ``data``."""

    model_config = ConfigDict(extra="ignore")

    text: str | None = None
    raw: str | None = None
    url: str | None = None
    data: dict[str, Any] | None = None
    mediaType: str | None = None

    @model_validator(mode="after")
    def one_content_field(self) -> Part:
        present = [name for name in _CONTENT_FIELDS if getattr(self, name) is not None]
        if len(present) != 1:
            raise ValueError("Part 必须恰好包含 text、raw、url、data 之一")
        if self.raw is not None:
            _validate_raw(self.raw)
        return self


def _one_json_data_part(parts: list[Part]) -> dict[str, Any]:
    if len(parts) != 1:
        raise ValueError("必须恰好包含一个 data Part")
    part = parts[0]
    if (
        part.data is None
        or part.mediaType != JSON_MEDIA_TYPE
        or part.model_fields_set.intersection({"text", "raw", "url"})
    ):
        raise ValueError("Part 只接受 data，且 mediaType 为 application/json")
    return part.data


class Message(BaseModel):
    model_config = ConfigDict(extra="ignore")

    messageId: str = Field(min_length=1)
    role: Literal["ROLE_USER", "ROLE_AGENT"]
    parts: list[Part] = Field(min_length=1)
    taskId: str | None = None
    contextId: str | None = Field(default=None, min_length=1)

    @model_validator(mode="before")
    @classmethod
    def blank_task_id(cls, value: Any) -> Any:
        if isinstance(value, dict) and value.get("taskId") == "":
            return {**value, "taskId": None}
        return value

    @model_validator(mode="after")
    def agent_message_has_status_text(self) -> Message:
        if self.role != "ROLE_AGENT":
            return self
        if not self.taskId or not self.contextId:
            raise ValueError("服务端消息必须带 taskId 和 contextId")
        data = _one_json_data_part(self.parts)
        if not isinstance(data.get("text"), str):
            raise ValueError("服务端状态消息必须包含 data.text")
        return self


class InboundMessage(Message):
    """The station Profile accepts one JSON data Part from the client."""

    role: Literal["ROLE_USER"]

    @model_validator(mode="before")
    @classmethod
    def reject_card_reply(cls, value: Any) -> Any:
        if _contains_key(value, "card_reply"):
            raise ValueError("card_reply 不能发给本智能体")
        return value

    @model_validator(mode="after")
    def require_json_data_part(self) -> InboundMessage:
        _one_json_data_part(self.parts)
        return self


class SendMessageConfiguration(BaseModel):
    model_config = ConfigDict(extra="ignore")

    returnImmediately: bool | None = None


class SendMessageRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    message: InboundMessage
    configuration: SendMessageConfiguration | None = None

    @model_validator(mode="before")
    @classmethod
    def reject_card_reply(cls, value: Any) -> Any:
        if _contains_key(value, "card_reply"):
            raise ValueError("card_reply 不能发给本智能体")
        return value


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


class AgentInterface(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str = Field(min_length=1)
    protocolBinding: Literal["HTTP+JSON"]
    protocolVersion: Literal["1.0"]

    @model_validator(mode="after")
    def url_has_no_trailing_slash(self) -> AgentInterface:
        if self.url.endswith("/"):
            raise ValueError("supportedInterfaces.url 不能以斜杠结尾")
        return self


class AgentCapabilities(BaseModel):
    model_config = ConfigDict(extra="forbid")

    streaming: Literal[True] = True
    pushNotifications: Literal[False] = False
    extendedAgentCard: Literal[False] = False


class AgentSkill(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    tags: list[str] = Field(min_length=1)
    inputModes: list[str] | None = None
    outputModes: list[str] | None = None


class SecuritySchemes(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bearer: dict[str, Any]


class AgentCard(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    version: str = Field(min_length=1)
    supportedInterfaces: list[AgentInterface] = Field(min_length=1)
    capabilities: AgentCapabilities
    defaultInputModes: list[str] = Field(min_length=1)
    defaultOutputModes: list[str] = Field(min_length=1)
    skills: list[AgentSkill] = Field(min_length=1)
    securitySchemes: dict[str, Any] | None = None
    securityRequirements: list[dict[str, Any]] | None = None

    def wire(self) -> dict[str, Any]:
        return wire_dump(self)


def status_message(*, message_id: str, task_id: str, context_id: str, text: str) -> Message:
    return Message(
        messageId=message_id,
        role="ROLE_AGENT",
        taskId=task_id,
        contextId=context_id,
        parts=[Part(data={"text": text}, mediaType=JSON_MEDIA_TYPE)],
    )


def wire_dump(model: BaseModel) -> dict[str, Any]:
    return model.model_dump(mode="json", exclude_none=True)


def _validate_raw(value: str) -> None:
    try:
        decoded = base64.b64decode(value, validate=True)
    except Exception as exc:
        raise ValueError("raw 必须是 base64") from exc
    if len(decoded) > _RAW_LIMIT:
        raise ValueError("raw 解码后不能超过 2 MiB")


def _contains_key(value: Any, key: str) -> bool:
    if isinstance(value, dict):
        return key in value or any(_contains_key(item, key) for item in value.values())
    if isinstance(value, list):
        return any(_contains_key(item, key) for item in value)
    return False

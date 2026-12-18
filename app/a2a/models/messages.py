"""Messages, Parts, and the ``message:send`` request body."""

from __future__ import annotations

import base64
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.a2a.constants import JSON_MEDIA_TYPE

_CONTENT_FIELDS = ("text", "raw", "url", "data")
_RAW_LIMIT = 2 * 1024 * 1024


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
        field = "content" if data.get("type") == "inner" else "text"
        if not isinstance(data.get(field), str):
            raise ValueError(f"服务端状态消息必须包含 data.{field}")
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

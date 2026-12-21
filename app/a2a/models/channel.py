"""Station channel profile objects carried inside one JSON data Part."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, field_validator, model_validator

from app.config import MAX_QUESTION_LENGTH


class ChannelFile(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    url: AnyHttpUrl
    mediaType: str = Field(min_length=1)
    filename: str = Field(min_length=1)


class ChannelInput(BaseModel):
    """The scene-independent data carried by the station's inbound Part."""

    model_config = ConfigDict(extra="forbid", strict=True)

    schema_id: Literal["lng.station.channel.input/v1"] = Field(alias="schema")
    session_id: str = Field(min_length=1)
    task_id: str | None = Field(min_length=1)
    user_id: str = Field(min_length=1)
    text: str | None = Field(default=None, max_length=MAX_QUESTION_LENGTH)
    file: list[ChannelFile] = Field(default_factory=list)

    @field_validator("task_id", mode="before")
    @classmethod
    def normalize_blank_task_id(cls, value: Any) -> Any:
        # Brain session turns send "" (or whitespace); treat as no business task.
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("session_id")
    @classmethod
    def normalize_session(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("session_id cannot be blank")
        return value.strip()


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


class QuoteBlock(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    type: Literal["quote"]
    content: str = Field(min_length=1)
    citation: str = Field(min_length=1)


class ChannelOutput(BaseModel):
    """Answer blocks for the station channel Q&A profile."""

    model_config = ConfigDict(extra="forbid", strict=True)

    schema_id: Literal["lng.station.channel.output/v1"] = Field(alias="schema")
    task_id: str | None = Field(min_length=1)
    text: str | None = None
    blocks: list[TextBlock | QuoteBlock] = Field(min_length=1)

    @model_validator(mode="after")
    def non_blank_task_id(self) -> ChannelOutput:
        if self.task_id is not None and not self.task_id.strip():
            raise ValueError("非空 task_id 必须包含有效字符")
        return self

    def wire(self) -> dict[str, Any]:
        data = self.model_dump(mode="json", by_alias=True, exclude_none=True)
        data["task_id"] = self.task_id
        return data

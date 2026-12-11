"""Agent card objects for ``/.well-known/agent-card.json``."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.a2a.models.tasks import wire_dump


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

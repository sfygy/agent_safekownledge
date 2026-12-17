"""Validate the internal worker payload before a task is stored."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import ValidationError

from app.a2a.constants import WORKER_INPUT_SCHEMA
from app.agent_invoke import StepInput


class WorkerInputError(ValueError):
    """The worker payload cannot be executed."""


class ChannelFileNotSupported(WorkerInputError):
    """The knowledge-base endpoint has no attachment consumer."""


def validate_worker_input(data: Mapping[str, Any]) -> tuple[str | None, dict[str, Any]]:
    """Validate the internal inputs before storing a task."""

    _step, trace_id, actor = _validated_input(data)
    return trace_id, actor


def _validated_input(data: Any) -> tuple[StepInput, str | None, dict[str, Any]]:
    if not isinstance(data, Mapping):
        raise WorkerInputError("data 必须是对象")
    if "card_reply" in data:
        raise WorkerInputError("card_reply 不能发给本智能体")
    if data.get("schema") != WORKER_INPUT_SCHEMA:
        raise WorkerInputError(f"schema 必须是 {WORKER_INPUT_SCHEMA}")
    trace_id = data.get("trace_id")
    if trace_id is not None and not isinstance(trace_id, str):
        raise WorkerInputError("trace_id 必须是字符串")
    if not isinstance(data.get("contract"), dict):
        raise WorkerInputError("contract 必须是对象")
    actor = _actor(data.get("actor"))
    raw_step = data.get("step_input")
    if not isinstance(raw_step, dict):
        raise WorkerInputError("step_input 必须是对象")
    if "card_reply" in raw_step:
        raise WorkerInputError("card_reply 不能发给本智能体")
    try:
        step = StepInput.model_validate(raw_step)
    except ValidationError as exc:
        raise WorkerInputError("step_input 不符合安全经验知识问答契约") from exc
    return step, trace_id, actor


def _actor(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise WorkerInputError("actor 必须是对象")
    user_id = value.get("user_id")
    if not isinstance(user_id, str) or user_id == "":
        raise WorkerInputError("actor.user_id 必须是非空字符串")
    actor = {"user_id": user_id}
    for key in ("role", "org"):
        if key in value:
            actor[key] = value[key]
    return actor

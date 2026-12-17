"""Shared contract vocabulary: schema ids, enums, and the model base."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict

TASK_PLAN_SCHEMA = "lng.local.task_plan/v1"
EXECUTION_FACT_SCHEMA = "lng.local.execution_fact/v1"


class PlanSource(StrEnum):
    """The source of a plan that was accepted by the validator."""

    LLM = "llm"
    RULE_FALLBACK = "rule_fallback"


class StepType(StrEnum):
    KNOWLEDGE = "knowledge"
    CONTROL = "control"


class StepState(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    SKIPPED = "skipped"


class ExecutionFactStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    SKIPPED = "skipped"


class _ContractModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        populate_by_name=True,
        serialize_by_alias=True,
        str_strip_whitespace=True,
        validate_assignment=True,
    )

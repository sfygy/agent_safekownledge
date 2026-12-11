"""The ``lng.local.task_plan/v1`` contract: constraints, steps, and the plan."""

from __future__ import annotations

from typing import Any, Mapping

from pydantic import Field, model_validator

from app.l2.models.contracts import (
    TASK_PLAN_SCHEMA,
    PlanSource,
    StepState,
    StepType,
    _ContractModel,
)
from app.l2.models.redaction import _redact_text


class PlanConstraints(_ContractModel):
    """Bounds and immutable execution requirements for one task plan."""

    required_paths: list[str] = Field(
        default_factory=lambda: ["relation", "vector"],
        max_length=3,
    )
    max_citations: int = Field(default=5, ge=1, le=100)
    replan_budget: int = Field(default=1, ge=0, le=10)
    replan_count: int = Field(default=0, ge=0, le=10)
    max_steps_per_demand: int = Field(default=8, ge=1, le=100)
    max_steps_per_task: int = Field(default=16, ge=1, le=200)
    retrieve_parallelism: int = Field(default=2, ge=1, le=16)
    planner_attempts: int = Field(default=1, ge=1, le=3)


class PlanStep(_ContractModel):
    """One planner action or one internal control action."""

    step_id: str = Field(min_length=1, max_length=128)
    demand_index: int | None = Field(default=None, ge=0)
    step_type: StepType
    action: str = Field(min_length=1, max_length=64)
    path: str | None = Field(default=None, max_length=32)
    query: str = Field(default="", max_length=4000)
    depends_on: list[str] = Field(default_factory=list, max_length=32)
    parallel_group: str | None = Field(default=None, max_length=128)
    required: bool = True
    state: StepState = StepState.PENDING
    evidence_mode: str | None = Field(default=None, max_length=32)

    @model_validator(mode="before")
    @classmethod
    def accept_legacy_id_key(cls, value: Any) -> Any:
        """Accept the L1 display key while emitting the L2 ``step_id`` key."""

        if not isinstance(value, Mapping):
            return value
        if "step_id" in value or "id" not in value:
            return value
        normalized = dict(value)
        normalized["step_id"] = normalized.pop("id")
        return normalized

    @property
    def id(self) -> str:
        """L1-compatible read-only spelling for a step identifier."""

        return self.step_id

    @model_validator(mode="after")
    def redact_query(self) -> "PlanStep":
        object.__setattr__(self, "query", _redact_text(self.query))
        return self


class TaskPlan(_ContractModel):
    """The ``lng.local.task_plan/v1`` contract."""

    schema_: str = Field(default=TASK_PLAN_SCHEMA, alias="schema")
    plan_id: str = Field(min_length=1, max_length=128)
    plan_source: PlanSource = PlanSource.LLM
    goal: str = Field(min_length=1, max_length=4000)
    route: str = Field(default="knowledge", min_length=1, max_length=32)
    question_type: str | None = Field(default=None, max_length=64)
    steps: list[PlanStep] = Field(max_length=200)
    constraints: PlanConstraints
    fallback_reason: str | None = Field(default=None, max_length=64)

    @model_validator(mode="before")
    @classmethod
    def normalize_wire_keys(cls, value: Any) -> Any:
        if not isinstance(value, Mapping):
            return value
        normalized = dict(value)
        if "plan_id" not in normalized and "planId" in normalized:
            normalized["plan_id"] = normalized.pop("planId")
        if "plan_source" not in normalized and "planSource" in normalized:
            normalized["plan_source"] = normalized.pop("planSource")
        return normalized

    @property
    def is_fallback(self) -> bool:
        return self.plan_source is PlanSource.RULE_FALLBACK

    @property
    def schema(self) -> str:
        return self.schema_

    def wire(self) -> dict[str, Any]:
        """Return the stable JSON object used by local plan Artifacts."""

        from app.l2.models.payloads import task_plan_payload

        return task_plan_payload(self)

    @classmethod
    def from_json(cls, value: str) -> "TaskPlan":
        return cls.model_validate_json(value)

    @model_validator(mode="after")
    def redact_goal(self) -> "TaskPlan":
        object.__setattr__(self, "goal", _redact_text(self.goal))
        return self

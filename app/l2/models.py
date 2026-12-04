"""Versioned L2 planning and execution contracts.

These models describe data exchanged between a planner, the deterministic
validator, and the future executor. They deliberately contain no database
credentials, connection strings, or arbitrary tool configuration.
"""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Any, Mapping

from pydantic import BaseModel, ConfigDict, Field, model_validator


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

        return task_plan_payload(self)

    @classmethod
    def from_json(cls, value: str) -> "TaskPlan":
        return cls.model_validate_json(value)

    @model_validator(mode="after")
    def redact_goal(self) -> "TaskPlan":
        object.__setattr__(self, "goal", _redact_text(self.goal))
        return self


class ExecutionFact(_ContractModel):
    """A redacted, replayable fact about one executed plan step."""

    schema_: str = Field(default=EXECUTION_FACT_SCHEMA, alias="schema")
    step_id: str = Field(min_length=1, max_length=128)
    demand_index: int | None = Field(default=None, ge=0)
    path: str | None = Field(default=None, max_length=32)
    status: ExecutionFactStatus
    leaf_ids: list[str] = Field(default_factory=list, max_length=200)
    error_code: str | None = Field(default=None, max_length=128)
    elapsed_ms: float = Field(default=0, ge=0)
    completed_reason: str | None = Field(default=None, max_length=256)
    query: str = Field(default="", max_length=4000)

    @model_validator(mode="before")
    @classmethod
    def normalize_fact_keys(cls, value: Any) -> Any:
        if not isinstance(value, Mapping):
            return value
        normalized = dict(value)
        if "step_id" not in normalized and "stepId" in normalized:
            normalized["step_id"] = normalized.pop("stepId")
        if "leaf_ids" not in normalized and "hit_leaf_ids" in normalized:
            normalized["leaf_ids"] = normalized.pop("hit_leaf_ids")
        return normalized

    @property
    def hit_leaf_ids(self) -> list[str]:
        """Name used by execution observers and diagnostics."""

        return list(self.leaf_ids)

    @property
    def schema(self) -> str:
        return self.schema_

    @model_validator(mode="after")
    def redact_query(self) -> "ExecutionFact":
        if self.path is not None and self.path not in {"ontology", "relation", "vector"}:
            raise ValueError("path 必须是 ontology、relation 或 vector")
        object.__setattr__(self, "query", _redact_text(self.query))
        return self


_SENSITIVE_KEY = re.compile(
    r"(?:authorization|bearer|password|passwd|secret|api[_-]?key|access[_-]?token|credential|connection[_-]?string|dsn)",
    re.IGNORECASE,
)
_SENSITIVE_TEXT = re.compile(
    r"(?i)\b(?:bearer|authorization|password|passwd|api[_-]?key|access[_-]?token)\s*[:=]\s*[^\s,;]+"
)


def _redact_text(value: str) -> str:
    return _SENSITIVE_TEXT.sub("[REDACTED]", value)


def redact_sensitive(value: Any) -> Any:
    """Remove secret-bearing mapping keys and redact inline credential text."""

    if isinstance(value, Mapping):
        return {
            str(key): redact_sensitive(item)
            for key, item in value.items()
            if not _SENSITIVE_KEY.search(str(key))
        }
    if isinstance(value, list):
        return [redact_sensitive(item) for item in value]
    if isinstance(value, tuple):
        return [redact_sensitive(item) for item in value]
    if isinstance(value, str):
        return _redact_text(value)
    return value


def task_plan_payload(plan: TaskPlan) -> dict[str, Any]:
    """Serialize a validated plan as a local intermediate Artifact payload."""

    raw = plan.model_dump(mode="json", by_alias=True, exclude_none=True)
    raw["kind"] = "task_plan"
    return redact_sensitive(raw)


def task_plan_artifact_payload(
    plan: TaskPlan,
    *,
    milestone: str = "自主规划已生成",
    percent: int = 0,
) -> dict[str, Any]:
    """Wrap a plan in the existing Worker output envelope.

    ``task_path`` is already an accepted intermediate Worker status in the
    A2A state machine. This helper therefore adds observability without
    introducing a new TaskState or a second event store.
    """

    bounded = max(0, min(int(percent), 99))
    return {
        "schema": "lng.station.worker.output/v1",
        "status": "task_path",
        "output": task_plan_payload(plan),
        "progress": {
            "link": "plan",
            "milestone": milestone,
            "percent": bounded,
        },
        "speech": "",
        "options": [],
        "delegate_to": None,
    }


# Short aliases keep the contract helper discoverable for artifact publishers.
plan_artifact_payload = task_plan_artifact_payload

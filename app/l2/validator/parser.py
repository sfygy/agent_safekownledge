"""Plan parsing: raw planner output to a validated ``TaskPlan``."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from pydantic import ValidationError

from app.l2.models import TaskPlan
from app.l2.validator.contracts import (
    DEFAULT_MAX_CITATIONS,
    DEFAULT_MAX_STEPS_PER_DEMAND,
    DEFAULT_MAX_STEPS_PER_TASK,
    DEFAULT_PLANNER_ATTEMPTS,
    DEFAULT_REPLAN_BUDGET,
    DEFAULT_RETRIEVE_PARALLELISM,
    PlanValidationError,
    ValidationIssue,
)
from app.l2.validator.semantic_checks import _validate_semantics
from app.question_pipeline import QuestionPlan


def parse_task_plan(
    raw: TaskPlan | Mapping[str, Any] | str,
    *,
    question_plan: QuestionPlan | None = None,
    demand_count: int | None = None,
    max_steps_per_demand: int = DEFAULT_MAX_STEPS_PER_DEMAND,
    max_steps_per_task: int = DEFAULT_MAX_STEPS_PER_TASK,
    max_citations: int = DEFAULT_MAX_CITATIONS,
    replan_budget: int = DEFAULT_REPLAN_BUDGET,
    retrieve_parallelism: int = DEFAULT_RETRIEVE_PARALLELISM,
    planner_attempts: int = DEFAULT_PLANNER_ATTEMPTS,
    partial: bool = False,
) -> TaskPlan:
    """Parse JSON or a mapping and apply all semantic checks.

    Worker envelopes are accepted for convenience. When ``output`` is an
    object it is treated as the plan body. The returned model is the only
    object an executor should accept.
    """

    raw_value: Any = raw
    if isinstance(raw, str):
        try:
            raw_value = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise PlanValidationError("invalid_json", "计划不是有效 JSON") from exc
    if isinstance(raw_value, Mapping) and isinstance(raw_value.get("output"), Mapping):
        raw_value = raw_value["output"]
    if isinstance(raw_value, Mapping):
        raw_value = _unwrap_task_plan_payload(raw_value)
        if "schema" not in raw_value:
            raise PlanValidationError("schema_missing", "计划必须包含 schema")
    try:
        plan = raw_value if isinstance(raw_value, TaskPlan) else TaskPlan.model_validate(raw_value)
    except ValidationError as exc:
        issues = tuple(
            ValidationIssue("schema_invalid", _format_validation_error(error))
            for error in exc.errors()
        )
        raise PlanValidationError("schema_invalid", "计划结构不符合 task_plan/v1", issues=issues) from exc
    return validate_plan(
        plan,
        question_plan=question_plan,
        demand_count=demand_count,
        max_steps_per_demand=max_steps_per_demand,
        max_steps_per_task=max_steps_per_task,
        max_citations=max_citations,
        replan_budget=replan_budget,
        retrieve_parallelism=retrieve_parallelism,
        planner_attempts=planner_attempts,
        partial=partial,
    )


def validate_plan(
    plan: TaskPlan | Mapping[str, Any] | str,
    *,
    question_plan: QuestionPlan | None = None,
    demand_count: int | None = None,
    max_steps_per_demand: int = DEFAULT_MAX_STEPS_PER_DEMAND,
    max_steps_per_task: int = DEFAULT_MAX_STEPS_PER_TASK,
    max_citations: int = DEFAULT_MAX_CITATIONS,
    replan_budget: int = DEFAULT_REPLAN_BUDGET,
    retrieve_parallelism: int = DEFAULT_RETRIEVE_PARALLELISM,
    planner_attempts: int = DEFAULT_PLANNER_ATTEMPTS,
    partial: bool = False,
) -> TaskPlan:
    """Return a plan only when it is safe for the executor."""

    if not isinstance(plan, TaskPlan):
        return parse_task_plan(
            plan,
            question_plan=question_plan,
            demand_count=demand_count,
            max_steps_per_demand=max_steps_per_demand,
            max_steps_per_task=max_steps_per_task,
            max_citations=max_citations,
            replan_budget=replan_budget,
            retrieve_parallelism=retrieve_parallelism,
            planner_attempts=planner_attempts,
            partial=partial,
        )
    issues = _validate_semantics(
        plan,
        question_plan=question_plan,
        demand_count=demand_count,
        max_steps_per_demand=max_steps_per_demand,
        max_steps_per_task=max_steps_per_task,
        max_citations=max_citations,
        replan_budget=replan_budget,
        retrieve_parallelism=retrieve_parallelism,
        planner_attempts=planner_attempts,
        partial=partial,
    )
    if issues:
        raise PlanValidationError(
            issues[0].code,
            issues[0].message,
            issues=issues,
        )
    return plan


def _unwrap_task_plan_payload(raw: Mapping[str, Any]) -> dict[str, Any]:
    value = dict(raw)
    if value.get("kind") == "task_plan":
        value.pop("kind", None)
    return value


def _format_validation_error(error: Mapping[str, Any]) -> str:
    location = ".".join(str(item) for item in error.get("loc", ()))
    message = str(error.get("msg", "字段无效"))
    return f"{location}: {message}" if location else message

"""Caller-facing decisions on an untrusted plan, without raising."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.l2.models import TaskPlan
from app.l2.validator.contracts import (
    DEFAULT_MAX_CITATIONS,
    DEFAULT_MAX_STEPS_PER_DEMAND,
    DEFAULT_MAX_STEPS_PER_TASK,
    DEFAULT_PLANNER_ATTEMPTS,
    DEFAULT_REPLAN_BUDGET,
    DEFAULT_RETRIEVE_PARALLELISM,
    PlanCheck,
    PlanValidationError,
    ValidationIssue,
)
from app.l2.validator.fallback_plan import build_rule_fallback_plan
from app.l2.validator.parser import validate_plan
from app.question_pipeline import QuestionPlan


def check_plan(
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
) -> PlanCheck:
    """Inspect a plan without raising, for diagnostics and plan metrics."""

    try:
        parsed = validate_plan(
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
    except PlanValidationError as exc:
        return PlanCheck(False, None, exc.issues)
    return PlanCheck(True, parsed, ())


def validate_or_fallback(
    raw: TaskPlan | Mapping[str, Any] | str,
    question_plan: QuestionPlan,
    *,
    plan_id: str = "rule-fallback",
    fallback_reason: str = "plan_validation_failed",
    goal: str = "",
    max_steps_per_demand: int = DEFAULT_MAX_STEPS_PER_DEMAND,
    max_steps_per_task: int = DEFAULT_MAX_STEPS_PER_TASK,
    max_citations: int = DEFAULT_MAX_CITATIONS,
    replan_budget: int = DEFAULT_REPLAN_BUDGET,
    retrieve_parallelism: int = DEFAULT_RETRIEVE_PARALLELISM,
    planner_attempts: int = DEFAULT_PLANNER_ATTEMPTS,
    partial: bool = False,
) -> tuple[TaskPlan, tuple[ValidationIssue, ...]]:
    """Return a validated planner result or a validated L1 rule plan."""

    check = check_plan(
        raw,
        question_plan=question_plan,
        max_steps_per_demand=max_steps_per_demand,
        max_steps_per_task=max_steps_per_task,
        max_citations=max_citations,
        replan_budget=replan_budget,
        retrieve_parallelism=retrieve_parallelism,
        planner_attempts=planner_attempts,
        partial=partial,
    )
    if check.valid and check.plan is not None:
        return check.plan, ()
    fallback = build_rule_fallback_plan(
        question_plan,
        plan_id=plan_id,
        fallback_reason=fallback_reason,
        goal=goal,
        max_steps_per_demand=max_steps_per_demand,
        max_steps_per_task=max_steps_per_task,
        replan_budget=replan_budget,
        retrieve_parallelism=retrieve_parallelism,
        planner_attempts=planner_attempts,
    )
    validate_plan(
        fallback,
        question_plan=question_plan,
        max_steps_per_demand=max_steps_per_demand,
        max_steps_per_task=max_steps_per_task,
        max_citations=max_citations,
        replan_budget=replan_budget,
        retrieve_parallelism=retrieve_parallelism,
        planner_attempts=planner_attempts,
    )
    return fallback, check.errors

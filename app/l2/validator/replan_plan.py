"""Deterministic supplement plan for the paths still missing after one run."""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from app.l2.models import PlanConstraints, PlanSource, PlanStep, TaskPlan
from app.l2.validator.contracts import (
    DEFAULT_MAX_STEPS_PER_DEMAND,
    DEFAULT_MAX_STEPS_PER_TASK,
    DEFAULT_PLANNER_ATTEMPTS,
    DEFAULT_REPLAN_BUDGET,
    DEFAULT_RETRIEVE_PARALLELISM,
    PlanValidationError,
)
from app.l2.validator.parser import validate_plan
from app.l2.validator.plan_steps import _bounded_text, _demand_retrieval_steps, _fallback_goal
from app.l2.validator.semantic_checks import _paths_for_demand
from app.question_pipeline import QuestionPlan


def build_rule_replan_plan(
    question_plan: QuestionPlan,
    *,
    missing_paths: Mapping[int, Iterable[str]] | None = None,
    plan_id: str = "rule-replan",
    fallback_reason: str = "replan_failed",
    goal: str = "",
    max_steps_per_demand: int = DEFAULT_MAX_STEPS_PER_DEMAND,
    max_steps_per_task: int = DEFAULT_MAX_STEPS_PER_TASK,
    replan_budget: int = DEFAULT_REPLAN_BUDGET,
    retrieve_parallelism: int = DEFAULT_RETRIEVE_PARALLELISM,
    planner_attempts: int = DEFAULT_PLANNER_ATTEMPTS,
) -> TaskPlan:
    """Build a bounded supplement containing only the remaining paths.

    ``missing_paths`` is normally produced by ``EvidenceObserver``.  Keeping
    it explicit makes completed paths and duplicate queries impossible to
    reintroduce through the deterministic fallback.
    """

    if question_plan.route != "knowledge" or not question_plan.demands:
        raise PlanValidationError("replan_route_invalid", "再规划只支持至少一个 Demand 的 knowledge 任务")
    if max_steps_per_demand < 1 or max_steps_per_task < 1:
        raise PlanValidationError("fallback_budget_exceeded", "再规划步骤预算必须为正数")

    requested: dict[int, tuple[str, ...]] = {}
    required_paths: list[str] = []
    minimum_steps = 0
    for demand_index, demand in enumerate(question_plan.demands):
        expected = set(_paths_for_demand(demand.paths) if demand.paths is not None else ())
        if missing_paths is None:
            selected = expected
        else:
            raw = missing_paths.get(demand_index, ())
            selected = {str(path) for path in raw if str(path) in expected}
        ordered = tuple(path for path in ("ontology", "relation", "vector") if path in selected)
        if len(ordered) > max_steps_per_demand:
            raise PlanValidationError(
                "fallback_budget_exceeded",
                f"Demand {demand_index} 的再规划路径超过步骤预算",
            )
        requested[demand_index] = ordered
        minimum_steps += len(ordered)
        for path in ordered:
            if path not in required_paths:
                required_paths.append(path)
    if minimum_steps < 1:
        raise PlanValidationError("replan_empty", "没有可补充的证据路径")
    if minimum_steps > max_steps_per_task:
        raise PlanValidationError("fallback_budget_exceeded", "再规划路径超过任务步骤预算")

    # Verification is part of the ontology branch.  It is added only when the
    # supplement still has room, so a tight budget never rejects the plan.
    verify_indexes = [
        index
        for index, paths in requested.items()
        if "ontology" in paths and len(paths) + 1 <= max_steps_per_demand
    ]
    verify_count = min(len(verify_indexes), max_steps_per_task - minimum_steps)
    verify_indexes = verify_indexes[:verify_count]

    steps: list[PlanStep] = []
    for demand_index, demand in enumerate(question_plan.demands):
        paths = requested[demand_index]
        if not paths:
            continue
        steps.extend(
            _demand_retrieval_steps(
                demand_index,
                demand,
                paths,
                id_prefix=f"{plan_id}-d{demand_index}",
                parallel_group="replan-retrieve",
                with_verify=demand_index in verify_indexes,
            )
        )

    if not steps:
        raise PlanValidationError("replan_empty", "没有可补充的证据步骤")
    question_type = question_plan.demands[0].question_type if len(question_plan.demands) == 1 else None
    plan = TaskPlan(
        plan_id=plan_id,
        plan_source=PlanSource.RULE_FALLBACK,
        goal=_bounded_text(goal or _fallback_goal(question_plan)),
        route="knowledge",
        question_type=question_type,
        steps=steps,
        constraints=PlanConstraints(
            required_paths=required_paths,
            replan_budget=replan_budget,
            replan_count=1,
            max_steps_per_demand=max_steps_per_demand,
            max_steps_per_task=max_steps_per_task,
            retrieve_parallelism=retrieve_parallelism,
            planner_attempts=planner_attempts,
        ),
        fallback_reason=fallback_reason,
    )
    return validate_plan(
        plan,
        question_plan=question_plan,
        max_steps_per_demand=max_steps_per_demand,
        max_steps_per_task=max_steps_per_task,
        replan_budget=replan_budget,
        retrieve_parallelism=retrieve_parallelism,
        planner_attempts=planner_attempts,
        partial=True,
    )

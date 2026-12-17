"""Deterministic L1-shaped plan used when the planner output is unusable."""

from __future__ import annotations

from app.l2.models import PlanConstraints, PlanSource, PlanStep, StepType, TaskPlan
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
from app.question_pipeline import Demand, QuestionPlan


def build_rule_fallback_plan(
    question_plan: QuestionPlan,
    *,
    plan_id: str = "rule-fallback",
    fallback_reason: str = "planner_unavailable",
    goal: str = "",
    max_steps_per_demand: int = DEFAULT_MAX_STEPS_PER_DEMAND,
    max_steps_per_task: int = DEFAULT_MAX_STEPS_PER_TASK,
    replan_budget: int = DEFAULT_REPLAN_BUDGET,
    retrieve_parallelism: int = DEFAULT_RETRIEVE_PARALLELISM,
    planner_attempts: int = DEFAULT_PLANNER_ATTEMPTS,
) -> TaskPlan:
    """Build a deterministic plan from the already-read L1 QuestionPlan."""

    if question_plan.route != "knowledge":
        return TaskPlan(
            plan_id=plan_id,
            plan_source=PlanSource.RULE_FALLBACK,
            goal=_bounded_text(goal or question_plan.route),
            route=question_plan.route,
            steps=[],
            constraints=PlanConstraints(
                required_paths=[],
                max_steps_per_demand=max_steps_per_demand,
                max_steps_per_task=max_steps_per_task,
                replan_budget=replan_budget,
                retrieve_parallelism=retrieve_parallelism,
                planner_attempts=planner_attempts,
            ),
            fallback_reason=fallback_reason,
        )

    if not question_plan.demands:
        raise PlanValidationError("demand_missing", "knowledge 回退计划至少需要一个 Demand")
    if max_steps_per_demand < 1 or max_steps_per_task < 1:
        raise PlanValidationError("fallback_budget_exceeded", "回退计划步骤预算必须为正数")

    required_paths: list[str] = []
    demand_paths: list[tuple[int, Demand, tuple[str, ...]]] = []
    for demand_index, demand in enumerate(question_plan.demands):
        decision = demand.paths
        paths = _paths_for_demand(decision) if decision is not None else ()
        if len(paths) > max_steps_per_demand:
            raise PlanValidationError(
                "fallback_budget_exceeded",
                f"Demand {demand_index} 的必跑路径超过回退步骤预算",
            )
        demand_paths.append((demand_index, demand, paths))
        for path in paths:
            if path not in required_paths:
                required_paths.append(path)

    mandatory_retrieval_count = sum(len(paths) for _index, _demand, paths in demand_paths)
    if mandatory_retrieval_count + 1 > max_steps_per_task:
        raise PlanValidationError(
            "fallback_budget_exceeded",
            "回退计划的必跑路径和答案步骤超过任务步骤预算",
        )
    ontology_demand_count = sum("ontology" in paths for _index, _demand, paths in demand_paths)
    include_verify = (
        ontology_demand_count > 0
        and all(
            "ontology" not in paths or len(paths) + 1 <= max_steps_per_demand
            for _index, _demand, paths in demand_paths
        )
        and mandatory_retrieval_count + ontology_demand_count + 1 <= max_steps_per_task
    )
    retrieval_count = mandatory_retrieval_count + (ontology_demand_count if include_verify else 0)
    include_merge = retrieval_count + 2 <= max_steps_per_task

    steps: list[PlanStep] = []
    for demand_index, demand, paths in demand_paths:
        steps.extend(
            _demand_retrieval_steps(
                demand_index,
                demand,
                paths,
                id_prefix=f"d{demand_index}",
                parallel_group="retrieve",
                with_verify=include_verify,
            )
        )

    dependencies = [step.step_id for step in steps]
    answer_dependencies = dependencies
    if include_merge:
        steps.append(
            PlanStep(
                step_id="merge",
                demand_index=None,
                step_type=StepType.CONTROL,
                action="merge_evidence",
                path=None,
                depends_on=dependencies,
            )
        )
        answer_dependencies = ["merge"]
    steps.append(
        PlanStep(
            step_id="answer",
            demand_index=None,
            step_type=StepType.CONTROL,
            action="generate_answer",
            path=None,
            depends_on=answer_dependencies,
        )
    )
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
            max_steps_per_demand=max_steps_per_demand,
            max_steps_per_task=max_steps_per_task,
            replan_budget=replan_budget,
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
    )


# Name used by callers that treat the L1 plan as a provider.
build_l1_fallback_plan = build_rule_fallback_plan

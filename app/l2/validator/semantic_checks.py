"""Plan-level checks: budgets, required paths, and the semantic issue list."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from app.l2.models import TASK_PLAN_SCHEMA, PlanConstraints, PlanSource, PlanStep, StepType, TaskPlan
from app.l2.validator.contracts import ALLOWED_PATHS, ValidationIssue
from app.l2.validator.structure_checks import (
    _validate_demands,
    _validate_dependencies,
    _validate_queries,
    _validate_step_types,
)
from app.question_pipeline import QuestionPlan


def _validate_semantics(
    plan: TaskPlan,
    *,
    question_plan: QuestionPlan | None,
    demand_count: int | None,
    max_steps_per_demand: int,
    max_steps_per_task: int,
    max_citations: int,
    replan_budget: int,
    retrieve_parallelism: int,
    planner_attempts: int,
    partial: bool,
) -> tuple[ValidationIssue, ...]:
    issues: list[ValidationIssue] = []
    if plan.schema != TASK_PLAN_SCHEMA:
        issues.append(ValidationIssue("schema_invalid", "schema 必须是 lng.local.task_plan/v1"))
    if plan.route != "knowledge":
        issues.append(ValidationIssue("unsupported_route", "L2 计划只处理 knowledge 路由"))
    if max_steps_per_demand < 1 or max_steps_per_task < 1:
        issues.append(ValidationIssue("invalid_budget", "步骤预算必须为正数"))
    if plan.constraints.max_steps_per_demand > max_steps_per_demand:
        issues.append(ValidationIssue("budget_override", "计划不能提高单 Demand 步骤预算"))
    if plan.constraints.max_steps_per_task > max_steps_per_task:
        issues.append(ValidationIssue("budget_override", "计划不能提高任务步骤预算"))
    if plan.constraints.replan_budget > replan_budget:
        issues.append(ValidationIssue("budget_override", "计划不能提高再规划预算"))
    if plan.constraints.retrieve_parallelism > retrieve_parallelism:
        issues.append(ValidationIssue("budget_override", "计划不能提高检索并行度"))
    if plan.constraints.planner_attempts > planner_attempts:
        issues.append(ValidationIssue("budget_override", "计划不能提高 Planner 重试次数"))
    if plan.constraints.replan_count > plan.constraints.replan_budget:
        issues.append(ValidationIssue("replan_budget_exceeded", "replan_count 已超过 replan_budget"))
    if plan.constraints.max_citations > max_citations:
        issues.append(ValidationIssue("citation_budget_exceeded", "引用上限不能超过现有 MAX_CITATIONS"))
    if plan.plan_source is PlanSource.RULE_FALLBACK and not plan.fallback_reason:
        issues.append(ValidationIssue("fallback_reason_missing", "rule_fallback 计划必须说明 fallback_reason"))
    if plan.plan_source is PlanSource.LLM and plan.fallback_reason:
        issues.append(ValidationIssue("unexpected_fallback_reason", "llm 计划不能携带 fallback_reason"))

    expected_demand_count = demand_count
    if question_plan is not None:
        if question_plan.route != "knowledge":
            issues.append(ValidationIssue("route_mismatch", "QuestionPlan 不是 knowledge 路由"))
        expected_demand_count = len(question_plan.demands)
    if expected_demand_count is not None and expected_demand_count < 1:
        issues.append(ValidationIssue("demand_missing", "knowledge 计划至少需要一个 Demand"))

    ids: set[str] = set()
    for step in plan.steps:
        if step.step_id in ids:
            issues.append(ValidationIssue("duplicate_step_id", f"step_id 重复: {step.step_id}", step.step_id))
        ids.add(step.step_id)

    _validate_step_types(plan.steps, issues)
    _validate_dependencies(plan.steps, ids, issues)
    _validate_queries(plan.steps, issues)
    _validate_demands(plan.steps, expected_demand_count, issues)
    _validate_question_type(plan, question_plan, issues)
    _validate_budgets(plan.steps, plan.constraints, max_steps_per_demand, max_steps_per_task, issues)
    _validate_required_paths(plan, question_plan, issues, partial=partial)
    return tuple(issues)


def _validate_question_type(
    plan: TaskPlan,
    question_plan: QuestionPlan | None,
    issues: list[ValidationIssue],
) -> None:
    if question_plan is None or plan.question_type is None:
        return
    allowed = {demand.question_type for demand in question_plan.demands}
    if plan.question_type not in allowed:
        issues.append(ValidationIssue("question_type_override", "计划不能覆盖 QuestionPlan 的问题类型"))


def _validate_budgets(
    steps: Sequence[PlanStep],
    constraints: PlanConstraints,
    max_steps_per_demand: int,
    max_steps_per_task: int,
    issues: list[ValidationIssue],
) -> None:
    if len(steps) > max_steps_per_task or len(steps) > constraints.max_steps_per_task:
        issues.append(ValidationIssue("step_budget_exceeded", "计划超过任务步骤预算"))
    per_demand: dict[int, int] = {}
    for step in steps:
        if step.demand_index is None:
            continue
        per_demand[step.demand_index] = per_demand.get(step.demand_index, 0) + 1
    for index, count in per_demand.items():
        if count > max_steps_per_demand or count > constraints.max_steps_per_demand:
            issues.append(ValidationIssue("step_budget_exceeded", f"Demand {index} 超过步骤预算"))


def _validate_required_paths(
    plan: TaskPlan,
    question_plan: QuestionPlan | None,
    issues: list[ValidationIssue],
    *,
    partial: bool,
) -> None:
    knowledge_paths = {step.path for step in plan.steps if step.step_type is StepType.KNOWLEDGE}
    if not plan.constraints.required_paths:
        summary_paths: set[str] = set()
    else:
        summary_paths = set(plan.constraints.required_paths)
        if len(plan.constraints.required_paths) != len(summary_paths):
            issues.append(ValidationIssue("duplicate_required_path", "required_paths 不能重复"))
        invalid = summary_paths - ALLOWED_PATHS
        if invalid:
            issues.append(ValidationIssue("path_not_allowed", f"required_paths 包含非法路径: {sorted(invalid)}"))
    expected: dict[int, set[str]] = {}
    if question_plan is None:
        if summary_paths and not summary_paths.issubset(knowledge_paths):
            missing = sorted(summary_paths - knowledge_paths)
            issues.append(ValidationIssue("required_path_missing", f"计划缺少必跑路径: {missing}"))
        return
    for index, demand in enumerate(question_plan.demands):
        if demand.paths is None:
            continue
        expected[index] = set(_paths_for_demand(demand.paths))
        actual = {
            step.path
            for step in plan.steps
            if step.step_type is StepType.KNOWLEDGE
            and step.demand_index == index
            and step.action != "verify_and_fetch"
        }
        missing = expected[index] - actual
        if missing and not partial:
            issues.append(ValidationIssue("required_path_missing", f"Demand {index} 缺少必跑路径: {sorted(missing)}"))
        unauthorized = actual - expected[index]
        if unauthorized:
            issues.append(ValidationIssue("path_not_allowed", f"Demand {index} 出现未授权路径: {sorted(unauthorized)}"))
        for step in plan.steps:
            if step.demand_index == index and step.action == "verify_and_fetch" and not demand.paths.path1:
                issues.append(ValidationIssue("path_not_allowed", "path1 未启用时不能执行 verify_and_fetch", step.step_id))
        if demand.paths.path3_mode and demand.paths.path3_mode not in {"recall_only", "required", "optional"}:
            issues.append(ValidationIssue("evidence_mode_invalid", "path3_mode 不合法"))
        for step in plan.steps:
            if step.demand_index == index and step.path == "vector" and step.evidence_mode:
                if step.evidence_mode != demand.paths.path3_mode:
                    issues.append(ValidationIssue("evidence_mode_override", "计划不能覆盖向量证据规则", step.step_id))


def _paths_for_demand(decision: Any) -> tuple[str, ...]:
    paths: list[str] = []
    if decision.path1:
        paths.append("ontology")
    if decision.path2:
        paths.append("relation")
    if decision.path3:
        paths.append("vector")
    return tuple(paths)

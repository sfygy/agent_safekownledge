"""Deterministic validation for L2 plans.

The validator is the trust boundary between planner output and execution. It
does not infer a question type, call an LLM, or access a retrieval backend.
When a ``QuestionPlan`` is supplied, its path decisions are authoritative.
The ``constraints.required_paths`` field remains a display summary for a
single plan and cannot loosen those decisions.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from app.l2.models import (
    TASK_PLAN_SCHEMA,
    PlanConstraints,
    PlanSource,
    PlanStep,
    StepType,
    TaskPlan,
)
from app.question_pipeline import Demand, QuestionPlan


ALLOWED_PATHS = frozenset({"ontology", "relation", "vector"})

# Every action is mapped to one existing code boundary. ``None`` denotes an
# orchestration action that has no knowledge path of its own.
ACTION_PATHS: dict[str, str | None] = {
    "align_and_traverse": "ontology",
    "search_keywords": "relation",
    "search_vectors": "vector",
    "verify_and_fetch": "relation",
    "merge_evidence": None,
    "generate_answer": None,
}

KNOWLEDGE_ACTIONS = frozenset(
    action for action, path in ACTION_PATHS.items() if path is not None
)
CONTROL_ACTIONS = frozenset(
    action for action, path in ACTION_PATHS.items() if path is None
)
DEFAULT_MAX_STEPS_PER_DEMAND = 8
DEFAULT_MAX_STEPS_PER_TASK = 16
DEFAULT_MAX_CITATIONS = 5
DEFAULT_REPLAN_BUDGET = 1
DEFAULT_RETRIEVE_PARALLELISM = 2
DEFAULT_PLANNER_ATTEMPTS = 1

_FORBIDDEN_QUERY = re.compile(
    r"(?i)(?:\bselect\b|\binsert\b|\bupdate\b|\bdelete\b|\bdrop\b|\btruncate\b|\bmerge\b|\bcypher\b|\bgremlin\b|\btool_call\b|\bdelegate_to\b|https?://)"
)
_EVIDENCE_MODES = frozenset({"recall_only", "required", "optional"})


@dataclass(frozen=True)
class ValidationIssue:
    code: str
    message: str
    step_id: str | None = None


@dataclass(frozen=True)
class PlanCheck:
    valid: bool
    plan: TaskPlan | None
    errors: tuple[ValidationIssue, ...] = ()

    @property
    def issues(self) -> tuple[ValidationIssue, ...]:
        return self.errors


class PlanValidationError(ValueError):
    """A planner output cannot be sent to an executor."""

    def __init__(self, code: str, message: str, *, issues: Iterable[ValidationIssue] = ()) -> None:
        self.code = code
        self.issues = tuple(issues)
        if not self.issues:
            self.issues = (ValidationIssue(code, message),)
        super().__init__(message)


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
        decision = demand.paths
        query_text = _bounded_text(demand.text)

        ontology_id = f"d{demand_index}-ontology"
        relation_id = f"d{demand_index}-relation"
        vector_id = f"d{demand_index}-vector"
        verify_id = f"d{demand_index}-verify"
        if "ontology" in paths:
            steps.append(
                PlanStep(
                    step_id=ontology_id,
                    demand_index=demand_index,
                    step_type=StepType.KNOWLEDGE,
                    action="align_and_traverse",
                    path="ontology",
                    query=query_text,
                    parallel_group="retrieve",
                )
            )
            if include_verify:
                steps.append(
                    PlanStep(
                        step_id=verify_id,
                        demand_index=demand_index,
                        step_type=StepType.KNOWLEDGE,
                        action="verify_and_fetch",
                        path="relation",
                        query="",
                        depends_on=[ontology_id],
                    )
                )
        if "relation" in paths:
            steps.append(
                PlanStep(
                    step_id=relation_id,
                    demand_index=demand_index,
                    step_type=StepType.KNOWLEDGE,
                    action="search_keywords",
                    path="relation",
                    query=query_text,
                    parallel_group="retrieve",
                )
            )
        if "vector" in paths:
            steps.append(
                PlanStep(
                    step_id=vector_id,
                    demand_index=demand_index,
                    step_type=StepType.KNOWLEDGE,
                    action="search_vectors",
                    path="vector",
                    query=query_text,
                    parallel_group="retrieve",
                    evidence_mode=decision.path3_mode if decision is not None else None,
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
        decision = demand.paths
        query_text = _bounded_text(demand.text)
        ontology_id = f"{plan_id}-d{demand_index}-ontology"
        if "ontology" in paths:
            steps.append(
                PlanStep(
                    step_id=ontology_id,
                    demand_index=demand_index,
                    step_type=StepType.KNOWLEDGE,
                    action="align_and_traverse",
                    path="ontology",
                    query=query_text,
                    parallel_group="replan-retrieve",
                )
            )
            if demand_index in verify_indexes:
                steps.append(
                    PlanStep(
                        step_id=f"{plan_id}-d{demand_index}-verify",
                        demand_index=demand_index,
                        step_type=StepType.KNOWLEDGE,
                        action="verify_and_fetch",
                        path="relation",
                        query="",
                        depends_on=[ontology_id],
                    )
                )
        if "relation" in paths:
            steps.append(
                PlanStep(
                    step_id=f"{plan_id}-d{demand_index}-relation",
                    demand_index=demand_index,
                    step_type=StepType.KNOWLEDGE,
                    action="search_keywords",
                    path="relation",
                    query=query_text,
                    parallel_group="replan-retrieve",
                )
            )
        if "vector" in paths:
            steps.append(
                PlanStep(
                    step_id=f"{plan_id}-d{demand_index}-vector",
                    demand_index=demand_index,
                    step_type=StepType.KNOWLEDGE,
                    action="search_vectors",
                    path="vector",
                    query=query_text,
                    parallel_group="replan-retrieve",
                    evidence_mode=decision.path3_mode if decision is not None else None,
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


# Name used by callers that treat the L1 plan as a provider.
build_l1_fallback_plan = build_rule_fallback_plan


def _bounded_text(value: str, *, limit: int = 4000) -> str:
    """Keep planner artifacts within the contract field limit."""

    return str(value)[:limit]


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


def _validate_step_types(steps: Sequence[PlanStep], issues: list[ValidationIssue]) -> None:
    for step in steps:
        expected_path = ACTION_PATHS.get(step.action)
        if expected_path is None and step.action not in CONTROL_ACTIONS:
            issues.append(ValidationIssue("illegal_action", f"不允许的 action: {step.action}", step.step_id))
            continue
        if step.step_type is StepType.KNOWLEDGE:
            if step.action not in KNOWLEDGE_ACTIONS:
                issues.append(ValidationIssue("action_type_mismatch", "knowledge 步骤必须使用知识动作", step.step_id))
            if step.path not in ALLOWED_PATHS:
                issues.append(ValidationIssue("path_not_allowed", "知识步骤 path 不在白名单内", step.step_id))
            elif expected_path != step.path:
                issues.append(ValidationIssue("action_path_mismatch", "action 与 path 映射不一致", step.step_id))
            if step.demand_index is None:
                issues.append(ValidationIssue("demand_missing", "知识步骤必须带 demand_index", step.step_id))
            if step.evidence_mode is not None and step.evidence_mode not in _EVIDENCE_MODES:
                issues.append(ValidationIssue("evidence_mode_invalid", "evidence_mode 不合法", step.step_id))
            if step.path != "vector" and step.evidence_mode is not None:
                issues.append(
                    ValidationIssue(
                        "evidence_mode_invalid",
                        "只有向量步骤可以设置 evidence_mode",
                        step.step_id,
                    )
                )
        else:
            if step.action not in CONTROL_ACTIONS:
                issues.append(ValidationIssue("action_type_mismatch", "control 步骤必须使用控制动作", step.step_id))
            if step.path is not None:
                issues.append(ValidationIssue("control_path_not_null", "control 步骤 path 必须为 null", step.step_id))
            if step.demand_index is not None:
                issues.append(ValidationIssue("control_demand_not_null", "control 步骤 demand_index 必须为 null", step.step_id))


def _validate_dependencies(
    steps: Sequence[PlanStep],
    ids: set[str],
    issues: list[ValidationIssue],
) -> None:
    graph: dict[str, list[str]] = {}
    for step in steps:
        seen: set[str] = set()
        for dependency in step.depends_on:
            if dependency in seen:
                issues.append(ValidationIssue("duplicate_dependency", "依赖不能重复", step.step_id))
            seen.add(dependency)
            if dependency not in ids:
                issues.append(ValidationIssue("unknown_dependency", f"依赖步骤不存在: {dependency}", step.step_id))
            if dependency == step.step_id:
                issues.append(ValidationIssue("cycle", "步骤不能依赖自身", step.step_id))
        graph[step.step_id] = list(step.depends_on)
    if _has_cycle(graph):
        issues.append(ValidationIssue("cycle", "步骤依赖图包含环"))


def _validate_queries(steps: Sequence[PlanStep], issues: list[ValidationIssue]) -> None:
    for step in steps:
        if _FORBIDDEN_QUERY.search(step.query):
            issues.append(ValidationIssue("unsupported_capability", "计划查询包含未授权工具或查询语言", step.step_id))
        if step.action in {"align_and_traverse", "search_keywords", "search_vectors"} and not step.query:
            issues.append(ValidationIssue("query_missing", "检索步骤必须包含 query", step.step_id))


def _validate_demands(
    steps: Sequence[PlanStep],
    demand_count: int | None,
    issues: list[ValidationIssue],
) -> None:
    if demand_count is None:
        return
    for step in steps:
        if step.demand_index is not None and step.demand_index >= demand_count:
            issues.append(ValidationIssue("invalid_demand_index", "demand_index 超出 QuestionPlan", step.step_id))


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


def _has_cycle(graph: Mapping[str, Sequence[str]]) -> bool:
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node: str) -> bool:
        if node in visiting:
            return True
        if node in visited:
            return False
        visiting.add(node)
        for dependency in graph.get(node, ()):
            if dependency in graph and visit(dependency):
                return True
        visiting.remove(node)
        visited.add(node)
        return False

    return any(visit(node) for node in graph)


def _unwrap_task_plan_payload(raw: Mapping[str, Any]) -> dict[str, Any]:
    value = dict(raw)
    if value.get("kind") == "task_plan":
        value.pop("kind", None)
    return value


def _format_validation_error(error: Mapping[str, Any]) -> str:
    location = ".".join(str(item) for item in error.get("loc", ()))
    message = str(error.get("msg", "字段无效"))
    return f"{location}: {message}" if location else message


def _fallback_goal(plan: QuestionPlan) -> str:
    if len(plan.demands) == 1:
        return plan.demands[0].text
    if plan.demands:
        return "；".join(demand.text for demand in plan.demands)
    return "安全知识问答"

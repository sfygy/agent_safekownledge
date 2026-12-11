"""Step-level structural checks: actions, paths, dependencies, and queries."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from app.l2.models import PlanStep, StepType
from app.l2.validator.contracts import (
    ACTION_PATHS,
    ALLOWED_PATHS,
    CONTROL_ACTIONS,
    KNOWLEDGE_ACTIONS,
    ValidationIssue,
    _EVIDENCE_MODES,
    _FORBIDDEN_QUERY,
)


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

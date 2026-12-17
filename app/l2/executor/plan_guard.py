"""Executor-side plan guard: reject anything outside the three-path contract."""

from __future__ import annotations

from app.l2.executor.types import (
    CONTROL_ACTIONS,
    KNOWLEDGE_PATH_BY_ACTION,
    PlanExecutionError,
    UnsupportedPlanStep,
)
from app.l2.models import PlanStep, StepType, TaskPlan


def _assert_supported(plan: TaskPlan) -> None:
    if plan.route != "knowledge":
        raise UnsupportedPlanStep("只有 knowledge 计划可以执行")
    if not plan.steps:
        raise PlanExecutionError("empty_plan")

    step_ids = [step.step_id for step in plan.steps]
    if len(set(step_ids)) != len(step_ids):
        raise PlanExecutionError("duplicate_step_id")

    known = set(step_ids)
    seen_actions: set[tuple[int | None, str]] = set()
    for step in plan.steps:
        _assert_step_supported(step)
        action_key = (step.demand_index, step.action)
        if action_key in seen_actions:
            raise PlanExecutionError(f"duplicate_action: {step.action}")
        seen_actions.add(action_key)
        for dependency in step.depends_on:
            if dependency not in known:
                raise PlanExecutionError("unknown_dependency")
            if dependency == step.step_id:
                raise PlanExecutionError("self_dependency")


def _assert_step_supported(step: PlanStep) -> None:
    if step.step_type is StepType.KNOWLEDGE:
        expected_path = KNOWLEDGE_PATH_BY_ACTION.get(step.action)
        if expected_path is None:
            raise UnsupportedPlanStep(f"知识动作不在白名单内: {step.action}")
        if step.path != expected_path:
            raise UnsupportedPlanStep(f"{step.action} 只能使用 {expected_path} 路径")
        if step.demand_index != 0:
            raise UnsupportedPlanStep("Gate D 只执行单个 Demand 的知识步骤")
        return
    if step.action not in CONTROL_ACTIONS:
        raise UnsupportedPlanStep(f"控制动作不在白名单内: {step.action}")
    if step.path is not None:
        raise UnsupportedPlanStep("控制步骤的 path 必须为 null")

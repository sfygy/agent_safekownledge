"""Turn a planner result into a validated plan, or build the rule fallback.

An accepted result is a ``PlannerResult``, a small injected provider double,
a wire dict, or a JSON string. The returned reason code is what the caller
reports when no plan could be built.
"""

from __future__ import annotations

from typing import Any


def _coerce_l2_plan(result: Any, question_plan: Any, settings: Any) -> tuple[Any, str]:
    """Accept a validated PlannerResult or a small injected provider double."""

    from app.l2.models import TaskPlan

    if isinstance(result, (TaskPlan, str, dict)):
        candidate = result
    else:
        candidate = getattr(result, "plan", None)
    if not isinstance(candidate, (TaskPlan, str, dict)):
        return None, str(getattr(result, "fallback_reason", None) or "planner_unavailable")
    from app.l2.validator import parse_task_plan

    try:
        plan = parse_task_plan(
            candidate,
            question_plan=question_plan,
            max_steps_per_demand=int(getattr(settings, "l2_max_steps_per_demand", 8)),
            max_steps_per_task=int(getattr(settings, "l2_max_steps_per_task", 16)),
            replan_budget=int(getattr(settings, "l2_replan_budget", 1)),
            retrieve_parallelism=int(getattr(settings, "l2_retrieve_parallelism", 2)),
            planner_attempts=max(1, int(getattr(settings, "planner_attempts", 2))),
        )
        return plan, "planner_unavailable"
    except Exception as exc:
        code = getattr(exc, "code", "")
        reasons = {
            "invalid_json": "planner_invalid_json",
            "schema_missing": "planner_invalid_json",
            "required_path_missing": "required_path_missing",
            "illegal_action": "unsupported_capability",
            "path_not_allowed": "unsupported_capability",
            "unsupported_capability": "unsupported_capability",
        }
        return None, reasons.get(code, "plan_validation_failed")


def _build_l2_fallback(question_plan: Any, settings: Any, query: str, reason: str) -> Any:
    from app.l2.validator import build_rule_fallback_plan

    return build_rule_fallback_plan(
        question_plan,
        fallback_reason=reason,
        goal=query,
        max_steps_per_demand=int(getattr(settings, "l2_max_steps_per_demand", 8)),
        max_steps_per_task=int(getattr(settings, "l2_max_steps_per_task", 16)),
        replan_budget=int(getattr(settings, "l2_replan_budget", 1)),
        retrieve_parallelism=int(getattr(settings, "l2_retrieve_parallelism", 2)),
        planner_attempts=max(1, int(getattr(settings, "planner_attempts", 2))),
    )

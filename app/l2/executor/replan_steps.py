"""Turn a replan candidate into a supplement that only covers missing paths."""

from __future__ import annotations

import json
import logging
from typing import Any

from app.l2.models import PlanStep, StepType, TaskPlan
from app.l2.observer import EvidenceObservation
from app.l2.validator import parse_task_plan
from app.query import MAX_CITATIONS
from app.question_pipeline import QuestionPlan

logger = logging.getLogger(__name__)


def _coerce_replan_candidate(
    candidate: Any,
    *,
    question_plan: QuestionPlan,
    initial_plan: TaskPlan,
    observation: EvidenceObservation,
    budget: int,
) -> TaskPlan | None:
    try:
        if not isinstance(candidate, (TaskPlan, str, dict)):
            candidate = getattr(candidate, "plan", None)
        if not isinstance(candidate, (TaskPlan, str, dict)):
            return None
        raw: Any = candidate
        if isinstance(candidate, TaskPlan):
            raw = candidate.model_dump(mode="json", by_alias=True, exclude_none=False)
        elif isinstance(candidate, str):
            raw = json.loads(candidate)
        if not isinstance(raw, dict):
            return None
        body = dict(raw)
        constraints = dict(body.get("constraints") or {})
        constraints["replan_count"] = 1
        constraints["replan_budget"] = max(
            1,
            min(int(constraints.get("replan_budget", budget)), budget),
        )
        body["constraints"] = constraints
        parsed = parse_task_plan(
            body,
            question_plan=question_plan,
            max_steps_per_demand=initial_plan.constraints.max_steps_per_demand,
            max_steps_per_task=initial_plan.constraints.max_steps_per_task,
            max_citations=min(MAX_CITATIONS, initial_plan.constraints.max_citations),
            replan_budget=budget,
            retrieve_parallelism=initial_plan.constraints.retrieve_parallelism,
            planner_attempts=initial_plan.constraints.planner_attempts,
            partial=True,
        )
        return _normalise_replan_steps(parsed, observation)
    except Exception:
        logger.warning(
            "L2 replan candidate is invalid, using deterministic supplement",
            exc_info=True,
        )
        return None


def _normalise_replan_steps(
    plan: TaskPlan,
    observation: EvidenceObservation,
) -> TaskPlan | None:
    allowed = set(observation.missing_paths)
    kept: list[PlanStep] = []
    id_map: dict[str, str] = {}
    seen_actions: set[tuple[str, str | None]] = set()
    for step in plan.steps:
        if step.step_type is not StepType.KNOWLEDGE:
            continue
        path_key = "ontology" if step.action == "verify_and_fetch" else step.path
        if path_key not in allowed:
            continue
        action_key = (step.action, step.path)
        if action_key in seen_actions:
            continue
        seen_actions.add(action_key)
        new_id = f"replan-{len(kept)}-{step.step_id}"[:128]
        id_map[step.step_id] = new_id
        kept.append(step.model_copy(update={"step_id": new_id, "demand_index": 0}))
    if not kept:
        return None
    normalized: list[PlanStep] = []
    for step in kept:
        dependencies = [id_map[item] for item in step.depends_on if item in id_map]
        normalized.append(step.model_copy(update={"depends_on": dependencies}))
    constraints = plan.constraints.model_copy(
        update={
            "required_paths": [path for path in plan.constraints.required_paths if path in allowed],
            "replan_count": 1,
        }
    )
    return plan.model_copy(update={"steps": normalized, "constraints": constraints})


def _remap_plan_demand_index(plan: TaskPlan, demand_index: int) -> TaskPlan:
    """Expose a single-Demand supplement under its parent compound index."""

    steps = [
        step.model_copy(
            update={
                "demand_index": (
                    demand_index if step.step_type is StepType.KNOWLEDGE else None
                )
            }
        )
        for step in plan.steps
    ]
    return plan.model_copy(update={"steps": steps})

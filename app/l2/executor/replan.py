"""Replan handling: ask the planner for a supplement, else build a rule one."""

from __future__ import annotations

import inspect
import logging
from typing import Any

from app.l2.executor.replan_steps import _coerce_replan_candidate, _normalise_replan_steps
from app.l2.executor.types import RunContext
from app.l2.models import TaskPlan
from app.l2.observer import EvidenceObservation
from app.l2.validator import build_rule_replan_plan
from app.question_pipeline import QuestionPlan

logger = logging.getLogger(__name__)


def _make_replan_plan(
    ctx: RunContext,
    initial_plan: TaskPlan,
    *,
    question_plan: QuestionPlan,
    preflight: Any,
    observation: EvidenceObservation,
    planner: Any,
    query: str,
    budget: int,
) -> TaskPlan | None:
    if not observation.missing_paths:
        return None
    candidate = _request_replan(
        ctx,
        planner,
        query=query,
        question_plan=question_plan,
        preflight=preflight,
        observation=observation,
    )
    if candidate is not None:
        try:
            parsed = _coerce_replan_candidate(
                candidate,
                question_plan=question_plan,
                initial_plan=initial_plan,
                observation=observation,
                budget=budget,
            )
        except Exception:
            logger.warning(
                "L2 replan candidate coercion failed, using deterministic supplement",
                exc_info=True,
            )
            parsed = None
        if parsed is not None:
            return parsed
    try:
        fallback = build_rule_replan_plan(
            question_plan,
            missing_paths={0: observation.missing_paths},
            plan_id=f"{initial_plan.plan_id}-replan",
            fallback_reason="replan_failed",
            goal=query,
            max_steps_per_demand=initial_plan.constraints.max_steps_per_demand,
            max_steps_per_task=initial_plan.constraints.max_steps_per_task,
            replan_budget=budget,
            retrieve_parallelism=initial_plan.constraints.retrieve_parallelism,
            planner_attempts=initial_plan.constraints.planner_attempts,
        )
    except Exception:
        logger.warning(
            "L2 deterministic replan construction failed",
            exc_info=True,
        )
        return None
    return _normalise_replan_steps(fallback, observation)


def _request_replan(
    ctx: RunContext,
    planner: Any,
    *,
    query: str,
    question_plan: QuestionPlan,
    preflight: Any,
    observation: EvidenceObservation,
) -> Any:
    if planner is None:
        return None
    prior_results = {
        "answer_status": observation.answer_status,
        "required_paths": list(observation.required_paths),
        "executed_paths": list(observation.executed_paths),
        "missing_paths": list(observation.missing_paths),
        "hit_leaf_ids": list(observation.hit_leaf_ids),
        "reason": observation.reason,
    }
    target = getattr(planner, "replan", None)
    if callable(target):
        call = target
    elif callable(getattr(planner, "plan", None)):
        call = planner.plan
    elif callable(planner):
        call = planner
    else:
        return None
    try:
        parameters = inspect.signature(call).parameters
    except (TypeError, ValueError):
        parameters = {}
    accepts_var_keyword = any(
        parameter.kind is inspect.Parameter.VAR_KEYWORD
        for parameter in parameters.values()
    )
    extra: dict[str, Any] = {}
    if accepts_var_keyword or "ontology_pack" in parameters:
        extra["ontology_pack"] = ctx.ontology_pack
    if accepts_var_keyword or "prior_results" in parameters:
        extra["prior_results"] = prior_results
    if accepts_var_keyword or "observation" in parameters:
        extra["observation"] = observation
    try:
        return call(query, question_plan, preflight, **extra)
    except Exception:
        logger.warning(
            "L2 replan planner call failed, using deterministic supplement",
            exc_info=True,
        )
        return None

"""One Demand: run its plan, observe the evidence, then allow one supplement."""

from __future__ import annotations

from typing import Any

from app.l2.executor.batch_scheduler import _execute_plan
from app.l2.executor.evidence import _make_outcome
from app.l2.executor.replan import _make_replan_plan
from app.l2.executor.replan_steps import _remap_plan_demand_index
from app.l2.executor.types import ExecutionOutcome, RunContext, _configure
from app.l2.models import TaskPlan
from app.l2.observer import EvidenceObservation, EvidenceObserver
from app.question_pipeline import QuestionPlan


def _run_single_with_replan(
    ctx: RunContext,
    plan: TaskPlan,
    *,
    question_plan: QuestionPlan,
    query: str,
    planner: Any,
    preflight: Any,
    limit: int,
    recall: int | None,
    question_type: str | None,
    object_ids: list[str] | None,
    replan_count: int = 0,
    replan_budget: int | None = None,
    progress_step_id: str | None = None,
    artifact_demand_index: int | None = None,
) -> ExecutionOutcome:
    """Run one Demand, then allow one deterministic supplement."""

    _configure(
        ctx,
        plan,
        query=query,
        limit=limit,
        recall=recall,
        question_type=question_type,
        object_ids=object_ids,
    )
    _execute_plan(ctx, plan, reset=True)
    budget = (
        int(plan.constraints.replan_budget)
        if replan_budget is None
        else max(0, int(replan_budget))
    )
    used = max(int(replan_count), int(plan.constraints.replan_count))
    observer = EvidenceObserver(limit=ctx.limit)
    observations = [
        _observe(
            ctx,
            observer,
            question_plan,
            facts=ctx.facts.values(),
            steps=plan.steps,
            query=query,
            replan_count=used,
            replan_budget=budget,
        )
    ]
    plans: list[TaskPlan] = [plan]
    if observations[0].can_replan and used < budget:
        replan_preflight = preflight
        if replan_preflight is None and planner is not None:
            from app.query import preflight_query

            replan_preflight = preflight_query(
                query,
                object_ids,
                ctx.ontology_pack,
            )
        supplement = _make_replan_plan(
            ctx,
            plan,
            question_plan=question_plan,
            preflight=replan_preflight,
            observation=observations[0],
            planner=planner,
            query=query,
            budget=budget,
        )
        if supplement is not None:
            published_supplement = supplement
            if artifact_demand_index is not None:
                published_supplement = _remap_plan_demand_index(
                    supplement,
                    artifact_demand_index,
                )
            publish = getattr(ctx.reporter, "publish_l2_replan", None)
            if callable(publish):
                publish(published_supplement)
            started_progress = False
            progress_id = progress_step_id or "retrieve"
            start_progress = getattr(ctx.reporter, "on_step_start", None)
            end_progress = getattr(ctx.reporter, "on_step_end", None)
            if ctx.reporter is not None and callable(start_progress) and callable(end_progress):
                start_progress(progress_id, "补充证据检索")
                started_progress = True
            try:
                _execute_plan(ctx, supplement, reset=False)
                plans.append(published_supplement)
                used += 1
                observations.append(
                    _observe(
                        ctx,
                        observer,
                        question_plan,
                        facts=ctx.facts.values(),
                        steps=tuple(plan.steps) + tuple(supplement.steps),
                        query=query,
                        replan_count=used,
                        replan_budget=budget,
                    )
                )
            finally:
                if started_progress:
                    end_progress(progress_id, "补充证据检索完成")

    facts = tuple(ctx.facts.values())
    return _make_outcome(
        ctx,
        facts=facts,
        observations=tuple(observations),
        replan_count=used,
        plans=tuple(plans),
    )


def _observe(
    ctx: RunContext,
    observer: EvidenceObserver,
    question_plan: QuestionPlan,
    *,
    facts: Any,
    steps: Any,
    query: str,
    replan_count: int,
    replan_budget: int,
) -> EvidenceObservation:
    return observer.observe(
        question_plan,
        demand_index=0,
        query=query,
        question_type=ctx.question_type,
        facts=facts,
        steps=steps,
        keyword_hits=ctx.state.keyword_hits,
        vector_hits=ctx.state.vector_hits,
        keyword_error=ctx.state.keyword_error,
        vector_ok=ctx.state.vector_ok,
        replan_count=replan_count,
        replan_budget=replan_budget,
    )

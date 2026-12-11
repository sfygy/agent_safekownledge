"""Compound tasks: run each Demand in order and merge the L1-shaped parts."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from app.l2.executor.evidence import _merge_ontology_rows
from app.l2.executor.single_demand import _run_single_with_replan
from app.l2.executor.types import ExecutionOutcome, RunContext, _dedupe_hits
from app.l2.models import ExecutionFact, StepType, TaskPlan
from app.l2.observer import EvidenceObservation
from app.l2.validator import build_rule_fallback_plan
from app.question_pipeline import QuestionPlan


def _run_compound(
    ctx: RunContext,
    plan: TaskPlan,
    *,
    question_plan: QuestionPlan,
    query: str,
    planner: Any,
    preflight: Any,
    limit: int,
    recall: int | None,
    object_ids: list[str] | None,
) -> ExecutionOutcome:
    """Run Demand workers sequentially and merge their L1-shaped parts."""

    from app.query import _merge_compound_parts

    parts: list[dict[str, Any]] = []
    all_facts: list[ExecutionFact] = []
    all_observations: list[EvidenceObservation] = []
    all_plans: list[TaskPlan] = [plan]
    keyword_hits: list[dict[str, Any]] = []
    vector_hits: list[dict[str, Any]] = []
    ontology_parts: list[dict[str, Any]] = []
    keyword_error = False
    vector_ok = True
    used_replan = int(plan.constraints.replan_count)
    budget = int(plan.constraints.replan_budget)

    for index, demand in enumerate(question_plan.demands):
        step_id = f"sub_retrieve:{index}"
        if ctx.reporter is not None:
            ctx.reporter.on_step_start(step_id, f"子问检索 · {demand.text.strip()[:24]}")
        sub_plan = _subplan_for_demand(plan, question_plan, index)
        sub_question_plan = QuestionPlan(
            route="knowledge",
            demands=(demand,),
            context_relation=question_plan.context_relation,
        )
        outcome = _run_single_with_replan(
            ctx.fresh(),
            sub_plan,
            question_plan=sub_question_plan,
            query=demand.text,
            planner=planner,
            preflight=None,
            limit=limit,
            recall=recall,
            question_type=demand.question_type,
            object_ids=object_ids,
            replan_count=used_replan,
            replan_budget=budget,
            progress_step_id=step_id,
            artifact_demand_index=index,
        )
        used_replan = max(used_replan, outcome.replan_count)
        parts.append(outcome.result)
        all_facts.extend(
            fact.model_copy(update={"demand_index": index}) for fact in outcome.facts
        )
        all_observations.extend(
            replace(observation, demand_index=index)
            for observation in outcome.observations
        )
        # The outer task already owns the published initial plan.  Keep
        # only supplemental plans from each internal Demand worker.
        all_plans.extend(outcome.plans[1:])
        keyword_hits.extend(outcome.keyword_hits)
        vector_hits.extend(outcome.vector_hits)
        keyword_error = keyword_error or outcome.keyword_error
        vector_ok = vector_ok and outcome.vector_ok
        if isinstance(outcome.ontology, dict):
            ontology_parts.append(outcome.ontology)
        if outcome.result.get("status") == "failed":
            if ctx.reporter is not None:
                ctx.reporter.on_step_end(step_id, "子问检索失败")
            return _compound_outcome(
                ctx,
                outcome.result,
                all_facts,
                all_observations,
                all_plans,
                keyword_hits,
                vector_hits,
                ontology_parts,
                keyword_error,
                vector_ok,
                used_replan,
            )
        if ctx.reporter is not None:
            ctx.reporter.on_step_end(step_id, "子问检索完成")

    result = _merge_compound_parts(
        question_plan,
        parts,
        limit=limit,
        l1=ctx.reporter,
    )
    return _compound_outcome(
        ctx,
        result,
        all_facts,
        all_observations,
        all_plans,
        keyword_hits,
        vector_hits,
        ontology_parts,
        keyword_error,
        vector_ok,
        used_replan,
    )


def _subplan_for_demand(
    plan: TaskPlan,
    question_plan: QuestionPlan,
    demand_index: int,
) -> TaskPlan:
    demand = question_plan.demands[demand_index]
    steps = [
        step.model_copy(update={"demand_index": 0})
        for step in plan.steps
        if step.step_type is StepType.KNOWLEDGE and step.demand_index == demand_index
    ]
    if not steps:
        one = QuestionPlan(route="knowledge", demands=(demand,))
        return build_rule_fallback_plan(
            one,
            plan_id=f"{plan.plan_id}-d{demand_index}",
            fallback_reason=plan.fallback_reason or "compound_demand_fallback",
            goal=demand.text,
            max_steps_per_demand=plan.constraints.max_steps_per_demand,
            max_steps_per_task=plan.constraints.max_steps_per_task,
            replan_budget=plan.constraints.replan_budget,
            retrieve_parallelism=plan.constraints.retrieve_parallelism,
            planner_attempts=plan.constraints.planner_attempts,
        )
    paths = []
    if demand.paths is not None:
        if demand.paths.path1:
            paths.append("ontology")
        if demand.paths.path2:
            paths.append("relation")
        if demand.paths.path3:
            paths.append("vector")
    constraints = plan.constraints.model_copy(
        update={"required_paths": paths, "replan_count": 0}
    )
    source = plan.plan_source
    fallback_reason = plan.fallback_reason
    if source.value == "llm":
        fallback_reason = None
    return TaskPlan(
        plan_id=f"{plan.plan_id}-d{demand_index}",
        plan_source=source,
        goal=demand.text,
        route="knowledge",
        question_type=demand.question_type,
        steps=steps,
        constraints=constraints,
        fallback_reason=fallback_reason,
    )


def _compound_outcome(
    ctx: RunContext,
    result: dict[str, Any],
    facts: list[ExecutionFact],
    observations: list[EvidenceObservation],
    plans: list[TaskPlan],
    keyword_hits: list[dict[str, Any]],
    vector_hits: list[dict[str, Any]],
    ontology_parts: list[dict[str, Any]],
    keyword_error: bool,
    vector_ok: bool,
    replan_count: int,
) -> ExecutionOutcome:
    output = result.get("output") if isinstance(result, dict) else None
    ontology = output.get("ontology") if isinstance(output, dict) else None
    if not isinstance(ontology, dict):
        ontology = _merge_ontology_rows(ontology_parts, ctx.ontology_client)
    return ExecutionOutcome(
        result=result,
        facts=tuple(facts),
        ontology=ontology,
        keyword_hits=tuple(_dedupe_hits(keyword_hits)),
        vector_hits=tuple(_dedupe_hits(vector_hits)),
        vector_ok=vector_ok,
        keyword_error=keyword_error,
        observations=tuple(observations),
        replan_count=replan_count,
        plans=tuple(plans),
    )

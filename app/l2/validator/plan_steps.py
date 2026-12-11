"""Step construction shared by the rule fallback and the rule replan."""

from __future__ import annotations

from app.l2.models import PlanStep, StepType
from app.question_pipeline import Demand, QuestionPlan


def _bounded_text(value: str, *, limit: int = 4000) -> str:
    """Keep planner artifacts within the contract field limit."""

    return str(value)[:limit]


def _fallback_goal(plan: QuestionPlan) -> str:
    if len(plan.demands) == 1:
        return plan.demands[0].text
    if plan.demands:
        return "；".join(demand.text for demand in plan.demands)
    return "安全知识问答"


def _demand_retrieval_steps(
    demand_index: int,
    demand: Demand,
    paths: tuple[str, ...],
    *,
    id_prefix: str,
    parallel_group: str,
    with_verify: bool,
) -> list[PlanStep]:
    """Build one Demand's retrieval steps in ontology, relation, vector order.

    ``id_prefix`` names the steps (``d0`` for a fallback plan, ``<plan>-d0``
    for a replan). The ontology branch keeps its ``verify_and_fetch`` child
    when ``with_verify`` is set; a tight budget simply passes ``False``.
    """

    decision = demand.paths
    query_text = _bounded_text(demand.text)
    steps: list[PlanStep] = []
    if "ontology" in paths:
        ontology_id = f"{id_prefix}-ontology"
        steps.append(
            PlanStep(
                step_id=ontology_id,
                demand_index=demand_index,
                step_type=StepType.KNOWLEDGE,
                action="align_and_traverse",
                path="ontology",
                query=query_text,
                parallel_group=parallel_group,
            )
        )
        if with_verify:
            steps.append(
                PlanStep(
                    step_id=f"{id_prefix}-verify",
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
                step_id=f"{id_prefix}-relation",
                demand_index=demand_index,
                step_type=StepType.KNOWLEDGE,
                action="search_keywords",
                path="relation",
                query=query_text,
                parallel_group=parallel_group,
            )
        )
    if "vector" in paths:
        steps.append(
            PlanStep(
                step_id=f"{id_prefix}-vector",
                demand_index=demand_index,
                step_type=StepType.KNOWLEDGE,
                action="search_vectors",
                path="vector",
                query=query_text,
                parallel_group=parallel_group,
                evidence_mode=decision.path3_mode if decision is not None else None,
            )
        )
    return steps

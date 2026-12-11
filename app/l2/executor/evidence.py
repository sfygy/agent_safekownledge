"""Evidence assembly: hit bookkeeping, control steps, and the L1-shaped result."""

from __future__ import annotations

from typing import Any

from app.l2.executor.types import (
    ExecutionOutcome,
    RunContext,
    UnsupportedPlanStep,
    _StepOutcome,
    _dedupe_hits,
)
from app.l2.models import ExecutionFact, ExecutionFactStatus, PlanStep, TaskPlan
from app.l2.observer import EvidenceObservation
from app.query import QueryIntent, _store_failed, answer_from_hits, filter_vector_hits


def _fact(
    ctx: RunContext,
    step: PlanStep,
    started: float,
    status: ExecutionFactStatus,
    *,
    leaf_ids: list[str] | None = None,
    error_code: str | None = None,
    completed_reason: str | None = None,
) -> ExecutionFact:
    return ExecutionFact(
        step_id=step.step_id,
        demand_index=step.demand_index,
        path=step.path,
        status=status,
        leaf_ids=list(leaf_ids or []),
        error_code=error_code,
        elapsed_ms=max(0.0, (ctx.clock() - started) * 1000.0),
        completed_reason=completed_reason,
        query=step.query,
    )


def _apply(ctx: RunContext, outcome: _StepOutcome) -> None:
    if outcome.ontology is not None:
        ctx.state.ontology = _merge_ontology_rows(
            [ctx.state.ontology, outcome.ontology],
            ctx.ontology_client,
        )
    if outcome.keyword_hits is not None:
        ctx.state.keyword_hits = _dedupe_hits(
            ctx.state.keyword_hits + outcome.keyword_hits
        )
    if outcome.vector_hits is not None:
        ctx.state.vector_hits = _dedupe_hits(
            ctx.state.vector_hits + outcome.vector_hits
        )
    if outcome.keyword_error is not None:
        ctx.state.keyword_error = bool(outcome.keyword_error)
    if outcome.vector_ok is not None:
        ctx.state.vector_ok = bool(outcome.vector_ok)


def _run_control(ctx: RunContext, step: PlanStep) -> _StepOutcome:
    started = ctx.clock()
    if step.action == "merge_evidence":
        ctx.state.result = _merge_result(ctx)
        reason = "store_failed" if ctx.state.keyword_error else "merged"
        return _StepOutcome(
            fact=_fact(ctx, step, started, ExecutionFactStatus.DONE, completed_reason=reason)
        )
    if step.action == "generate_answer":
        ctx.state.result = _merge_result(ctx)
        return _StepOutcome(
            fact=_fact(
                ctx,
                step,
                started,
                ExecutionFactStatus.DONE,
                completed_reason="delegated_to_answer_tail",
            )
        )
    raise UnsupportedPlanStep(f"控制动作不在白名单内: {step.action}")


def _merge_result(ctx: RunContext) -> dict[str, Any]:
    """Reuse the same evidence rules as ``agent_graph.compose``."""

    intent = QueryIntent("knowledge_qa", ctx.question_type, None)
    if ctx.state.keyword_error:
        return _store_failed(intent)
    eligible = filter_vector_hits(
        ctx.question_type,
        ctx.state.keyword_hits,
        ctx.state.vector_hits,
    )
    result = answer_from_hits(
        ctx.query,
        ctx.state.keyword_hits,
        eligible,
        limit=ctx.limit,
        vector_ok=ctx.state.vector_ok,
    )
    allowed = {hit["leaf_id"] for hit in ctx.state.keyword_hits + eligible}
    output = result.get("output")
    if isinstance(output, dict):
        citations = output.get("citations")
        if isinstance(citations, list):
            output["citations"] = [
                item for item in citations if item.get("leaf_id") in allowed
            ]
        output["ontology"] = ctx.state.ontology or _empty_ontology(ctx.ontology_client)
    return result


def _make_outcome(
    ctx: RunContext,
    *,
    facts: tuple[ExecutionFact, ...],
    observations: tuple[EvidenceObservation, ...] = (),
    replan_count: int = 0,
    plans: tuple[TaskPlan, ...] = (),
) -> ExecutionOutcome:
    return ExecutionOutcome(
        result=ctx.state.result or _merge_result(ctx),
        facts=facts,
        ontology=dict(ctx.state.ontology),
        keyword_hits=tuple(ctx.state.keyword_hits),
        vector_hits=tuple(ctx.state.vector_hits),
        vector_ok=ctx.state.vector_ok,
        keyword_error=ctx.state.keyword_error,
        observations=observations,
        replan_count=replan_count,
        plans=plans,
    )


def _merge_ontology_rows(parts: list[dict[str, Any]], client: Any) -> dict[str, Any]:
    """Merge ontology diagnostics while keeping ontology leaves out of citations."""

    if not parts:
        return _empty_ontology(client)
    first = parts[0]
    leaf_ids: list[str] = []
    aligned: list[dict[str, Any]] = []
    seen_leaves: set[str] = set()
    seen_objects: set[str] = set()
    for item in parts:
        for value in item.get("leaf_ids") or []:
            leaf_id = str(value)
            if leaf_id not in seen_leaves:
                seen_leaves.add(leaf_id)
                leaf_ids.append(leaf_id)
        for row in item.get("aligned") or []:
            if not isinstance(row, dict):
                continue
            object_id = str(row.get("object_id") or "")
            if object_id not in seen_objects:
                seen_objects.add(object_id)
                aligned.append(dict(row))
    return {
        "adapter": first.get("adapter") or "empty",
        "ran": any(bool(item.get("ran")) for item in parts),
        "called_remote": any(bool(item.get("called_remote")) for item in parts),
        "aligned": aligned,
        "leaf_ids": leaf_ids,
    }


def _empty_ontology(client: Any) -> dict[str, Any]:
    adapter = "empty"
    called_remote = False
    if client is not None:
        name = getattr(client, "adapter_name", None)
        if name:
            adapter = str(name)
        called_remote = bool(getattr(client, "called_remote", False))
    return {
        "adapter": adapter,
        "ran": False,
        "called_remote": called_remote,
        "aligned": [],
        "leaf_ids": [],
    }

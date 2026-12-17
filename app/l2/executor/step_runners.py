"""Single knowledge-step runners for the three knowledge paths."""

from __future__ import annotations

from typing import Any, Callable

from app.l2.executor.evidence import _empty_ontology, _fact
from app.l2.executor.types import (
    RetryableExecutionError,
    RunContext,
    UnsupportedPlanStep,
    _StepOutcome,
    _hit_ids,
    _is_transient_execution_error,
)
from app.l2.models import ExecutionFact, ExecutionFactStatus, PlanStep


def _run_knowledge(
    ctx: RunContext,
    step: PlanStep,
    facts: dict[str, ExecutionFact],
) -> _StepOutcome:
    started = ctx.clock()
    if step.action == "align_and_traverse":
        return _align_and_traverse(ctx, step, started)
    if step.action == "search_keywords":
        return _search_keywords(ctx, step, started)
    if step.action == "search_vectors":
        return _search_vectors(ctx, step, started)
    if step.action == "verify_and_fetch":
        return _verify_and_fetch(ctx, step, started, facts)
    raise UnsupportedPlanStep(f"知识动作不在白名单内: {step.action}")


def _align_and_traverse(ctx: RunContext, step: PlanStep, started: float) -> _StepOutcome:
    from app.ontology import run_path1

    try:
        result = run_path1(
            _step_query(ctx, step),
            ctx.question_type,
            client=ctx.ontology_client,
            ontology_pack=ctx.ontology_pack,
            object_ids=ctx.object_ids,
        )
        ran = bool(result.get("ran"))
        leaf_ids = [str(item) for item in result.get("leaf_ids") or []]
        fact = _fact(
            ctx,
            step,
            started,
            ExecutionFactStatus.DONE,
            leaf_ids=leaf_ids,
            completed_reason="traversed" if ran else "path_not_applicable",
        )
        return _StepOutcome(fact=fact, ontology=result)
    except Exception:
        fact = _fact(
            ctx,
            step,
            started,
            ExecutionFactStatus.FAILED,
            error_code="ontology_path_failed",
            completed_reason="continued_without_ontology",
        )
        return _StepOutcome(fact=fact, ontology=_empty_ontology(ctx.ontology_client))


def _search_keywords(ctx: RunContext, step: PlanStep, started: float) -> _StepOutcome:
    search = ctx.keyword_search or _default_search("search_keywords")
    try:
        hits = [dict(hit) for hit in search(_step_query(ctx, step), limit=ctx.recall)]
    except Exception as exc:
        if _is_transient_execution_error(exc):
            if isinstance(exc, RetryableExecutionError):
                raise
            raise RetryableExecutionError(
                f"keyword_search_transient: {type(exc).__name__}"
            ) from exc
        fact = _fact(
            ctx,
            step,
            started,
            ExecutionFactStatus.FAILED,
            error_code="keyword_search_failed",
            completed_reason="store_unavailable",
        )
        return _StepOutcome(fact=fact, keyword_hits=[], keyword_error=True)
    fact = _fact(
        ctx,
        step,
        started,
        ExecutionFactStatus.DONE,
        leaf_ids=_hit_ids(hits),
        completed_reason="keyword_hits",
    )
    return _StepOutcome(fact=fact, keyword_hits=hits, keyword_error=False)


def _search_vectors(ctx: RunContext, step: PlanStep, started: float) -> _StepOutcome:
    search = ctx.vector_search or _default_search("search_vectors")
    try:
        hits = [dict(hit) for hit in search(_step_query(ctx, step), limit=ctx.recall)]
    except Exception:
        fact = _fact(
            ctx,
            step,
            started,
            ExecutionFactStatus.FAILED,
            error_code="vector_search_failed",
            completed_reason="continued_without_vector",
        )
        return _StepOutcome(fact=fact, vector_hits=[], vector_ok=False)
    fact = _fact(
        ctx,
        step,
        started,
        ExecutionFactStatus.DONE,
        leaf_ids=_hit_ids(hits),
        completed_reason="vector_hits",
    )
    return _StepOutcome(fact=fact, vector_hits=hits, vector_ok=True)


def _verify_and_fetch(
    ctx: RunContext,
    step: PlanStep,
    started: float,
    facts: dict[str, ExecutionFact],
) -> _StepOutcome:
    leaf_ids: list[str] = []
    seen: set[str] = set()
    for dependency in step.depends_on:
        fact = facts.get(dependency)
        if fact is None:
            continue
        for leaf_id in fact.leaf_ids:
            if leaf_id not in seen:
                seen.add(leaf_id)
                leaf_ids.append(leaf_id)
    if not leaf_ids:
        fact = _fact(
            ctx,
            step,
            started,
            ExecutionFactStatus.DONE,
            completed_reason="no_leaf_ids",
        )
        return _StepOutcome(fact=fact)

    fetch = ctx.fetch_leaves_fn or _default_fetch_leaves
    try:
        rows = fetch(sorted(leaf_ids))
    except Exception as exc:
        if _is_transient_execution_error(exc):
            if isinstance(exc, RetryableExecutionError):
                raise
            raise RetryableExecutionError(
                f"leaf_verification_transient: {type(exc).__name__}"
            ) from exc
        fact = _fact(
            ctx,
            step,
            started,
            ExecutionFactStatus.FAILED,
            error_code="leaf_verification_failed",
            completed_reason="continued_without_verified_leaves",
        )
        return _StepOutcome(fact=fact)
    current = sorted(rows)
    fact = _fact(
        ctx,
        step,
        started,
        ExecutionFactStatus.DONE,
        leaf_ids=current,
        completed_reason="current_leaves",
    )
    return _StepOutcome(fact=fact)


def _step_query(ctx: RunContext, step: PlanStep) -> str:
    return step.query.strip() or ctx.query


def _default_search(name: str) -> Callable[..., Any]:
    from app import retrieval

    return getattr(retrieval, name)


def _default_fetch_leaves(leaf_ids: list[str]) -> dict[str, dict[str, Any]]:
    from app.retrieval import fetch_leaves

    return fetch_leaves(leaf_ids)

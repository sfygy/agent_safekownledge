"""Dependency batching and the parallel retrieval batch with its step timeout."""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError

from app.config import DEFAULT_L2_STEP_TIMEOUT_SECONDS
from app.l2.executor.evidence import _apply, _empty_ontology, _merge_result, _run_control
from app.l2.executor.plan_guard import _assert_supported
from app.l2.executor.step_runners import _run_knowledge
from app.l2.executor.types import (
    PlanExecutionError,
    RetryableExecutionError,
    RunContext,
    _ExecutionState,
    _StepOutcome,
)
from app.l2.models import ExecutionFact, ExecutionFactStatus, PlanStep, StepType, TaskPlan


def _execute_plan(ctx: RunContext, plan: TaskPlan, *, reset: bool) -> None:
    _assert_supported(plan)
    if reset:
        ctx.state = _ExecutionState(ontology=_empty_ontology(ctx.ontology_client))
        ctx.facts = {}
    else:
        ctx.plan_parallelism = max(1, int(plan.constraints.retrieve_parallelism))

    pending = list(plan.steps)
    while pending:
        ready = [
            step
            for step in pending
            if all(dependency in ctx.facts for dependency in step.depends_on)
        ]
        if not ready:
            raise PlanExecutionError("dependency_cycle_or_missing")
        batch = _next_batch(ready)
        for step, outcome in zip(batch, _execute_batch(ctx, batch)):
            _apply(ctx, outcome)
            ctx.facts[step.step_id] = outcome.fact
            pending.remove(step)

    # Rebuild from the final evidence state so a control step that ran
    # before an undeclared knowledge step cannot freeze an incomplete answer.
    ctx.state.result = _merge_result(ctx)


def _execute_batch(ctx: RunContext, batch: list[PlanStep]) -> list[_StepOutcome]:
    for step in batch:
        _emit_start(ctx, step)
    knowledge = [step for step in batch if step.step_type is StepType.KNOWLEDGE]
    control = [step for step in batch if step.step_type is StepType.CONTROL]

    outcomes: dict[str, _StepOutcome] = {}
    if knowledge:
        if len(knowledge) == 1:
            step = knowledge[0]
            outcomes[step.step_id] = _run_knowledge(ctx, step, dict(ctx.facts))
        else:
            snapshot = dict(ctx.facts)
            workers = max(1, min(_parallelism(ctx), len(knowledge)))
            timeout = _step_timeout(ctx)
            pool = ThreadPoolExecutor(max_workers=workers)
            timed_out = False
            try:
                futures = [
                    pool.submit(_run_knowledge, ctx, step, snapshot)
                    for step in knowledge
                ]
                deadline = ctx.clock() + timeout
                for step, future in zip(knowledge, futures):
                    remaining = max(0.0, deadline - ctx.clock())
                    try:
                        outcomes[step.step_id] = future.result(timeout=remaining)
                    except (TimeoutError, FuturesTimeoutError) as exc:
                        timed_out = True
                        for pending_future in futures:
                            pending_future.cancel()
                        raise RetryableExecutionError(f"step_timeout: {step.step_id}") from exc
            finally:
                pool.shutdown(wait=not timed_out, cancel_futures=timed_out)
    for step in control:
        outcomes[step.step_id] = _run_control(ctx, step)

    ordered = [outcomes[step.step_id] for step in batch]
    for step, outcome in zip(batch, ordered):
        _emit_end(ctx, step, outcome.fact)
    return ordered


def _next_batch(ready: list[PlanStep]) -> list[PlanStep]:
    """Return the first ready step plus its consecutive parallel peers.

    Control steps always run alone on the caller's thread, so evidence
    assembly never races with a retrieval worker.
    """

    first = ready[0]
    if first.step_type is StepType.CONTROL or first.parallel_group is None:
        return [first]
    batch = [first]
    for step in ready[1:]:
        if step.step_type is StepType.CONTROL:
            break
        if step.parallel_group != first.parallel_group:
            break
        batch.append(step)
    return batch


def _step_timeout(ctx: RunContext) -> float:
    if ctx.step_timeout_seconds is not None:
        return max(0.001, float(ctx.step_timeout_seconds))
    raw = os.getenv("L2_STEP_TIMEOUT_SECONDS", "").strip()
    if not raw:
        return DEFAULT_L2_STEP_TIMEOUT_SECONDS
    return max(0.001, float(raw))


def _parallelism(ctx: RunContext) -> int:
    if ctx.parallelism is not None:
        return max(1, int(ctx.parallelism))
    return max(1, ctx.plan_parallelism)


def _emit_start(ctx: RunContext, step: PlanStep) -> None:
    if ctx.reporter is None:
        return
    if step.action == "search_keywords":
        ctx.reporter.on_parallel("keyword", "running")
    elif step.action == "search_vectors":
        ctx.reporter.on_parallel("vector", "running")
    elif step.action == "merge_evidence":
        ctx.reporter.on_step_start("evidence", "证据汇总")


def _emit_end(ctx: RunContext, step: PlanStep, fact: ExecutionFact) -> None:
    if ctx.reporter is None:
        return
    failed = fact.status is ExecutionFactStatus.FAILED
    if step.action == "search_keywords":
        ctx.reporter.on_parallel("keyword", "failed" if failed else "done")
    elif step.action == "search_vectors":
        ctx.reporter.on_parallel("vector", "failed" if failed else "done")
    elif step.action == "merge_evidence":
        ctx.reporter.on_step_end("evidence", "证据汇总")

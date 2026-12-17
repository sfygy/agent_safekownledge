"""Execution errors, result types, the per-run context, and hit-row helpers."""

from __future__ import annotations

import time
from concurrent.futures import TimeoutError as FuturesTimeoutError
from dataclasses import dataclass, field
from typing import Any, Callable

from app.l2.models import ExecutionFact, ExecutionFactStatus, TaskPlan
from app.l2.observer import EvidenceObservation
from app.l2.validator import ACTION_PATHS
from app.query import MAX_CITATIONS, _RECALL_FLOOR

# Derive the executor gate from the validator's single action mapping so the
# two gates cannot drift.
KNOWLEDGE_PATH_BY_ACTION: dict[str, str] = {
    action: path for action, path in ACTION_PATHS.items() if path is not None
}
CONTROL_ACTIONS = frozenset(
    action for action, path in ACTION_PATHS.items() if path is None
)


class PlanExecutionError(RuntimeError):
    """A plan cannot be executed as written.

    This is unrecoverable: the caller enters the existing L1 graph and does
    not spend another L2 attempt on the same plan.
    """

    code = "plan_execution_failed"


class RetryableExecutionError(RuntimeError):
    """A transient executor failure that may use one remaining L2 attempt."""

    code = "retryable_execution_failed"


class UnsupportedPlanStep(PlanExecutionError):
    """A step names an action or path outside the three-path contract."""

    code = "unsupported_capability"


def _is_transient_execution_error(exc: BaseException) -> bool:
    """Identify timeouts and transient store/network failures worth retrying."""

    if isinstance(exc, (RetryableExecutionError, TimeoutError, FuturesTimeoutError, ConnectionError)):
        return True
    try:
        from app import db_driver as psycopg

        if isinstance(exc, psycopg.OperationalError):
            return True
        if psycopg.sqlstate(exc) == "57014":
            return True
    except Exception:
        pass
    return False


@dataclass(frozen=True)
class ExecutionOutcome:
    """The L1-shaped answer plus one fact per executed step."""

    result: dict[str, Any]
    facts: tuple[ExecutionFact, ...]
    ontology: dict[str, Any]
    keyword_hits: tuple[dict[str, Any], ...]
    vector_hits: tuple[dict[str, Any], ...]
    vector_ok: bool
    keyword_error: bool
    observations: tuple[EvidenceObservation, ...] = ()
    replan_count: int = 0
    plans: tuple[TaskPlan, ...] = ()

    @property
    def done_steps(self) -> tuple[str, ...]:
        return tuple(
            fact.step_id
            for fact in self.facts
            if fact.status is ExecutionFactStatus.DONE
        )


@dataclass
class _ExecutionState:
    ontology: dict[str, Any] = field(default_factory=dict)
    keyword_hits: list[dict[str, Any]] = field(default_factory=list)
    vector_hits: list[dict[str, Any]] = field(default_factory=list)
    keyword_error: bool = False
    vector_ok: bool = True
    result: dict[str, Any] | None = None


@dataclass
class _StepOutcome:
    fact: ExecutionFact
    ontology: dict[str, Any] | None = None
    keyword_hits: list[dict[str, Any]] | None = None
    vector_hits: list[dict[str, Any]] | None = None
    keyword_error: bool | None = None
    vector_ok: bool | None = None


@dataclass
class RunContext:
    """Injected dependencies plus the mutable state of one plan execution.

    Every run owns a fresh context, so a shared ``PlanExecutor`` never
    interleaves per-run state between request threads. ``fresh`` starts an
    independent run with the same dependencies.
    """

    keyword_search: Callable[..., Any] | None = None
    vector_search: Callable[..., Any] | None = None
    ontology_client: Any = None
    ontology_pack: dict[str, Any] | None = None
    fetch_leaves_fn: Callable[[list[str]], dict[str, dict[str, Any]]] | None = None
    reporter: Any = None
    parallelism: int | None = None
    step_timeout_seconds: float | None = None
    clock: Callable[[], float] = time.monotonic
    state: _ExecutionState = field(default_factory=_ExecutionState)
    facts: dict[str, ExecutionFact] = field(default_factory=dict)
    query: str = ""
    question_type: str | None = None
    object_ids: list[str] = field(default_factory=list)
    limit: int = MAX_CITATIONS
    recall: int = _RECALL_FLOOR
    plan_parallelism: int = 1

    def fresh(self) -> "RunContext":
        return RunContext(
            keyword_search=self.keyword_search,
            vector_search=self.vector_search,
            ontology_client=self.ontology_client,
            ontology_pack=self.ontology_pack,
            fetch_leaves_fn=self.fetch_leaves_fn,
            reporter=self.reporter,
            parallelism=self.parallelism,
            step_timeout_seconds=self.step_timeout_seconds,
            clock=self.clock,
        )


def _configure(
    ctx: RunContext,
    plan: TaskPlan,
    *,
    query: str,
    limit: int,
    recall: int | None,
    question_type: str | None,
    object_ids: list[str] | None,
) -> None:
    ctx.query = query
    ctx.question_type = question_type or plan.question_type
    ctx.object_ids = list(object_ids or [])
    ctx.limit = max(1, min(int(limit), MAX_CITATIONS, plan.constraints.max_citations))
    ctx.recall = int(recall) if recall is not None else max(ctx.limit, _RECALL_FLOOR)
    ctx.plan_parallelism = max(1, int(plan.constraints.retrieve_parallelism))


def _hit_ids(hits: list[dict[str, Any]]) -> list[str]:
    seen: set[str] = set()
    leaf_ids: list[str] = []
    for hit in hits:
        leaf_id = hit.get("leaf_id")
        if not leaf_id:
            continue
        text = str(leaf_id)
        if text not in seen:
            seen.add(text)
            leaf_ids.append(text)
    return leaf_ids


def _dedupe_hits(hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep the first row for each leaf across ordered compound Demands."""

    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for hit in hits:
        leaf_id = hit.get("leaf_id")
        if leaf_id in (None, ""):
            rows.append(dict(hit))
            continue
        key = str(leaf_id)
        if key in seen:
            continue
        seen.add(key)
        rows.append(dict(hit))
    return rows

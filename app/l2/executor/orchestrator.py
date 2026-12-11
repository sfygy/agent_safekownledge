"""``PlanExecutor``: the entry point that turns one validated plan into an answer."""

from __future__ import annotations

import time
from typing import Any, Callable

from app.l2.executor.batch_scheduler import _execute_plan
from app.l2.executor.compound import _run_compound
from app.l2.executor.evidence import _make_outcome
from app.l2.executor.single_demand import _run_single_with_replan
from app.l2.executor.types import ExecutionOutcome, RunContext, _configure
from app.l2.models import TaskPlan
from app.query import MAX_CITATIONS
from app.question_pipeline import QuestionPlan


class PlanExecutor:
    """Run a validated single-demand knowledge plan step by step.

    Search callables and the ontology client are injected so unit tests do not
    need KingbaseES, Milvus, or a remote OAL. Production callers keep the
    current defaults by leaving them unset. Every call builds a fresh run
    context, so a shared executor never interleaves per-run state between
    request threads.
    """

    def __init__(
        self,
        *,
        keyword_search: Callable[..., Any] | None = None,
        vector_search: Callable[..., Any] | None = None,
        ontology_client: Any = None,
        ontology_pack: dict[str, Any] | None = None,
        fetch_leaves_fn: Callable[[list[str]], dict[str, dict[str, Any]]] | None = None,
        reporter: Any = None,
        parallelism: int | None = None,
        step_timeout_seconds: float | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.keyword_search = keyword_search
        self.vector_search = vector_search
        self.ontology_client = ontology_client
        self.ontology_pack = ontology_pack
        self.fetch_leaves_fn = fetch_leaves_fn
        self.reporter = reporter
        self.parallelism = parallelism
        self.step_timeout_seconds = step_timeout_seconds
        self.clock = clock

    def _context(self) -> RunContext:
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

    def run(
        self,
        plan: TaskPlan,
        *,
        query: str,
        limit: int = MAX_CITATIONS,
        recall: int | None = None,
        question_type: str | None = None,
        object_ids: list[str] | None = None,
        question_plan: QuestionPlan | None = None,
        planner: Any = None,
        preflight: Any = None,
    ) -> ExecutionOutcome:
        """Execute the plan in dependency order and return one answer."""

        if question_plan is not None:
            return self.run_task(
                plan,
                query=query,
                question_plan=question_plan,
                planner=planner,
                preflight=preflight,
                limit=limit,
                recall=recall,
                question_type=question_type,
                object_ids=object_ids,
            )
        return self._run(
            plan,
            query=query,
            limit=limit,
            recall=recall,
            question_type=question_type,
            object_ids=object_ids,
        )

    def run_task(
        self,
        plan: TaskPlan,
        *,
        query: str,
        question_plan: QuestionPlan | None = None,
        planner: Any = None,
        preflight: Any = None,
        limit: int = MAX_CITATIONS,
        recall: int | None = None,
        question_type: str | None = None,
        object_ids: list[str] | None = None,
    ) -> ExecutionOutcome:
        """Execute one task, including ordered compound Demands and one replan."""

        if question_plan is None:
            from app.question_pipeline import understand_question

            question_plan = understand_question(query, object_ids, self.ontology_pack)
        if question_plan.route != "knowledge":
            return self._run(
                plan,
                query=query,
                limit=limit,
                recall=recall,
                question_type=question_type,
                object_ids=object_ids,
            )
        if len(question_plan.demands) > 1:
            return _run_compound(
                self._context(),
                plan,
                question_plan=question_plan,
                query=query,
                planner=planner,
                preflight=preflight,
                limit=limit,
                recall=recall,
                object_ids=object_ids,
            )
        return _run_single_with_replan(
            self._context(),
            plan,
            question_plan=question_plan,
            query=query,
            planner=planner,
            preflight=preflight,
            limit=limit,
            recall=recall,
            question_type=question_type,
            object_ids=object_ids,
        )

    def _run(
        self,
        plan: TaskPlan,
        *,
        query: str,
        limit: int = MAX_CITATIONS,
        recall: int | None = None,
        question_type: str | None = None,
        object_ids: list[str] | None = None,
    ) -> ExecutionOutcome:
        ctx = self._context()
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
        facts = tuple(ctx.facts[step.step_id] for step in plan.steps if step.step_id in ctx.facts)
        return _make_outcome(ctx, facts=facts, plans=(plan,))


# Short alias for callers that name the component by role.
L2Executor = PlanExecutor

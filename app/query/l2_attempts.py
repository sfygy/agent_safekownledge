"""The L2 attempt loop for one knowledge question.

Try L2 up to the configured budget, then keep the existing degrade paths. A
successful first try publishes one final answer. A retryable failure spends
one more L2 try and still publishes only that later answer. After the budget
is gone, a planning failure keeps the rule plan and an unrecoverable executor
failure enters the existing L1 graph.
"""

from __future__ import annotations

import logging
from typing import Any

from app.query.graph_bridge import _answer_without_l2_plan, _l1_after_executor_failure
from app.query.l2_abort import L2AttemptAborted, RetryableL2Execution, _raise_if_l2_aborted
from app.query.l2_execution import _execute_l2_plan, _l2_executor_enabled
from app.query.l2_planning import _take_l2_plan

logger = logging.getLogger(__name__)


def _l2_planner_enabled(settings: Any) -> bool:
    return settings is not None and bool(getattr(settings, "l2_planner_enabled", False))


def _l2_attempt_budget(settings: Any) -> int:
    """Total L2 tries for one knowledge question.

    ``L2_PLANNER_ATTEMPTS`` defaults to 2: the first try, plus one retry after
    a retryable planner or executor failure. It is not ``L2_REPLAN_BUDGET``.
    """

    return max(1, int(getattr(settings, "planner_attempts", 2) or 1))


def _publish_l2_plan(reporter: Any, plan: Any) -> None:
    """Publish one executable plan. Failed tries call this only for the plan they keep."""

    bind = getattr(reporter, "bind_l2_plan", None)
    if callable(bind):
        bind(plan)


def _answer_knowledge_with_l2_attempts(
    query: str,
    question_plan: Any,
    *,
    limit: int,
    recall: int,
    keyword_search: Any,
    vector_search: Any,
    ontology_client: Any,
    ontology_pack: dict[str, Any] | None,
    object_ids: list[str] | None,
    l1: Any,
    reporter: Any,
    planner: Any,
    settings: Any,
    executor: Any,
) -> dict[str, Any]:
    """Try L2 up to the configured budget, then keep the existing degrade paths.

    A successful first try publishes one final answer. A retryable failure
    spends one more L2 try and still publishes only that later answer. After
    the budget is gone, a planning failure keeps the rule plan and an
    unrecoverable executor failure enters the existing L1 graph.
    """

    remaining = _l2_attempt_budget(settings)
    path_bound = False
    while remaining > 0:
        _raise_if_l2_aborted(reporter)
        try:
            planned = _take_l2_plan(
                query,
                question_plan,
                object_ids=object_ids,
                ontology_pack=ontology_pack,
                planner=planner,
                settings=settings,
                attempt_limit=remaining,
                reporter=reporter,
            )
        except L2AttemptAborted:
            raise
        except Exception:
            logger.warning(
                "L2 planning or plan publication failed, continuing with the L1 answer path",
                exc_info=True,
            )
            planned = None
        if planned is None:
            break
        task_plan, preflight, used = planned
        remaining = max(0, remaining - max(1, int(used)))
        try:
            _publish_l2_plan(reporter, task_plan)
            if not path_bound:
                reporter.bind_plan(question_plan)
                path_bound = True
        except L2AttemptAborted:
            raise
        except Exception:
            logger.warning(
                "L2 planning or plan publication failed, continuing with the L1 answer path",
                exc_info=True,
            )
            break
        compound_l2_available = executor is None or callable(getattr(executor, "run_task", None))
        if not _l2_executor_enabled(settings) or (
            len(question_plan.demands) > 1 and not compound_l2_available
        ):
            return _answer_without_l2_plan(
                query,
                question_plan,
                limit=limit,
                recall=recall,
                keyword_search=keyword_search,
                vector_search=vector_search,
                ontology_client=ontology_client,
                ontology_pack=ontology_pack,
                object_ids=object_ids,
                l1=l1,
            )
        try:
            _raise_if_l2_aborted(reporter)
            return _execute_l2_plan(
                query,
                task_plan,
                question_plan=question_plan,
                planner=planner,
                preflight=preflight,
                settings=settings,
                question_type=question_plan.demands[0].question_type if question_plan.demands else None,
                limit=limit,
                recall=recall,
                keyword_search=keyword_search,
                vector_search=vector_search,
                ontology_client=ontology_client,
                ontology_pack=ontology_pack,
                object_ids=object_ids,
                l1=l1,
                executor=executor,
            )
        except RetryableL2Execution:
            _raise_if_l2_aborted(reporter)
            if remaining <= 0:
                return _l1_after_executor_failure(
                    query,
                    question_plan,
                    limit=limit,
                    recall=recall,
                    keyword_search=keyword_search,
                    vector_search=vector_search,
                    ontology_client=ontology_client,
                    ontology_pack=ontology_pack,
                    object_ids=object_ids,
                    l1=l1,
                )
            continue
    if not path_bound:
        reporter.bind_plan(question_plan)
    return _answer_without_l2_plan(
        query,
        question_plan,
        limit=limit,
        recall=recall,
        keyword_search=keyword_search,
        vector_search=vector_search,
        ontology_client=ontology_client,
        ontology_pack=ontology_pack,
        object_ids=object_ids,
        l1=l1,
    )

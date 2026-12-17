"""Run a published L2 plan, with one retry signal and one L1 fallback.

A timeout or an explicit transient executor failure is retryable and spends
one remaining L2 attempt. A plan that cannot be run as written, and any
other failure, goes straight to the existing L1 graph.
"""

from __future__ import annotations

import logging
from typing import Any

from app.query.graph_bridge import _l1_after_executor_failure
from app.query.l2_abort import L2AttemptAborted, RetryableL2Execution, _l2_aborted

logger = logging.getLogger(__name__)


def _l2_executor_enabled(settings: Any) -> bool:
    """Whether a published plan should drive retrieval instead of the L1 graph."""

    if settings is None:
        return False
    return bool(getattr(settings, "l2_executor_enabled", False))


def _execute_l2_plan(
    query: str,
    task_plan: Any,
    *,
    question_plan: Any = None,
    planner: Any = None,
    preflight: Any = None,
    settings: Any = None,
    question_type: str | None,
    limit: int,
    recall: int,
    keyword_search: Any,
    vector_search: Any,
    ontology_client: Any,
    ontology_pack: dict[str, Any] | None,
    object_ids: list[str] | None,
    l1: Any,
    executor: Any = None,
) -> dict[str, Any]:
    """Run the validated plan, falling back once to the L1 graph on failure."""

    try:
        from app.l2.executor import PlanExecutor

        runner = executor
        if runner is None:
            runner = PlanExecutor(
                keyword_search=keyword_search,
                vector_search=vector_search,
                ontology_client=ontology_client,
                ontology_pack=ontology_pack,
                reporter=l1,
                step_timeout_seconds=getattr(settings, "l2_step_timeout_seconds", None),
            )
        if planner is None and settings is not None:
            from app.l2.planner import L2Planner

            planner = L2Planner(settings=settings)
        kwargs = {
            "query": query,
            "limit": limit,
            "recall": recall,
            "question_type": question_type,
            "object_ids": object_ids,
        }
        if callable(getattr(runner, "run_task", None)):
            outcome = runner.run_task(
                task_plan,
                question_plan=question_plan,
                planner=planner,
                preflight=preflight,
                **kwargs,
            )
        elif hasattr(runner, "run"):
            outcome = runner.run(task_plan, **kwargs)
        else:
            outcome = runner(task_plan, **kwargs)
        result = getattr(outcome, "result", outcome)
        if isinstance(result, dict):
            return result
        logger.warning("L2 executor returned no result")
        raise RetryableL2Execution("executor returned no result")
    except (RetryableL2Execution, L2AttemptAborted):
        raise
    except Exception as exc:
        if _l2_aborted(l1):
            raise L2AttemptAborted("task is no longer working") from exc
        if _execution_failure_is_retryable(exc):
            logger.warning("L2 executor failed with a retryable error", exc_info=True)
            raise RetryableL2Execution(str(exc)) from exc
        logger.warning("L2 executor failed, falling back to the L1 graph", exc_info=True)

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


def _execution_failure_is_retryable(exc: BaseException) -> bool:
    """Retry timeouts and explicit transient executor failures.

    ``PlanExecutionError`` means the plan cannot be run as written. That stays
    on the existing L1 graph and does not spend another L2 attempt.
    """

    from app.l2.executor import PlanExecutionError, RetryableExecutionError

    if isinstance(exc, RetryableExecutionError):
        return True
    if isinstance(exc, PlanExecutionError):
        return False
    return isinstance(exc, (TimeoutError, OSError))

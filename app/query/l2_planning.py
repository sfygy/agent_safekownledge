"""Take one executable L2 plan: built-in planner, injected double, or rule fallback.

The built-in planner spends ``attempt_limit`` inside one call and checks
cancellation before each provider call. An injected double is called once per
try. Nothing is published here: the caller accepts the plan first, so a
failed try does not become another final result.
"""

from __future__ import annotations

import inspect
import logging
from typing import Any

from app.query.l2_abort import L2AttemptAborted, _l2_aborted, _raise_if_l2_aborted
from app.query.l2_plan_parse import _build_l2_fallback, _coerce_l2_plan

logger = logging.getLogger(__name__)


def _provider_owns_attempt_budget(provider: Any) -> bool:
    return _plan_accepts(provider, "attempt_limit")


def _plan_accepts(provider: Any, name: str) -> bool:
    target = getattr(provider, "plan", None)
    if not callable(target):
        return False
    try:
        parameter = inspect.signature(target).parameters.get(name)
    except (TypeError, ValueError):
        return False
    if parameter is None:
        return False
    return parameter.kind in {
        inspect.Parameter.POSITIONAL_OR_KEYWORD,
        inspect.Parameter.KEYWORD_ONLY,
    }


def _call_planner(
    provider: Any,
    query: str,
    question_plan: Any,
    preflight: Any,
    ontology_pack: dict[str, Any] | None,
    attempt_limit: int | None,
    abort: Any = None,
) -> Any:
    if hasattr(provider, "plan"):
        kwargs: dict[str, Any] = {"ontology_pack": ontology_pack}
        if attempt_limit is not None and _provider_owns_attempt_budget(provider):
            kwargs["attempt_limit"] = attempt_limit
        if abort is not None and _plan_accepts(provider, "abort"):
            kwargs["abort"] = abort
        return provider.plan(query, question_plan, preflight, **kwargs)
    return provider(query, question_plan, preflight)


def _rule_plan_or_none(question_plan: Any, settings: Any, query: str, reason: str) -> Any:
    try:
        return _build_l2_fallback(question_plan, settings, query, reason)
    except Exception:
        logger.warning("L2 rule plan could not be built", exc_info=True)
        return None


def _take_l2_plan(
    query: str,
    question_plan: Any,
    *,
    object_ids: list[str] | None,
    ontology_pack: dict[str, Any] | None,
    planner: Any,
    settings: Any,
    attempt_limit: int,
    reporter: Any,
) -> tuple[Any, Any, int] | None:
    """Return one executable plan and how many tries it consumed.

    The built-in planner spends ``attempt_limit`` inside one call and checks
    cancellation before each provider call. An injected double is called once
    per try. Nothing is published until the caller accepts the plan, so a
    failed try does not become another final result.
    """

    from app.l2.planner import L2Planner, PlannerAborted
    from app.query import preflight_query

    preflight = preflight_query(query, object_ids, ontology_pack)
    provider = planner or L2Planner(settings=settings)
    if _provider_owns_attempt_budget(provider):
        try:
            result = _call_planner(
                provider,
                query,
                question_plan,
                preflight,
                ontology_pack,
                attempt_limit,
                abort=lambda: _l2_aborted(reporter),
            )
        except PlannerAborted:
            raise L2AttemptAborted("task is no longer working") from None
        except Exception:
            logger.warning("L2 Planner call failed, using the rule fallback", exc_info=True)
            plan = _rule_plan_or_none(question_plan, settings, query, "planner_unavailable")
            if plan is None:
                return None
            return plan, preflight, attempt_limit
        used = max(1, int(getattr(result, "attempts_used", 1) or 1))
        plan, reason = _coerce_l2_plan(result, question_plan, settings)
        if plan is None:
            plan = _rule_plan_or_none(question_plan, settings, query, reason)
            if plan is None:
                return None
            return plan, preflight, attempt_limit
        return plan, preflight, min(used, attempt_limit)

    used = 0
    last_reason = "planner_unavailable"
    while used < attempt_limit:
        _raise_if_l2_aborted(reporter)
        try:
            result = _call_planner(
                provider,
                query,
                question_plan,
                preflight,
                ontology_pack,
                None,
            )
        except Exception:
            logger.warning("L2 Planner call failed, using the rule fallback", exc_info=True)
            used += 1
            last_reason = "planner_unavailable"
            continue
        used += max(1, int(getattr(result, "attempts_used", 1) or 1))
        plan, reason = _coerce_l2_plan(result, question_plan, settings)
        if plan is None:
            last_reason = reason
            continue
        return plan, preflight, min(used, attempt_limit)
    plan = _rule_plan_or_none(question_plan, settings, query, last_reason)
    if plan is None:
        return None
    return plan, preflight, attempt_limit

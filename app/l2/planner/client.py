"""Planner provider transport: send one completion, read back one plan."""

from __future__ import annotations

import inspect
import json
import urllib.request
from collections.abc import Callable, Mapping
from typing import Any

from app.config import Settings
from app.l2.models import TaskPlan
from app.l2.planner.result import PlannerUnavailable
from app.l2.validator import PlanValidationError, ValidationIssue, parse_task_plan
from app.question_pipeline import QuestionPlan


def _call_target(target: Callable[..., Any], messages: list[dict[str, str]], timeout: int) -> Any:
    try:
        signature = inspect.signature(target)
    except (TypeError, ValueError):
        signature = None
    if signature is not None:
        parameters = signature.parameters
        positional = [
            parameter
            for parameter in parameters.values()
            if parameter.kind
            in {inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD}
        ]
        accepts_timeout = "timeout" in parameters or any(
            parameter.kind is inspect.Parameter.VAR_KEYWORD for parameter in parameters.values()
        )
        message_parameter = next(
            (
                name
                for name in ("messages", "prompt", "request")
                if name in parameters
                and parameters[name].kind is inspect.Parameter.KEYWORD_ONLY
            ),
            None,
        )
        accepts_var_keyword = any(
            parameter.kind is inspect.Parameter.VAR_KEYWORD
            for parameter in parameters.values()
        )
        if not positional and (message_parameter is not None or accepts_var_keyword):
            kwargs: dict[str, Any] = {message_parameter or "messages": messages}
            if accepts_timeout:
                kwargs["timeout"] = timeout
            return target(**kwargs)
        if accepts_timeout:
            return target(messages, timeout=timeout)
        return target(messages)
    return target(messages, timeout=timeout)


def _http_complete(settings: Settings, messages: list[dict[str, str]]) -> Any:
    url = settings.llm_base_url.rstrip("/") + "/chat/completions"
    payload = json.dumps(
        {
            "model": settings.planner_model,
            "messages": messages,
            "temperature": 0,
            "response_format": {"type": "json_object"},
        },
        ensure_ascii=False,
    ).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Authorization": f"Bearer {settings.llm_api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=settings.planner_timeout_seconds) as response:
        body = json.loads(response.read().decode("utf-8"))
    return _extract_content(body)


def _extract_content(value: Any) -> Any:
    if isinstance(value, Mapping):
        if "choices" in value:
            choices = value.get("choices")
            if not isinstance(choices, list) or not choices:
                raise PlannerUnavailable("planner response has no choices")
            message = choices[0].get("message") if isinstance(choices[0], Mapping) else None
            if isinstance(message, Mapping):
                return message.get("content")
        if "plan" in value and isinstance(value["plan"], Mapping):
            return value["plan"]
    return value


def _interpret_response(
    raw: Any,
    question_plan: QuestionPlan,
    *,
    max_steps_per_demand: int,
    max_steps_per_task: int,
    replan_budget: int,
    retrieve_parallelism: int,
    planner_attempts: int,
) -> tuple[TaskPlan | None, str, tuple[ValidationIssue, ...]]:
    """Turn one provider response into a validated plan, or say why it failed.

    The returned reason and issues are what the loop reports to the caller
    when every attempt has been spent.
    """

    try:
        raw = _extract_content(raw)
    except PlannerUnavailable:
        return None, "planner_unavailable", ()
    if _output_is_empty(raw):
        return None, "planner_invalid_json", ()
    try:
        parsed = parse_task_plan(
            raw,
            question_plan=question_plan,
            max_steps_per_demand=max_steps_per_demand,
            max_steps_per_task=max_steps_per_task,
            replan_budget=replan_budget,
            retrieve_parallelism=retrieve_parallelism,
            planner_attempts=planner_attempts,
        )
    except PlanValidationError as exc:
        return None, _fallback_reason(exc), exc.issues
    return parsed, "", ()


def _abort_requested(abort: Callable[[], bool] | None) -> bool:
    return callable(abort) and bool(abort())


def _output_is_empty(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str) and value.strip() == "":
        return True
    return False


def _fallback_reason(error: PlanValidationError) -> str:
    mapping = {
        "invalid_json": "planner_invalid_json",
        "schema_invalid": "plan_validation_failed",
        "schema_missing": "planner_invalid_json",
        "required_path_missing": "required_path_missing",
        "illegal_action": "unsupported_capability",
        "path_not_allowed": "unsupported_capability",
        "unsupported_capability": "unsupported_capability",
    }
    return mapping.get(error.code, "plan_validation_failed")

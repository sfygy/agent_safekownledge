"""Gate L2-C Planner provider, parsing, and deterministic fallback."""

from __future__ import annotations

import inspect
import json
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from app.config import Settings, load_settings
from app.l2.models import PlanSource, TaskPlan
from app.l2.prompts import planner_messages, planner_request
from app.l2.validator import (
    PlanValidationError,
    ValidationIssue,
    build_rule_fallback_plan,
    parse_task_plan,
)
from app.question_pipeline import QuestionPlan
from app.query import Preflight


class PlannerUnavailable(RuntimeError):
    """The configured Planner provider cannot be reached or used."""


class PlannerAborted(RuntimeError):
    """The caller stopped this loop before another provider call."""


class PlannerClient(Protocol):
    def complete(self, messages: list[dict[str, str]], *, timeout: int) -> Any: ...


@dataclass(frozen=True)
class PlannerResult:
    plan: TaskPlan | None
    source: str
    fallback_reason: str | None = None
    issues: tuple[ValidationIssue, ...] = ()
    attempts_used: int = 1

    @property
    def plan_source(self) -> str:
        return self.source

    @property
    def used_fallback(self) -> bool:
        return self.source == PlanSource.RULE_FALLBACK.value


class L2Planner:
    """Call the provider up to ``planner_attempts`` times, then use a rule plan.

    ``L2_PLANNER_ATTEMPTS`` is the total number of tries, not an extra count
    piled on top of a hidden first call. The default 2 is the first try plus
    one retry. Call exceptions, empty output, invalid JSON, and plan
    validation failures all consume that budget. An ``abort`` callback that
    returns true stops the loop before the next provider call and does not
    build a rule plan. ``replan_budget`` is not this retry; it only
    supplements a plan after evidence is short.
    """

    def __init__(self, client: Any = None, *, settings: Settings | None = None) -> None:
        self.client = client
        self.settings = settings or load_settings()

    def plan(
        self,
        query: str,
        question_plan: QuestionPlan,
        preflight: Preflight,
        *,
        ontology_pack: dict[str, Any] | None = None,
        prior_results: dict[str, Any] | None = None,
        attempt_limit: int | None = None,
        abort: Callable[[], bool] | None = None,
    ) -> PlannerResult:
        settings = self.settings
        max_steps_per_demand = int(getattr(settings, "l2_max_steps_per_demand", 8))
        max_steps_per_task = int(getattr(settings, "l2_max_steps_per_task", 16))
        replan_budget = int(getattr(settings, "l2_replan_budget", 1))
        retrieve_parallelism = int(getattr(settings, "l2_retrieve_parallelism", 2))
        configured_attempts = max(1, int(getattr(settings, "planner_attempts", 2)))
        if attempt_limit is None:
            planner_attempts = configured_attempts
        else:
            # attempt_limit is how many tries this call may still spend.
            # The plan's own planner_attempts cap stays at the configured total.
            planner_attempts = max(1, min(configured_attempts, int(attempt_limit)))
        if question_plan.route != "knowledge" or preflight.route != "knowledge":
            return PlannerResult(None, "bypassed", "route_bypass", attempts_used=0)
        if not bool(getattr(settings, "l2_planner_enabled", False)):
            return self._fallback(question_plan, "feature_disabled", query, attempts_used=0)

        request = planner_request(
            query,
            question_plan,
            preflight,
            ontology_pack=ontology_pack,
            prior_results=prior_results,
            max_steps_per_demand=max_steps_per_demand,
            max_steps_per_task=max_steps_per_task,
            replan_budget=replan_budget,
            retrieve_parallelism=retrieve_parallelism,
            planner_attempts=configured_attempts,
        )
        messages = planner_messages(request)
        last_reason = "planner_unavailable"
        last_issues: tuple[ValidationIssue, ...] = ()
        for attempt in range(1, planner_attempts + 1):
            if _abort_requested(abort):
                raise PlannerAborted("planner retry stopped")
            try:
                raw = self._complete(messages)
            except Exception:
                last_reason = "planner_unavailable"
                last_issues = ()
                continue
            try:
                raw = _extract_content(raw)
            except PlannerUnavailable:
                last_reason = "planner_unavailable"
                last_issues = ()
                continue
            if _output_is_empty(raw):
                last_reason = "planner_invalid_json"
                last_issues = ()
                continue
            try:
                parsed = parse_task_plan(
                    raw,
                    question_plan=question_plan,
                    max_steps_per_demand=max_steps_per_demand,
                    max_steps_per_task=max_steps_per_task,
                    replan_budget=replan_budget,
                    retrieve_parallelism=retrieve_parallelism,
                    planner_attempts=configured_attempts,
                )
            except PlanValidationError as exc:
                last_reason = _fallback_reason(exc)
                last_issues = exc.issues
                continue
            return PlannerResult(
                parsed,
                parsed.plan_source.value,
                issues=(),
                attempts_used=attempt,
            )
        return self._fallback(
            question_plan,
            last_reason,
            query,
            issues=last_issues,
            attempts_used=planner_attempts,
        )

    def replan(
        self,
        query: str,
        question_plan: QuestionPlan,
        preflight: Preflight,
        *,
        ontology_pack: dict[str, Any] | None = None,
        prior_results: dict[str, Any] | None = None,
        observation: Any = None,
    ) -> PlannerResult:
        """Request one supplemental plan using the observed evidence gap."""

        result = self.plan(
            query,
            question_plan,
            preflight,
            ontology_pack=ontology_pack,
            prior_results=prior_results,
        )
        if result.plan is None:
            return result
        constraints = result.plan.constraints.model_copy(update={"replan_count": 1})
        plan = result.plan.model_copy(update={"constraints": constraints})
        return PlannerResult(
            plan,
            plan.plan_source.value,
            result.fallback_reason,
            result.issues,
            result.attempts_used,
        )

    def _complete(self, messages: list[dict[str, str]]) -> Any:
        client = self.client
        if client is not None:
            target = getattr(client, "complete", client)
            return _call_target(
                target,
                messages,
                int(getattr(self.settings, "planner_timeout_seconds", 30)),
            )
        configured = getattr(self.settings, "l2_planner_configured", None)
        if configured is None:
            configured = bool(
                getattr(self.settings, "l2_planner_enabled", False)
                and getattr(self.settings, "planner_provider", "")
                and getattr(self.settings, "planner_model", "")
            )
        if not configured:
            raise PlannerUnavailable("planner provider is not configured")
        return _http_complete(self.settings, messages)

    def _fallback(
        self,
        question_plan: QuestionPlan,
        reason: str,
        query: str,
        *,
        issues: tuple[ValidationIssue, ...] = (),
        attempts_used: int = 1,
    ) -> PlannerResult:
        plan = build_rule_fallback_plan(
            question_plan,
            plan_id="rule-fallback",
            fallback_reason=reason,
            goal=query,
            max_steps_per_demand=int(getattr(self.settings, "l2_max_steps_per_demand", 8)),
            max_steps_per_task=int(getattr(self.settings, "l2_max_steps_per_task", 16)),
            replan_budget=int(getattr(self.settings, "l2_replan_budget", 1)),
            retrieve_parallelism=int(getattr(self.settings, "l2_retrieve_parallelism", 2)),
            planner_attempts=max(1, int(getattr(self.settings, "planner_attempts", 2))),
        )
        return PlannerResult(
            plan,
            PlanSource.RULE_FALLBACK.value,
            reason,
            issues,
            attempts_used,
        )


Planner = L2Planner


def plan_question(
    query: str,
    question_plan: QuestionPlan,
    preflight: Preflight,
    *,
    client: Any = None,
    settings: Settings | None = None,
    ontology_pack: dict[str, Any] | None = None,
    prior_results: dict[str, Any] | None = None,
) -> PlannerResult:
    """Functional entry point used by tests and the answer path."""

    return L2Planner(client, settings=settings).plan(
        query,
        question_plan,
        preflight,
        ontology_pack=ontology_pack,
        prior_results=prior_results,
    )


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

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


class PlannerClient(Protocol):
    def complete(self, messages: list[dict[str, str]], *, timeout: int) -> Any: ...


@dataclass(frozen=True)
class PlannerResult:
    plan: TaskPlan | None
    source: str
    fallback_reason: str | None = None
    issues: tuple[ValidationIssue, ...] = ()

    @property
    def plan_source(self) -> str:
        return self.source

    @property
    def used_fallback(self) -> bool:
        return self.source == PlanSource.RULE_FALLBACK.value


class L2Planner:
    """Call one provider attempt and always return an executable plan."""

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
    ) -> PlannerResult:
        settings = self.settings
        max_steps_per_demand = int(getattr(settings, "l2_max_steps_per_demand", 8))
        max_steps_per_task = int(getattr(settings, "l2_max_steps_per_task", 16))
        replan_budget = int(getattr(settings, "l2_replan_budget", 1))
        retrieve_parallelism = int(getattr(settings, "l2_retrieve_parallelism", 2))
        planner_attempts = max(1, int(getattr(settings, "planner_attempts", 1)))
        if question_plan.route != "knowledge" or preflight.route != "knowledge":
            return PlannerResult(None, "bypassed", "route_bypass")
        if not bool(getattr(settings, "l2_planner_enabled", False)):
            return self._fallback(question_plan, "feature_disabled", query)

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
            planner_attempts=planner_attempts,
        )
        messages = planner_messages(request)
        raw: Any = None
        last_error: Exception | None = None
        for _attempt in range(planner_attempts):
            try:
                raw = self._complete(messages)
                last_error = None
                break
            except Exception as exc:
                last_error = exc
        if last_error is not None:
            return self._fallback(question_plan, "planner_unavailable", query)
        try:
            raw = _extract_content(raw)
        except PlannerUnavailable:
            return self._fallback(question_plan, "planner_unavailable", query)
        if raw is None or raw == "":
            return self._fallback(question_plan, "planner_invalid_json", query)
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
            reason = _fallback_reason(exc)
            return self._fallback(question_plan, reason, query, issues=exc.issues)
        return PlannerResult(parsed, parsed.plan_source.value, issues=())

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
            planner_attempts=max(1, int(getattr(self.settings, "planner_attempts", 1))),
        )
        return PlannerResult(plan, PlanSource.RULE_FALLBACK.value, reason, issues)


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

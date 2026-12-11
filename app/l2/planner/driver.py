"""The Planner attempt loop: call the provider, validate, else use a rule plan."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.config import Settings, load_settings
from app.l2.models import PlanSource
from app.l2.planner.client import (
    _abort_requested,
    _call_target,
    _http_complete,
    _interpret_response,
)
from app.l2.planner.result import PlannerAborted, PlannerResult, PlannerUnavailable
from app.l2.prompts import planner_messages, planner_request
from app.l2.validator import ValidationIssue, build_rule_fallback_plan
from app.question_pipeline import QuestionPlan
from app.query import Preflight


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
            parsed, last_reason, last_issues = _interpret_response(
                raw,
                question_plan,
                max_steps_per_demand=max_steps_per_demand,
                max_steps_per_task=max_steps_per_task,
                replan_budget=replan_budget,
                retrieve_parallelism=retrieve_parallelism,
                planner_attempts=configured_attempts,
            )
            if parsed is None:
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

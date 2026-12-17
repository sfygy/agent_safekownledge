"""Planner contract types: the provider protocol, results, and loop errors."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from app.l2.models import PlanSource, TaskPlan
from app.l2.validator import ValidationIssue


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

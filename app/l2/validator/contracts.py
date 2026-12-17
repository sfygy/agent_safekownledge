"""Validator vocabulary: allowed capabilities, budgets, and result types."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from app.l2.models import TaskPlan

ALLOWED_PATHS = frozenset({"ontology", "relation", "vector"})

# Every action is mapped to one existing code boundary. ``None`` denotes an
# orchestration action that has no knowledge path of its own.
ACTION_PATHS: dict[str, str | None] = {
    "align_and_traverse": "ontology",
    "search_keywords": "relation",
    "search_vectors": "vector",
    "verify_and_fetch": "relation",
    "merge_evidence": None,
    "generate_answer": None,
}

KNOWLEDGE_ACTIONS = frozenset(
    action for action, path in ACTION_PATHS.items() if path is not None
)
CONTROL_ACTIONS = frozenset(
    action for action, path in ACTION_PATHS.items() if path is None
)
DEFAULT_MAX_STEPS_PER_DEMAND = 8
DEFAULT_MAX_STEPS_PER_TASK = 16
DEFAULT_MAX_CITATIONS = 5
DEFAULT_REPLAN_BUDGET = 1
DEFAULT_RETRIEVE_PARALLELISM = 2
DEFAULT_PLANNER_ATTEMPTS = 1

_FORBIDDEN_QUERY = re.compile(
    r"(?i)(?:\bselect\b|\binsert\b|\bupdate\b|\bdelete\b|\bdrop\b|\btruncate\b|\bmerge\b|\bcypher\b|\bgremlin\b|\btool_call\b|\bdelegate_to\b|https?://)"
)
_EVIDENCE_MODES = frozenset({"recall_only", "required", "optional"})


@dataclass(frozen=True)
class ValidationIssue:
    code: str
    message: str
    step_id: str | None = None


@dataclass(frozen=True)
class PlanCheck:
    valid: bool
    plan: TaskPlan | None
    errors: tuple[ValidationIssue, ...] = ()

    @property
    def issues(self) -> tuple[ValidationIssue, ...]:
        return self.errors


class PlanValidationError(ValueError):
    """A planner output cannot be sent to an executor."""

    def __init__(self, code: str, message: str, *, issues: Iterable[ValidationIssue] = ()) -> None:
        self.code = code
        self.issues = tuple(issues)
        if not self.issues:
            self.issues = (ValidationIssue(code, message),)
        super().__init__(message)

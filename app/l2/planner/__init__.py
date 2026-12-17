"""Gate L2-C Planner provider, parsing, and deterministic fallback.

``result`` holds the provider protocol and result types, ``client`` sends one
completion and reads back one plan, and ``driver`` runs the attempt loop and
falls back to the rule plan. ``app.l2.planner.L2Planner`` stays the import and
patch target for callers and tests; the client helpers stay importable here
for callers that used the single-module layout.
"""

from typing import Any

from app.config import Settings
from app.l2.planner.client import (
    _abort_requested,
    _call_target,
    _extract_content,
    _fallback_reason,
    _http_complete,
    _interpret_response,
    _output_is_empty,
)
from app.l2.planner.driver import L2Planner, Planner
from app.l2.planner.result import (
    PlannerAborted,
    PlannerClient,
    PlannerResult,
    PlannerUnavailable,
)
from app.question_pipeline import QuestionPlan
from app.query import Preflight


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


__all__ = [
    "L2Planner",
    "Planner",
    "PlannerAborted",
    "PlannerClient",
    "PlannerResult",
    "PlannerUnavailable",
    "plan_question",
]

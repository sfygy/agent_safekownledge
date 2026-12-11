"""Deterministic validation for L2 plans.

The validator is the trust boundary between planner output and execution. It
does not infer a question type, call an LLM, or access a retrieval backend.
When a ``QuestionPlan`` is supplied, its path decisions are authoritative.
The ``constraints.required_paths`` field remains a display summary for a
single plan and cannot loosen those decisions.

``contracts`` holds the allowed capabilities and result types, ``parser``
turns raw output into a validated plan, ``structure_checks`` and
``semantic_checks`` hold the rules, ``gate`` makes the caller-facing
decision, and ``fallback_plan`` / ``replan_plan`` build the deterministic
plans used when the planner output is unusable.

The private helpers stay importable from ``app.l2.validator`` for tests and
scripts that used the single-module layout.
"""

from app.l2.validator.contracts import (
    ACTION_PATHS,
    ALLOWED_PATHS,
    CONTROL_ACTIONS,
    DEFAULT_MAX_CITATIONS,
    DEFAULT_MAX_STEPS_PER_DEMAND,
    DEFAULT_MAX_STEPS_PER_TASK,
    DEFAULT_PLANNER_ATTEMPTS,
    DEFAULT_REPLAN_BUDGET,
    DEFAULT_RETRIEVE_PARALLELISM,
    KNOWLEDGE_ACTIONS,
    PlanCheck,
    PlanValidationError,
    ValidationIssue,
    _EVIDENCE_MODES,
    _FORBIDDEN_QUERY,
)
from app.l2.validator.fallback_plan import (
    build_l1_fallback_plan,
    build_rule_fallback_plan,
)
from app.l2.validator.gate import check_plan, validate_or_fallback
from app.l2.validator.parser import (
    _format_validation_error,
    _unwrap_task_plan_payload,
    parse_task_plan,
    validate_plan,
)
from app.l2.validator.plan_steps import (
    _bounded_text,
    _demand_retrieval_steps,
    _fallback_goal,
)
from app.l2.validator.replan_plan import build_rule_replan_plan
from app.l2.validator.semantic_checks import (
    _paths_for_demand,
    _validate_budgets,
    _validate_question_type,
    _validate_required_paths,
    _validate_semantics,
)
from app.l2.validator.structure_checks import (
    _has_cycle,
    _validate_demands,
    _validate_dependencies,
    _validate_queries,
    _validate_step_types,
)

__all__ = [
    "ACTION_PATHS",
    "ALLOWED_PATHS",
    "CONTROL_ACTIONS",
    "DEFAULT_MAX_CITATIONS",
    "DEFAULT_MAX_STEPS_PER_DEMAND",
    "DEFAULT_MAX_STEPS_PER_TASK",
    "DEFAULT_PLANNER_ATTEMPTS",
    "DEFAULT_REPLAN_BUDGET",
    "DEFAULT_RETRIEVE_PARALLELISM",
    "KNOWLEDGE_ACTIONS",
    "PlanCheck",
    "PlanValidationError",
    "ValidationIssue",
    "build_l1_fallback_plan",
    "build_rule_fallback_plan",
    "build_rule_replan_plan",
    "check_plan",
    "parse_task_plan",
    "validate_or_fallback",
    "validate_plan",
]

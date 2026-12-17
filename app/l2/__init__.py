"""L2 autonomous planning contracts and validation.

The first L2 gate owns the plan contract and its deterministic validator. It
does not call an LLM or a retrieval backend. Later execution code can consume
the validated models without having to re-interpret planner output.
"""

from app.l2.models import (
    EXECUTION_FACT_SCHEMA,
    TASK_PLAN_SCHEMA,
    ExecutionFact,
    ExecutionFactStatus,
    PlanConstraints,
    PlanSource,
    PlanStep,
    StepState,
    StepType,
    TaskPlan,
    plan_artifact_payload,
    task_plan_artifact_payload,
    task_plan_payload,
)
from app.l2.planner import (
    L2Planner,
    Planner,
    PlannerResult,
    PlannerUnavailable,
    plan_question,
)
from app.l2.prompts import PLANNER_PROMPT_VERSION, planner_messages, planner_request, planner_system_prompt
from app.l2.executor import (
    KNOWLEDGE_PATH_BY_ACTION,
    ExecutionOutcome,
    L2Executor,
    PlanExecutionError,
    PlanExecutor,
    RetryableExecutionError,
    UnsupportedPlanStep,
)
from app.l2.observer import EvidenceObservation, EvidenceObserver, observe_evidence
from app.l2.validator import (
    ALLOWED_PATHS,
    ACTION_PATHS,
    PlanCheck,
    PlanValidationError,
    ValidationIssue,
    build_rule_fallback_plan,
    build_rule_replan_plan,
    build_l1_fallback_plan,
    check_plan,
    parse_task_plan,
    validate_or_fallback,
    validate_plan,
)

__all__ = [
    "ALLOWED_PATHS",
    "ACTION_PATHS",
    "EXECUTION_FACT_SCHEMA",
    "KNOWLEDGE_PATH_BY_ACTION",
    "TASK_PLAN_SCHEMA",
    "ExecutionFact",
    "ExecutionFactStatus",
    "ExecutionOutcome",
    "EvidenceObservation",
    "EvidenceObserver",
    "L2Executor",
    "PlanConstraints",
    "PlanCheck",
    "PlanExecutionError",
    "PlanExecutor",
    "RetryableExecutionError",
    "PlanSource",
    "PlanStep",
    "PlanValidationError",
    "Planner",
    "PlannerResult",
    "PlannerUnavailable",
    "L2Planner",
    "PLANNER_PROMPT_VERSION",
    "StepState",
    "StepType",
    "TaskPlan",
    "UnsupportedPlanStep",
    "ValidationIssue",
    "build_l1_fallback_plan",
    "build_rule_fallback_plan",
    "build_rule_replan_plan",
    "check_plan",
    "parse_task_plan",
    "observe_evidence",
    "plan_question",
    "plan_artifact_payload",
    "planner_messages",
    "planner_request",
    "planner_system_prompt",
    "task_plan_artifact_payload",
    "task_plan_payload",
    "validate_or_fallback",
    "validate_plan",
]

"""Gate L2-D: execute one validated plan over the three knowledge paths.

The executor is a deterministic scheduler, not a second retrieval stack. Every
knowledge action maps to one existing function in ``app.ontology`` or
``app.retrieval``; the two control actions reuse ``app.query``'s evidence and
answer assembly. Any other action is rejected before a step runs.

``orchestrator`` owns ``PlanExecutor``; each run works on a ``RunContext``
built by ``types``. ``plan_guard`` rejects unsupported plans, ``batch_scheduler``
orders and parallelises steps, ``step_runners`` runs one knowledge step,
``evidence`` merges hits into the L1-shaped answer, ``replan`` and
``replan_steps`` build the bounded supplement, and ``single_demand`` /
``compound`` drive one or many Demands.

The module-level helpers below stay importable from ``app.l2.executor`` for
tests and callers that used the single-module layout.
"""

from app.l2.executor.batch_scheduler import (
    _emit_end,
    _emit_start,
    _execute_batch,
    _execute_plan,
    _next_batch,
    _parallelism,
    _step_timeout,
)
from app.l2.executor.compound import (
    _compound_outcome,
    _run_compound,
    _subplan_for_demand,
)
from app.l2.executor.evidence import (
    _apply,
    _empty_ontology,
    _fact,
    _make_outcome,
    _merge_ontology_rows,
    _merge_result,
    _run_control,
)
from app.l2.executor.orchestrator import L2Executor, PlanExecutor
from app.l2.executor.plan_guard import _assert_step_supported, _assert_supported
from app.l2.executor.replan import _make_replan_plan, _request_replan
from app.l2.executor.replan_steps import (
    _coerce_replan_candidate,
    _normalise_replan_steps,
    _remap_plan_demand_index,
)
from app.l2.executor.single_demand import _observe, _run_single_with_replan
from app.l2.executor.step_runners import (
    _align_and_traverse,
    _default_fetch_leaves,
    _default_search,
    _run_knowledge,
    _search_keywords,
    _search_vectors,
    _step_query,
    _verify_and_fetch,
)
from app.l2.executor.types import (
    CONTROL_ACTIONS,
    KNOWLEDGE_PATH_BY_ACTION,
    ExecutionOutcome,
    PlanExecutionError,
    RetryableExecutionError,
    RunContext,
    UnsupportedPlanStep,
    _ExecutionState,
    _StepOutcome,
    _configure,
    _dedupe_hits,
    _hit_ids,
    _is_transient_execution_error,
)

__all__ = [
    "CONTROL_ACTIONS",
    "KNOWLEDGE_PATH_BY_ACTION",
    "ExecutionOutcome",
    "L2Executor",
    "PlanExecutionError",
    "PlanExecutor",
    "RetryableExecutionError",
    "RunContext",
    "UnsupportedPlanStep",
]

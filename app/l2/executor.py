"""Gate L2-D: execute one validated plan over the three knowledge paths.

The executor is a deterministic scheduler, not a second retrieval stack. Every
knowledge action maps to one existing function in ``app.ontology`` or
``app.retrieval``; the two control actions reuse ``app.query``'s evidence and
answer assembly. Any other action is rejected before a step runs.
"""

from __future__ import annotations

import json
import inspect
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from dataclasses import dataclass, field, replace
from typing import Any, Callable

from app.config import DEFAULT_L2_STEP_TIMEOUT_SECONDS

from app.l2.models import (
    ExecutionFact,
    ExecutionFactStatus,
    PlanStep,
    StepType,
    TaskPlan,
)
from app.l2.observer import EvidenceObservation, EvidenceObserver
from app.l2.validator import (
    ACTION_PATHS,
    build_rule_fallback_plan,
    build_rule_replan_plan,
    parse_task_plan,
)
from app.query import (
    MAX_CITATIONS,
    QueryIntent,
    _RECALL_FLOOR,
    _store_failed,
    answer_from_hits,
    filter_vector_hits,
)
from app.question_pipeline import QuestionPlan

logger = logging.getLogger(__name__)

# Derive the executor gate from the validator's single action mapping so the
# two gates cannot drift.
KNOWLEDGE_PATH_BY_ACTION: dict[str, str] = {
    action: path for action, path in ACTION_PATHS.items() if path is not None
}
CONTROL_ACTIONS = frozenset(
    action for action, path in ACTION_PATHS.items() if path is None
)


class PlanExecutionError(RuntimeError):
    """A plan cannot be executed as written.

    This is unrecoverable: the caller enters the existing L1 graph and does
    not spend another L2 attempt on the same plan.
    """

    code = "plan_execution_failed"


class RetryableExecutionError(RuntimeError):
    """A transient executor failure that may use one remaining L2 attempt."""

    code = "retryable_execution_failed"


def _is_transient_execution_error(exc: BaseException) -> bool:
    """Identify timeouts and transient store/network failures worth retrying."""

    if isinstance(exc, (RetryableExecutionError, TimeoutError, FuturesTimeoutError, ConnectionError)):
        return True
    try:
        import psycopg

        if isinstance(exc, psycopg.OperationalError):
            return True
        if isinstance(exc, psycopg.errors.QueryCanceled):
            return True
    except Exception:
        pass
    return False


class UnsupportedPlanStep(PlanExecutionError):
    """A step names an action or path outside the three-path contract."""

    code = "unsupported_capability"


@dataclass(frozen=True)
class ExecutionOutcome:
    """The L1-shaped answer plus one fact per executed step."""

    result: dict[str, Any]
    facts: tuple[ExecutionFact, ...]
    ontology: dict[str, Any]
    keyword_hits: tuple[dict[str, Any], ...]
    vector_hits: tuple[dict[str, Any], ...]
    vector_ok: bool
    keyword_error: bool
    observations: tuple[EvidenceObservation, ...] = ()
    replan_count: int = 0
    plans: tuple[TaskPlan, ...] = ()

    @property
    def done_steps(self) -> tuple[str, ...]:
        return tuple(
            fact.step_id
            for fact in self.facts
            if fact.status is ExecutionFactStatus.DONE
        )


@dataclass
class _ExecutionState:
    ontology: dict[str, Any] = field(default_factory=dict)
    keyword_hits: list[dict[str, Any]] = field(default_factory=list)
    vector_hits: list[dict[str, Any]] = field(default_factory=list)
    keyword_error: bool = False
    vector_ok: bool = True
    result: dict[str, Any] | None = None


@dataclass
class _StepOutcome:
    fact: ExecutionFact
    ontology: dict[str, Any] | None = None
    keyword_hits: list[dict[str, Any]] | None = None
    vector_hits: list[dict[str, Any]] | None = None
    keyword_error: bool | None = None
    vector_ok: bool | None = None


class PlanExecutor:
    """Run a validated single-demand knowledge plan step by step.

    Search callables and the ontology client are injected so unit tests do not
    need KingbaseES, Milvus, or a remote OAL. Production callers keep the
    current defaults by leaving them unset.
    """

    def __init__(
        self,
        *,
        keyword_search: Callable[..., Any] | None = None,
        vector_search: Callable[..., Any] | None = None,
        ontology_client: Any = None,
        ontology_pack: dict[str, Any] | None = None,
        fetch_leaves_fn: Callable[[list[str]], dict[str, dict[str, Any]]] | None = None,
        reporter: Any = None,
        parallelism: int | None = None,
        step_timeout_seconds: float | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.keyword_search = keyword_search
        self.vector_search = vector_search
        self.ontology_client = ontology_client
        self.ontology_pack = ontology_pack
        self.fetch_leaves_fn = fetch_leaves_fn
        self.reporter = reporter
        self.parallelism = parallelism
        self.step_timeout_seconds = step_timeout_seconds
        self.clock = clock
        self._state = _ExecutionState()
        self._facts: dict[str, ExecutionFact] = {}
        self._query = ""
        self._question_type: str | None = None
        self._object_ids: list[str] = []
        self._limit = MAX_CITATIONS
        self._recall = _RECALL_FLOOR
        self._plan_parallelism = 1

    # ------------------------------------------------------------------ run

    def run(
        self,
        plan: TaskPlan,
        *,
        query: str,
        limit: int = MAX_CITATIONS,
        recall: int | None = None,
        question_type: str | None = None,
        object_ids: list[str] | None = None,
        question_plan: QuestionPlan | None = None,
        planner: Any = None,
        preflight: Any = None,
    ) -> ExecutionOutcome:
        """Execute the plan in dependency order and return one answer.

        Each call runs on a fresh worker instance, so a shared executor never
        interleaves per-run state between request threads.
        """

        worker = self._spawn()
        if question_plan is not None:
            return worker.run_task(
                plan,
                query=query,
                question_plan=question_plan,
                planner=planner,
                preflight=preflight,
                limit=limit,
                recall=recall,
                question_type=question_type,
                object_ids=object_ids,
            )
        return worker._run(
            plan,
            query=query,
            limit=limit,
            recall=recall,
            question_type=question_type,
            object_ids=object_ids,
        )

    def run_task(
        self,
        plan: TaskPlan,
        *,
        query: str,
        question_plan: QuestionPlan | None = None,
        planner: Any = None,
        preflight: Any = None,
        limit: int = MAX_CITATIONS,
        recall: int | None = None,
        question_type: str | None = None,
        object_ids: list[str] | None = None,
    ) -> ExecutionOutcome:
        """Execute one task, including ordered compound Demands and one replan."""

        worker = self._spawn()
        if question_plan is None:
            from app.question_pipeline import understand_question

            question_plan = understand_question(query, object_ids, self.ontology_pack)
        if question_plan.route != "knowledge":
            return worker._run(
                plan,
                query=query,
                limit=limit,
                recall=recall,
                question_type=question_type,
                object_ids=object_ids,
            )
        if len(question_plan.demands) > 1:
            return worker._run_compound(
                plan,
                question_plan=question_plan,
                query=query,
                planner=planner,
                preflight=preflight,
                limit=limit,
                recall=recall,
                object_ids=object_ids,
            )
        return worker._run_single_with_replan(
            plan,
            question_plan=question_plan,
            query=query,
            planner=planner,
            preflight=preflight,
            limit=limit,
            recall=recall,
            question_type=question_type,
            object_ids=object_ids,
        )

    def _spawn(self) -> "PlanExecutor":
        return type(self)(
            keyword_search=self.keyword_search,
            vector_search=self.vector_search,
            ontology_client=self.ontology_client,
            ontology_pack=self.ontology_pack,
            fetch_leaves_fn=self.fetch_leaves_fn,
            reporter=self.reporter,
            parallelism=self.parallelism,
            step_timeout_seconds=self.step_timeout_seconds,
            clock=self.clock,
        )

    def _run(
        self,
        plan: TaskPlan,
        *,
        query: str,
        limit: int = MAX_CITATIONS,
        recall: int | None = None,
        question_type: str | None = None,
        object_ids: list[str] | None = None,
    ) -> ExecutionOutcome:
        self._configure(
            plan,
            query=query,
            limit=limit,
            recall=recall,
            question_type=question_type,
            object_ids=object_ids,
        )
        self._execute_plan(plan, reset=True)
        facts = tuple(self._facts[step.step_id] for step in plan.steps if step.step_id in self._facts)
        return self._make_outcome(facts=facts, plans=(plan,))

    def _configure(
        self,
        plan: TaskPlan,
        *,
        query: str,
        limit: int,
        recall: int | None,
        question_type: str | None,
        object_ids: list[str] | None,
    ) -> None:
        self._query = query
        self._question_type = question_type or plan.question_type
        self._object_ids = list(object_ids or [])
        self._limit = max(1, min(int(limit), MAX_CITATIONS, plan.constraints.max_citations))
        self._recall = int(recall) if recall is not None else max(self._limit, _RECALL_FLOOR)
        self._plan_parallelism = max(1, int(plan.constraints.retrieve_parallelism))

    def _execute_plan(self, plan: TaskPlan, *, reset: bool) -> None:
        self._assert_supported(plan)
        if reset:
            self._state = _ExecutionState(ontology=_empty_ontology(self.ontology_client))
            self._facts = {}
        else:
            self._plan_parallelism = max(1, int(plan.constraints.retrieve_parallelism))

        pending = list(plan.steps)
        while pending:
            ready = [
                step
                for step in pending
                if all(dependency in self._facts for dependency in step.depends_on)
            ]
            if not ready:
                raise PlanExecutionError("dependency_cycle_or_missing")
            batch = _next_batch(ready)
            for step, outcome in zip(batch, self._execute_batch(batch)):
                self._apply(outcome)
                self._facts[step.step_id] = outcome.fact
                pending.remove(step)

        # Rebuild from the final evidence state so a control step that ran
        # before an undeclared knowledge step cannot freeze an incomplete answer.
        self._state.result = self._merge_result()

    def _make_outcome(
        self,
        *,
        facts: tuple[ExecutionFact, ...],
        observations: tuple[EvidenceObservation, ...] = (),
        replan_count: int = 0,
        plans: tuple[TaskPlan, ...] = (),
    ) -> ExecutionOutcome:
        return ExecutionOutcome(
            result=self._state.result or self._merge_result(),
            facts=facts,
            ontology=dict(self._state.ontology),
            keyword_hits=tuple(self._state.keyword_hits),
            vector_hits=tuple(self._state.vector_hits),
            vector_ok=self._state.vector_ok,
            keyword_error=self._state.keyword_error,
            observations=observations,
            replan_count=replan_count,
            plans=plans,
        )

    def _run_single_with_replan(
        self,
        plan: TaskPlan,
        *,
        question_plan: QuestionPlan,
        query: str,
        planner: Any,
        preflight: Any,
        limit: int,
        recall: int | None,
        question_type: str | None,
        object_ids: list[str] | None,
        replan_count: int = 0,
        replan_budget: int | None = None,
        progress_step_id: str | None = None,
        artifact_demand_index: int | None = None,
    ) -> ExecutionOutcome:
        """Run one Demand, then allow one deterministic supplement."""

        self._configure(
            plan,
            query=query,
            limit=limit,
            recall=recall,
            question_type=question_type,
            object_ids=object_ids,
        )
        self._execute_plan(plan, reset=True)
        budget = (
            int(plan.constraints.replan_budget)
            if replan_budget is None
            else max(0, int(replan_budget))
        )
        used = max(int(replan_count), int(plan.constraints.replan_count))
        observer = EvidenceObserver(limit=self._limit)
        observations = [
            self._observe(
                observer,
                question_plan,
                facts=self._facts.values(),
                steps=plan.steps,
                query=query,
                replan_count=used,
                replan_budget=budget,
            )
        ]
        plans: list[TaskPlan] = [plan]
        if observations[0].can_replan and used < budget:
            replan_preflight = preflight
            if replan_preflight is None and planner is not None:
                from app.query import preflight_query

                replan_preflight = preflight_query(
                    query,
                    object_ids,
                    self.ontology_pack,
                )
            supplement = self._make_replan_plan(
                plan,
                question_plan=question_plan,
                preflight=replan_preflight,
                observation=observations[0],
                planner=planner,
                query=query,
                budget=budget,
            )
            if supplement is not None:
                published_supplement = supplement
                if artifact_demand_index is not None:
                    published_supplement = _remap_plan_demand_index(
                        supplement,
                        artifact_demand_index,
                    )
                publish = getattr(self.reporter, "publish_l2_replan", None)
                if callable(publish):
                    publish(published_supplement)
                started_progress = False
                progress_id = progress_step_id or "retrieve"
                start_progress = getattr(self.reporter, "on_step_start", None)
                end_progress = getattr(self.reporter, "on_step_end", None)
                if self.reporter is not None and callable(start_progress) and callable(end_progress):
                    start_progress(progress_id, "补充证据检索")
                    started_progress = True
                try:
                    self._execute_plan(supplement, reset=False)
                    plans.append(published_supplement)
                    used += 1
                    observations.append(
                        self._observe(
                            observer,
                            question_plan,
                            facts=self._facts.values(),
                            steps=tuple(plan.steps) + tuple(supplement.steps),
                            query=query,
                            replan_count=used,
                            replan_budget=budget,
                        )
                    )
                finally:
                    if started_progress:
                        end_progress(progress_id, "补充证据检索完成")

        facts = tuple(self._facts.values())
        return self._make_outcome(
            facts=facts,
            observations=tuple(observations),
            replan_count=used,
            plans=tuple(plans),
        )

    def _observe(
        self,
        observer: EvidenceObserver,
        question_plan: QuestionPlan,
        *,
        facts: Any,
        steps: Any,
        query: str,
        replan_count: int,
        replan_budget: int,
    ) -> EvidenceObservation:
        return observer.observe(
            question_plan,
            demand_index=0,
            query=query,
            question_type=self._question_type,
            facts=facts,
            steps=steps,
            keyword_hits=self._state.keyword_hits,
            vector_hits=self._state.vector_hits,
            keyword_error=self._state.keyword_error,
            vector_ok=self._state.vector_ok,
            replan_count=replan_count,
            replan_budget=replan_budget,
        )

    def _make_replan_plan(
        self,
        initial_plan: TaskPlan,
        *,
        question_plan: QuestionPlan,
        preflight: Any,
        observation: EvidenceObservation,
        planner: Any,
        query: str,
        budget: int,
    ) -> TaskPlan | None:
        if not observation.missing_paths:
            return None
        candidate = self._request_replan(
            planner,
            query=query,
            question_plan=question_plan,
            preflight=preflight,
            observation=observation,
        )
        if candidate is not None:
            try:
                parsed = self._coerce_replan_candidate(
                    candidate,
                    question_plan=question_plan,
                    initial_plan=initial_plan,
                    observation=observation,
                    budget=budget,
                )
            except Exception:
                logger.warning(
                    "L2 replan candidate coercion failed, using deterministic supplement",
                    exc_info=True,
                )
                parsed = None
            if parsed is not None:
                return parsed
        try:
            fallback = build_rule_replan_plan(
                question_plan,
                missing_paths={0: observation.missing_paths},
                plan_id=f"{initial_plan.plan_id}-replan",
                fallback_reason="replan_failed",
                goal=query,
                max_steps_per_demand=initial_plan.constraints.max_steps_per_demand,
                max_steps_per_task=initial_plan.constraints.max_steps_per_task,
                replan_budget=budget,
                retrieve_parallelism=initial_plan.constraints.retrieve_parallelism,
                planner_attempts=initial_plan.constraints.planner_attempts,
            )
        except Exception:
            logger.warning(
                "L2 deterministic replan construction failed",
                exc_info=True,
            )
            return None
        return self._normalise_replan_steps(fallback, observation, initial_plan)

    def _request_replan(
        self,
        planner: Any,
        *,
        query: str,
        question_plan: QuestionPlan,
        preflight: Any,
        observation: EvidenceObservation,
    ) -> Any:
        if planner is None:
            return None
        prior_results = {
            "answer_status": observation.answer_status,
            "required_paths": list(observation.required_paths),
            "executed_paths": list(observation.executed_paths),
            "missing_paths": list(observation.missing_paths),
            "hit_leaf_ids": list(observation.hit_leaf_ids),
            "reason": observation.reason,
        }
        target = getattr(planner, "replan", None)
        if callable(target):
            call = target
        elif callable(getattr(planner, "plan", None)):
            call = planner.plan
        elif callable(planner):
            call = planner
        else:
            return None
        try:
            parameters = inspect.signature(call).parameters
        except (TypeError, ValueError):
            parameters = {}
        accepts_var_keyword = any(
            parameter.kind is inspect.Parameter.VAR_KEYWORD
            for parameter in parameters.values()
        )
        extra: dict[str, Any] = {}
        if accepts_var_keyword or "ontology_pack" in parameters:
            extra["ontology_pack"] = self.ontology_pack
        if accepts_var_keyword or "prior_results" in parameters:
            extra["prior_results"] = prior_results
        if accepts_var_keyword or "observation" in parameters:
            extra["observation"] = observation
        try:
            return call(query, question_plan, preflight, **extra)
        except Exception:
            logger.warning(
                "L2 replan planner call failed, using deterministic supplement",
                exc_info=True,
            )
            return None

    def _coerce_replan_candidate(
        self,
        candidate: Any,
        *,
        question_plan: QuestionPlan,
        initial_plan: TaskPlan,
        observation: EvidenceObservation,
        budget: int,
    ) -> TaskPlan | None:
        try:
            if not isinstance(candidate, (TaskPlan, str, dict)):
                candidate = getattr(candidate, "plan", None)
            if not isinstance(candidate, (TaskPlan, str, dict)):
                return None
            raw: Any = candidate
            if isinstance(candidate, TaskPlan):
                raw = candidate.model_dump(mode="json", by_alias=True, exclude_none=False)
            elif isinstance(candidate, str):
                raw = json.loads(candidate)
            if not isinstance(raw, dict):
                return None
            body = dict(raw)
            constraints = dict(body.get("constraints") or {})
            constraints["replan_count"] = 1
            constraints["replan_budget"] = max(
                1,
                min(int(constraints.get("replan_budget", budget)), budget),
            )
            body["constraints"] = constraints
            parsed = parse_task_plan(
                body,
                question_plan=question_plan,
                max_steps_per_demand=initial_plan.constraints.max_steps_per_demand,
                max_steps_per_task=initial_plan.constraints.max_steps_per_task,
                max_citations=min(MAX_CITATIONS, initial_plan.constraints.max_citations),
                replan_budget=budget,
                retrieve_parallelism=initial_plan.constraints.retrieve_parallelism,
                planner_attempts=initial_plan.constraints.planner_attempts,
                partial=True,
            )
            return self._normalise_replan_steps(parsed, observation, initial_plan)
        except Exception:
            logger.warning(
                "L2 replan candidate is invalid, using deterministic supplement",
                exc_info=True,
            )
            return None

    def _normalise_replan_steps(
        self,
        plan: TaskPlan,
        observation: EvidenceObservation,
        initial_plan: TaskPlan,
    ) -> TaskPlan | None:
        allowed = set(observation.missing_paths)
        kept: list[PlanStep] = []
        id_map: dict[str, str] = {}
        seen_actions: set[tuple[str, str | None]] = set()
        for step in plan.steps:
            if step.step_type is not StepType.KNOWLEDGE:
                continue
            path_key = "ontology" if step.action == "verify_and_fetch" else step.path
            if path_key not in allowed:
                continue
            action_key = (step.action, step.path)
            if action_key in seen_actions:
                continue
            seen_actions.add(action_key)
            new_id = f"replan-{len(kept)}-{step.step_id}"[:128]
            id_map[step.step_id] = new_id
            kept.append(step.model_copy(update={"step_id": new_id, "demand_index": 0}))
        if not kept:
            return None
        normalized: list[PlanStep] = []
        for step in kept:
            dependencies = [id_map[item] for item in step.depends_on if item in id_map]
            normalized.append(step.model_copy(update={"depends_on": dependencies}))
        constraints = plan.constraints.model_copy(
            update={
                "required_paths": [path for path in plan.constraints.required_paths if path in allowed],
                "replan_count": 1,
            }
        )
        return plan.model_copy(update={"steps": normalized, "constraints": constraints})

    def _run_compound(
        self,
        plan: TaskPlan,
        *,
        question_plan: QuestionPlan,
        query: str,
        planner: Any,
        preflight: Any,
        limit: int,
        recall: int | None,
        object_ids: list[str] | None,
    ) -> ExecutionOutcome:
        """Run Demand workers sequentially and merge their L1-shaped parts."""

        from app.query import _merge_compound_parts

        parts: list[dict[str, Any]] = []
        all_facts: list[ExecutionFact] = []
        all_observations: list[EvidenceObservation] = []
        all_plans: list[TaskPlan] = [plan]
        keyword_hits: list[dict[str, Any]] = []
        vector_hits: list[dict[str, Any]] = []
        ontology_parts: list[dict[str, Any]] = []
        keyword_error = False
        vector_ok = True
        used_replan = int(plan.constraints.replan_count)
        budget = int(plan.constraints.replan_budget)

        for index, demand in enumerate(question_plan.demands):
            step_id = f"sub_retrieve:{index}"
            if self.reporter is not None:
                self.reporter.on_step_start(step_id, f"子问检索 · {demand.text.strip()[:24]}")
            sub_plan = self._subplan_for_demand(plan, question_plan, index)
            sub_question_plan = QuestionPlan(
                route="knowledge",
                demands=(demand,),
                context_relation=question_plan.context_relation,
            )
            child = self._spawn()
            outcome = child._run_single_with_replan(
                sub_plan,
                question_plan=sub_question_plan,
                query=demand.text,
                planner=planner,
                preflight=None,
                limit=limit,
                recall=recall,
                question_type=demand.question_type,
                object_ids=object_ids,
                replan_count=used_replan,
                replan_budget=budget,
                progress_step_id=step_id,
                artifact_demand_index=index,
            )
            used_replan = max(used_replan, outcome.replan_count)
            parts.append(outcome.result)
            all_facts.extend(
                fact.model_copy(update={"demand_index": index}) for fact in outcome.facts
            )
            all_observations.extend(
                replace(observation, demand_index=index)
                for observation in outcome.observations
            )
            # The outer task already owns the published initial plan.  Keep
            # only supplemental plans from each internal Demand worker.
            all_plans.extend(outcome.plans[1:])
            keyword_hits.extend(outcome.keyword_hits)
            vector_hits.extend(outcome.vector_hits)
            keyword_error = keyword_error or outcome.keyword_error
            vector_ok = vector_ok and outcome.vector_ok
            if isinstance(outcome.ontology, dict):
                ontology_parts.append(outcome.ontology)
            if outcome.result.get("status") == "failed":
                if self.reporter is not None:
                    self.reporter.on_step_end(step_id, "子问检索失败")
                return self._compound_outcome(
                    outcome.result,
                    all_facts,
                    all_observations,
                    all_plans,
                    keyword_hits,
                    vector_hits,
                    ontology_parts,
                    keyword_error,
                    vector_ok,
                    used_replan,
                )
            if self.reporter is not None:
                self.reporter.on_step_end(step_id, "子问检索完成")

        result = _merge_compound_parts(
            question_plan,
            parts,
            limit=limit,
            l1=self.reporter,
        )
        return self._compound_outcome(
            result,
            all_facts,
            all_observations,
            all_plans,
            keyword_hits,
            vector_hits,
            ontology_parts,
            keyword_error,
            vector_ok,
            used_replan,
        )

    def _subplan_for_demand(
        self,
        plan: TaskPlan,
        question_plan: QuestionPlan,
        demand_index: int,
    ) -> TaskPlan:
        demand = question_plan.demands[demand_index]
        steps = [
            step.model_copy(update={"demand_index": 0})
            for step in plan.steps
            if step.step_type is StepType.KNOWLEDGE and step.demand_index == demand_index
        ]
        if not steps:
            one = QuestionPlan(route="knowledge", demands=(demand,))
            return build_rule_fallback_plan(
                one,
                plan_id=f"{plan.plan_id}-d{demand_index}",
                fallback_reason=plan.fallback_reason or "compound_demand_fallback",
                goal=demand.text,
                max_steps_per_demand=plan.constraints.max_steps_per_demand,
                max_steps_per_task=plan.constraints.max_steps_per_task,
                replan_budget=plan.constraints.replan_budget,
                retrieve_parallelism=plan.constraints.retrieve_parallelism,
                planner_attempts=plan.constraints.planner_attempts,
            )
        paths = []
        if demand.paths is not None:
            if demand.paths.path1:
                paths.append("ontology")
            if demand.paths.path2:
                paths.append("relation")
            if demand.paths.path3:
                paths.append("vector")
        constraints = plan.constraints.model_copy(
            update={"required_paths": paths, "replan_count": 0}
        )
        source = plan.plan_source
        fallback_reason = plan.fallback_reason
        if source.value == "llm":
            fallback_reason = None
        return TaskPlan(
            plan_id=f"{plan.plan_id}-d{demand_index}",
            plan_source=source,
            goal=demand.text,
            route="knowledge",
            question_type=demand.question_type,
            steps=steps,
            constraints=constraints,
            fallback_reason=fallback_reason,
        )

    def _compound_outcome(
        self,
        result: dict[str, Any],
        facts: list[ExecutionFact],
        observations: list[EvidenceObservation],
        plans: list[TaskPlan],
        keyword_hits: list[dict[str, Any]],
        vector_hits: list[dict[str, Any]],
        ontology_parts: list[dict[str, Any]],
        keyword_error: bool,
        vector_ok: bool,
        replan_count: int,
    ) -> ExecutionOutcome:
        output = result.get("output") if isinstance(result, dict) else None
        ontology = output.get("ontology") if isinstance(output, dict) else None
        if not isinstance(ontology, dict):
            ontology = _merge_ontology_rows(ontology_parts, self.ontology_client)
        return ExecutionOutcome(
            result=result,
            facts=tuple(facts),
            ontology=ontology,
            keyword_hits=tuple(_dedupe_hits(keyword_hits)),
            vector_hits=tuple(_dedupe_hits(vector_hits)),
            vector_ok=vector_ok,
            keyword_error=keyword_error,
            observations=tuple(observations),
            replan_count=replan_count,
            plans=tuple(plans),
        )

    # ------------------------------------------------------------ validation

    def _assert_supported(self, plan: TaskPlan) -> None:
        if plan.route != "knowledge":
            raise UnsupportedPlanStep("只有 knowledge 计划可以执行")
        if not plan.steps:
            raise PlanExecutionError("empty_plan")

        step_ids = [step.step_id for step in plan.steps]
        if len(set(step_ids)) != len(step_ids):
            raise PlanExecutionError("duplicate_step_id")

        known = set(step_ids)
        seen_actions: set[tuple[int | None, str]] = set()
        for step in plan.steps:
            self._assert_step_supported(step)
            action_key = (step.demand_index, step.action)
            if action_key in seen_actions:
                raise PlanExecutionError(f"duplicate_action: {step.action}")
            seen_actions.add(action_key)
            for dependency in step.depends_on:
                if dependency not in known:
                    raise PlanExecutionError("unknown_dependency")
                if dependency == step.step_id:
                    raise PlanExecutionError("self_dependency")

    def _assert_step_supported(self, step: PlanStep) -> None:
        if step.step_type is StepType.KNOWLEDGE:
            expected_path = KNOWLEDGE_PATH_BY_ACTION.get(step.action)
            if expected_path is None:
                raise UnsupportedPlanStep(f"知识动作不在白名单内: {step.action}")
            if step.path != expected_path:
                raise UnsupportedPlanStep(f"{step.action} 只能使用 {expected_path} 路径")
            if step.demand_index != 0:
                raise UnsupportedPlanStep("Gate D 只执行单个 Demand 的知识步骤")
            return
        if step.action not in CONTROL_ACTIONS:
            raise UnsupportedPlanStep(f"控制动作不在白名单内: {step.action}")
        if step.path is not None:
            raise UnsupportedPlanStep("控制步骤的 path 必须为 null")

    # ------------------------------------------------------------- scheduling

    def _execute_batch(self, batch: list[PlanStep]) -> list[_StepOutcome]:
        for step in batch:
            self._emit_start(step)
        knowledge = [step for step in batch if step.step_type is StepType.KNOWLEDGE]
        control = [step for step in batch if step.step_type is StepType.CONTROL]

        outcomes: dict[str, _StepOutcome] = {}
        if knowledge:
            if len(knowledge) == 1:
                step = knowledge[0]
                outcomes[step.step_id] = self._run_knowledge(step, dict(self._facts))
            else:
                snapshot = dict(self._facts)
                workers = max(1, min(self._parallelism(), len(knowledge)))
                timeout = self._step_timeout()
                pool = ThreadPoolExecutor(max_workers=workers)
                timed_out = False
                try:
                    futures = [
                        pool.submit(self._run_knowledge, step, snapshot)
                        for step in knowledge
                    ]
                    deadline = self.clock() + timeout
                    for step, future in zip(knowledge, futures):
                        remaining = max(0.0, deadline - self.clock())
                        try:
                            outcomes[step.step_id] = future.result(timeout=remaining)
                        except (TimeoutError, FuturesTimeoutError) as exc:
                            timed_out = True
                            for pending_future in futures:
                                pending_future.cancel()
                            raise RetryableExecutionError(f"step_timeout: {step.step_id}") from exc
                finally:
                    pool.shutdown(wait=not timed_out, cancel_futures=timed_out)
        for step in control:
            outcomes[step.step_id] = self._run_control(step)

        ordered = [outcomes[step.step_id] for step in batch]
        for step, outcome in zip(batch, ordered):
            self._emit_end(step, outcome.fact)
        return ordered

    def _step_timeout(self) -> float:
        if self.step_timeout_seconds is not None:
            return max(0.001, float(self.step_timeout_seconds))
        raw = os.getenv("L2_STEP_TIMEOUT_SECONDS", "").strip()
        if not raw:
            return DEFAULT_L2_STEP_TIMEOUT_SECONDS
        return max(0.001, float(raw))

    def _parallelism(self) -> int:
        if self.parallelism is not None:
            return max(1, int(self.parallelism))
        return max(1, self._plan_parallelism)

    def _apply(self, outcome: _StepOutcome) -> None:
        if outcome.ontology is not None:
            self._state.ontology = _merge_ontology_rows(
                [self._state.ontology, outcome.ontology],
                self.ontology_client,
            )
        if outcome.keyword_hits is not None:
            self._state.keyword_hits = _dedupe_hits(
                self._state.keyword_hits + outcome.keyword_hits
            )
        if outcome.vector_hits is not None:
            self._state.vector_hits = _dedupe_hits(
                self._state.vector_hits + outcome.vector_hits
            )
        if outcome.keyword_error is not None:
            self._state.keyword_error = bool(outcome.keyword_error)
        if outcome.vector_ok is not None:
            self._state.vector_ok = bool(outcome.vector_ok)

    # -------------------------------------------------------------- knowledge

    def _run_knowledge(
        self,
        step: PlanStep,
        facts: dict[str, ExecutionFact],
    ) -> _StepOutcome:
        started = self.clock()
        if step.action == "align_and_traverse":
            return self._align_and_traverse(step, started)
        if step.action == "search_keywords":
            return self._search_keywords(step, started)
        if step.action == "search_vectors":
            return self._search_vectors(step, started)
        if step.action == "verify_and_fetch":
            return self._verify_and_fetch(step, started, facts)
        raise UnsupportedPlanStep(f"知识动作不在白名单内: {step.action}")

    def _align_and_traverse(self, step: PlanStep, started: float) -> _StepOutcome:
        from app.ontology import run_path1

        try:
            result = run_path1(
                self._step_query(step),
                self._question_type,
                client=self.ontology_client,
                ontology_pack=self.ontology_pack,
                object_ids=self._object_ids,
            )
            ran = bool(result.get("ran"))
            leaf_ids = [str(item) for item in result.get("leaf_ids") or []]
            fact = self._fact(
                step,
                started,
                ExecutionFactStatus.DONE,
                leaf_ids=leaf_ids,
                completed_reason="traversed" if ran else "path_not_applicable",
            )
            return _StepOutcome(fact=fact, ontology=result)
        except Exception:
            fact = self._fact(
                step,
                started,
                ExecutionFactStatus.FAILED,
                error_code="ontology_path_failed",
                completed_reason="continued_without_ontology",
            )
            return _StepOutcome(fact=fact, ontology=_empty_ontology(self.ontology_client))

    def _search_keywords(self, step: PlanStep, started: float) -> _StepOutcome:
        search = self.keyword_search or _default_search("search_keywords")
        try:
            hits = [dict(hit) for hit in search(self._step_query(step), limit=self._recall)]
        except Exception as exc:
            if _is_transient_execution_error(exc):
                if isinstance(exc, RetryableExecutionError):
                    raise
                raise RetryableExecutionError(
                    f"keyword_search_transient: {type(exc).__name__}"
                ) from exc
            fact = self._fact(
                step,
                started,
                ExecutionFactStatus.FAILED,
                error_code="keyword_search_failed",
                completed_reason="store_unavailable",
            )
            return _StepOutcome(fact=fact, keyword_hits=[], keyword_error=True)
        fact = self._fact(
            step,
            started,
            ExecutionFactStatus.DONE,
            leaf_ids=_hit_ids(hits),
            completed_reason="keyword_hits",
        )
        return _StepOutcome(fact=fact, keyword_hits=hits, keyword_error=False)

    def _search_vectors(self, step: PlanStep, started: float) -> _StepOutcome:
        search = self.vector_search or _default_search("search_vectors")
        try:
            hits = [dict(hit) for hit in search(self._step_query(step), limit=self._recall)]
        except Exception:
            fact = self._fact(
                step,
                started,
                ExecutionFactStatus.FAILED,
                error_code="vector_search_failed",
                completed_reason="continued_without_vector",
            )
            return _StepOutcome(fact=fact, vector_hits=[], vector_ok=False)
        fact = self._fact(
            step,
            started,
            ExecutionFactStatus.DONE,
            leaf_ids=_hit_ids(hits),
            completed_reason="vector_hits",
        )
        return _StepOutcome(fact=fact, vector_hits=hits, vector_ok=True)

    def _verify_and_fetch(
        self,
        step: PlanStep,
        started: float,
        facts: dict[str, ExecutionFact],
    ) -> _StepOutcome:
        leaf_ids: list[str] = []
        seen: set[str] = set()
        for dependency in step.depends_on:
            fact = facts.get(dependency)
            if fact is None:
                continue
            for leaf_id in fact.leaf_ids:
                if leaf_id not in seen:
                    seen.add(leaf_id)
                    leaf_ids.append(leaf_id)
        if not leaf_ids:
            fact = self._fact(
                step,
                started,
                ExecutionFactStatus.DONE,
                completed_reason="no_leaf_ids",
            )
            return _StepOutcome(fact=fact)

        fetch = self.fetch_leaves_fn or _default_fetch_leaves
        try:
            rows = fetch(sorted(leaf_ids))
        except Exception as exc:
            if _is_transient_execution_error(exc):
                if isinstance(exc, RetryableExecutionError):
                    raise
                raise RetryableExecutionError(
                    f"leaf_verification_transient: {type(exc).__name__}"
                ) from exc
            fact = self._fact(
                step,
                started,
                ExecutionFactStatus.FAILED,
                error_code="leaf_verification_failed",
                completed_reason="continued_without_verified_leaves",
            )
            return _StepOutcome(fact=fact)
        current = sorted(rows)
        fact = self._fact(
            step,
            started,
            ExecutionFactStatus.DONE,
            leaf_ids=current,
            completed_reason="current_leaves",
        )
        return _StepOutcome(fact=fact)

    # ---------------------------------------------------------------- control

    def _run_control(self, step: PlanStep) -> _StepOutcome:
        started = self.clock()
        if step.action == "merge_evidence":
            self._state.result = self._merge_result()
            reason = "store_failed" if self._state.keyword_error else "merged"
            return _StepOutcome(
                fact=self._fact(step, started, ExecutionFactStatus.DONE, completed_reason=reason)
            )
        if step.action == "generate_answer":
            self._state.result = self._merge_result()
            return _StepOutcome(
                fact=self._fact(
                    step,
                    started,
                    ExecutionFactStatus.DONE,
                    completed_reason="delegated_to_answer_tail",
                )
            )
        raise UnsupportedPlanStep(f"控制动作不在白名单内: {step.action}")

    def _merge_result(self) -> dict[str, Any]:
        """Reuse the same evidence rules as ``agent_graph.compose``."""

        intent = QueryIntent("knowledge_qa", self._question_type, None)
        if self._state.keyword_error:
            return _store_failed(intent)
        eligible = filter_vector_hits(
            self._question_type,
            self._state.keyword_hits,
            self._state.vector_hits,
        )
        result = answer_from_hits(
            self._query,
            self._state.keyword_hits,
            eligible,
            limit=self._limit,
            vector_ok=self._state.vector_ok,
        )
        allowed = {hit["leaf_id"] for hit in self._state.keyword_hits + eligible}
        output = result.get("output")
        if isinstance(output, dict):
            citations = output.get("citations")
            if isinstance(citations, list):
                output["citations"] = [
                    item for item in citations if item.get("leaf_id") in allowed
                ]
            output["ontology"] = self._state.ontology or _empty_ontology(self.ontology_client)
        return result

    # --------------------------------------------------------------- helpers

    def _step_query(self, step: PlanStep) -> str:
        return step.query.strip() or self._query

    def _fact(
        self,
        step: PlanStep,
        started: float,
        status: ExecutionFactStatus,
        *,
        leaf_ids: list[str] | None = None,
        error_code: str | None = None,
        completed_reason: str | None = None,
    ) -> ExecutionFact:
        return ExecutionFact(
            step_id=step.step_id,
            demand_index=step.demand_index,
            path=step.path,
            status=status,
            leaf_ids=list(leaf_ids or []),
            error_code=error_code,
            elapsed_ms=max(0.0, (self.clock() - started) * 1000.0),
            completed_reason=completed_reason,
            query=step.query,
        )

    def _emit_start(self, step: PlanStep) -> None:
        if self.reporter is None:
            return
        if step.action == "search_keywords":
            self.reporter.on_parallel("keyword", "running")
        elif step.action == "search_vectors":
            self.reporter.on_parallel("vector", "running")
        elif step.action == "merge_evidence":
            self.reporter.on_step_start("evidence", "证据汇总")

    def _emit_end(self, step: PlanStep, fact: ExecutionFact) -> None:
        if self.reporter is None:
            return
        failed = fact.status is ExecutionFactStatus.FAILED
        if step.action == "search_keywords":
            self.reporter.on_parallel("keyword", "failed" if failed else "done")
        elif step.action == "search_vectors":
            self.reporter.on_parallel("vector", "failed" if failed else "done")
        elif step.action == "merge_evidence":
            self.reporter.on_step_end("evidence", "证据汇总")


def _next_batch(ready: list[PlanStep]) -> list[PlanStep]:
    """Return the first ready step plus its consecutive parallel peers.

    Control steps always run alone on the caller's thread, so evidence
    assembly never races with a retrieval worker.
    """

    first = ready[0]
    if first.step_type is StepType.CONTROL or first.parallel_group is None:
        return [first]
    batch = [first]
    for step in ready[1:]:
        if step.step_type is StepType.CONTROL:
            break
        if step.parallel_group != first.parallel_group:
            break
        batch.append(step)
    return batch


def _hit_ids(hits: list[dict[str, Any]]) -> list[str]:
    seen: set[str] = set()
    leaf_ids: list[str] = []
    for hit in hits:
        leaf_id = hit.get("leaf_id")
        if not leaf_id:
            continue
        text = str(leaf_id)
        if text not in seen:
            seen.add(text)
            leaf_ids.append(text)
    return leaf_ids


def _dedupe_hits(hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep the first row for each leaf across ordered compound Demands."""

    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for hit in hits:
        leaf_id = hit.get("leaf_id")
        if leaf_id in (None, ""):
            rows.append(dict(hit))
            continue
        key = str(leaf_id)
        if key in seen:
            continue
        seen.add(key)
        rows.append(dict(hit))
    return rows


def _merge_ontology_rows(parts: list[dict[str, Any]], client: Any) -> dict[str, Any]:
    """Merge ontology diagnostics while keeping ontology leaves out of citations."""

    if not parts:
        return _empty_ontology(client)
    first = parts[0]
    leaf_ids: list[str] = []
    aligned: list[dict[str, Any]] = []
    seen_leaves: set[str] = set()
    seen_objects: set[str] = set()
    for item in parts:
        for value in item.get("leaf_ids") or []:
            leaf_id = str(value)
            if leaf_id not in seen_leaves:
                seen_leaves.add(leaf_id)
                leaf_ids.append(leaf_id)
        for row in item.get("aligned") or []:
            if not isinstance(row, dict):
                continue
            object_id = str(row.get("object_id") or "")
            if object_id not in seen_objects:
                seen_objects.add(object_id)
                aligned.append(dict(row))
    return {
        "adapter": first.get("adapter") or "empty",
        "ran": any(bool(item.get("ran")) for item in parts),
        "called_remote": any(bool(item.get("called_remote")) for item in parts),
        "aligned": aligned,
        "leaf_ids": leaf_ids,
    }


def _remap_plan_demand_index(plan: TaskPlan, demand_index: int) -> TaskPlan:
    """Expose a single-Demand supplement under its parent compound index."""

    steps = [
        step.model_copy(
            update={
                "demand_index": (
                    demand_index if step.step_type is StepType.KNOWLEDGE else None
                )
            }
        )
        for step in plan.steps
    ]
    return plan.model_copy(update={"steps": steps})


def _empty_ontology(client: Any) -> dict[str, Any]:
    adapter = "empty"
    called_remote = False
    if client is not None:
        name = getattr(client, "adapter_name", None)
        if name:
            adapter = str(name)
        called_remote = bool(getattr(client, "called_remote", False))
    return {
        "adapter": adapter,
        "ran": False,
        "called_remote": called_remote,
        "aligned": [],
        "leaf_ids": [],
    }


def _default_search(name: str) -> Callable[..., Any]:
    from app import retrieval

    return getattr(retrieval, name)


def _default_fetch_leaves(leaf_ids: list[str]) -> dict[str, dict[str, Any]]:
    from app.retrieval import fetch_leaves

    return fetch_leaves(leaf_ids)


# Short alias for callers that name the component by role.
L2Executor = PlanExecutor

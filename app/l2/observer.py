"""Deterministic evidence observation for Gate E.

The observer deliberately reuses the answer and citation rules from
``app.query``.  It only decides whether an already executed Demand still has
an allowed evidence path that can be tried once more.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from app.l2.models import ExecutionFact, ExecutionFactStatus, PlanStep, StepType
from app.query import MAX_CITATIONS, QueryIntent, _store_failed, answer_from_hits, filter_vector_hits
from app.question_pipeline import QuestionPlan


@dataclass(frozen=True)
class EvidenceObservation:
    """The evidence state for one Demand after a plan has run."""

    demand_index: int
    answer_status: str
    sufficient: bool
    required_paths: tuple[str, ...] = ()
    executed_paths: tuple[str, ...] = ()
    missing_paths: tuple[str, ...] = ()
    can_replan: bool = False
    reason: str = ""
    keyword_error: bool = False
    vector_ok: bool = True
    hit_leaf_ids: tuple[str, ...] = ()
    result: dict[str, Any] = field(default_factory=dict)

    @property
    def remaining_paths(self) -> tuple[str, ...]:
        """Alias used by replanning callers when describing the evidence gap."""

        return self.missing_paths


class EvidenceObserver:
    """Read execution facts without adding a second evidence scoring system."""

    def __init__(self, *, limit: int = MAX_CITATIONS) -> None:
        self.limit = max(1, min(int(limit), MAX_CITATIONS))

    def observe(
        self,
        question_plan: QuestionPlan,
        *,
        demand_index: int = 0,
        query: str | None = None,
        question_type: str | None = None,
        facts: Iterable[ExecutionFact | Mapping[str, Any]] = (),
        steps: Sequence[PlanStep] = (),
        keyword_hits: Iterable[Mapping[str, Any]] = (),
        vector_hits: Iterable[Mapping[str, Any]] = (),
        keyword_error: bool = False,
        vector_ok: bool = True,
        replan_count: int = 0,
        replan_budget: int = 1,
    ) -> EvidenceObservation:
        """Observe one Demand and report whether a bounded replan is useful."""

        if demand_index < 0 or demand_index >= len(question_plan.demands):
            return EvidenceObservation(
                demand_index=demand_index,
                answer_status="failed",
                sufficient=False,
                reason="demand_missing",
            )

        demand = question_plan.demands[demand_index]
        required = _required_paths(demand.paths)
        fact_rows = list(facts)
        executed = _executed_paths(fact_rows, steps, demand_index)
        missing = tuple(path for path in required if path not in executed)

        keyword_rows = [dict(item) for item in keyword_hits]
        vector_rows = [dict(item) for item in vector_hits]
        current_query = query or demand.text
        current_type = question_type or demand.question_type
        eligible = filter_vector_hits(current_type, keyword_rows, vector_rows)
        if keyword_error:
            result = _store_failed(QueryIntent("knowledge_qa", current_type, None))
        else:
            result = answer_from_hits(
                current_query,
                keyword_rows,
                eligible,
                limit=self.limit,
                vector_ok=vector_ok,
            )
        output = result.get("output") if isinstance(result, dict) else None
        result_status = result.get("status") if isinstance(result, dict) else None
        if keyword_error or result_status == "failed":
            answer_status = "failed"
        else:
            answer_status = str(output.get("answer_status") or "failed") if isinstance(output, dict) else "failed"
        blocking_missing = tuple(
            path for path in missing if not _is_optional_path(demand.paths, path)
        )
        sufficient = not blocking_missing and answer_status in {"answered", "conflict", "not_found"}
        budget_available = int(replan_count) < max(0, int(replan_budget))
        can_replan = (
            question_plan.route == "knowledge"
            and bool(missing)
            and answer_status not in {"out_of_scope", "need_clarify"}
            and (answer_status not in {"answered", "conflict"} or bool(blocking_missing))
            and budget_available
        )
        if sufficient:
            reason = "evidence_sufficient" if answer_status in {"answered", "conflict"} else "all_paths_exhausted"
        elif can_replan:
            reason = "evidence_insufficient"
        elif missing:
            reason = "replan_budget_exhausted" if not budget_available else "missing_path_not_replanable"
        else:
            reason = "retrieval_failed" if keyword_error else "all_paths_exhausted"
        hit_ids = _hit_ids(keyword_rows + vector_rows)
        return EvidenceObservation(
            demand_index=demand_index,
            answer_status=answer_status,
            sufficient=sufficient,
            required_paths=required,
            executed_paths=tuple(path for path in required if path in executed),
            missing_paths=missing,
            can_replan=can_replan,
            reason=reason,
            keyword_error=bool(keyword_error),
            vector_ok=bool(vector_ok),
            hit_leaf_ids=hit_ids,
            result=result if isinstance(result, dict) else {},
        )


def observe_evidence(
    question_plan: QuestionPlan,
    **kwargs: Any,
) -> EvidenceObservation:
    """Functional convenience wrapper for callers that do not retain an observer."""

    return EvidenceObserver(limit=int(kwargs.pop("limit", MAX_CITATIONS))).observe(
        question_plan,
        **kwargs,
    )


def _required_paths(decision: Any) -> tuple[str, ...]:
    if decision is None:
        return ()
    paths: list[str] = []
    if decision.path1:
        paths.append("ontology")
    if decision.path2:
        paths.append("relation")
    if decision.path3:
        paths.append("vector")
    return tuple(paths)


def _is_optional_path(decision: Any, path: str) -> bool:
    return path == "vector" and decision is not None and decision.path3_mode == "optional"


def _executed_paths(
    facts: Sequence[ExecutionFact | Mapping[str, Any]],
    steps: Sequence[PlanStep],
    demand_index: int,
) -> set[str]:
    step_by_id = {step.step_id: step for step in steps}
    fact_by_id: dict[str, ExecutionFact] = {}
    parsed_facts: list[ExecutionFact] = []
    for raw in facts:
        fact = raw if isinstance(raw, ExecutionFact) else _fact_from_mapping(raw)
        if fact is not None:
            parsed_facts.append(fact)
            fact_by_id[fact.step_id] = fact
    executed: set[str] = set()
    for fact in parsed_facts:
        if fact.demand_index != demand_index:
            continue
        if fact.status is not ExecutionFactStatus.DONE:
            continue
        step = step_by_id.get(fact.step_id)
        if step is not None and step.step_type is not StepType.KNOWLEDGE:
            continue
        if step is not None and step.action == "verify_and_fetch":
            # Verification belongs to the ontology branch.  Its relation path
            # value is an implementation detail and must not satisfy path 2.
            # A verification fact cannot make a failed ontology dependency
            # look successful.
            ontology_dependencies = [
                dependency
                for dependency in step.depends_on
                if step_by_id.get(dependency) is not None
                and step_by_id[dependency].action == "align_and_traverse"
            ]
            if any(
                fact_by_id.get(dependency) is None
                or fact_by_id[dependency].status is not ExecutionFactStatus.DONE
                for dependency in ontology_dependencies
            ):
                continue
            executed.add("ontology")
            continue
        if step is None and fact.step_id.endswith("-verify"):
            executed.add("ontology")
            continue
        if fact.path:
            executed.add(str(fact.path))
    return executed


def _fact_from_mapping(value: Mapping[str, Any]) -> ExecutionFact | None:
    try:
        return ExecutionFact.model_validate(value)
    except Exception:
        return None


def _hit_ids(rows: Sequence[Mapping[str, Any]]) -> tuple[str, ...]:
    found: list[str] = []
    seen: set[str] = set()
    for row in rows:
        value = row.get("leaf_id")
        if value in (None, ""):
            continue
        leaf_id = str(value)
        if leaf_id not in seen:
            seen.add(leaf_id)
            found.append(leaf_id)
    return tuple(found)


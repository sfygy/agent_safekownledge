"""Which knowledge paths a Demand requires and which ones actually ran."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.l2.models import ExecutionFact, ExecutionFactStatus, PlanStep, StepType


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

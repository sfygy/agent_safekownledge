"""Read one turn before any search and plan its retrieval paths.

``preflight_query`` never asks the model. Negative and false-premise flags
can sit on a knowledge question, including one piece of a compound question;
they do not outrank clarify. ``retrieval_plan`` is step 5 for one demand.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.query.semantics import SemanticQuery, _semantic_from_plan


@dataclass(frozen=True)
class RetrievalPlan:
    """The path choices for one knowledge sub-question."""

    question_type: str
    path1: bool
    path2: bool = True
    path3: bool = True
    vector_is_recall_only: bool = False


@dataclass(frozen=True)
class Preflight:
    """One local reading of a question before any search.

    ``route`` is emergency, realtime_query, clarify, or knowledge. Negative
    and false-premise flags can sit on a knowledge question, including one
    piece of a compound question. They do not outrank clarify.
    """

    route: str
    compound: bool = False
    negative: bool = False
    false_premise: bool = False
    sub_questions: tuple[str, ...] = ()
    topic: str = ""
    premise_tokens: tuple[str, ...] = ()
    question_type: str | None = None
    entities: tuple[str, ...] = ()
    conditions: tuple[str, ...] = ()
    negations: tuple[str, ...] = ()
    references: tuple[str, ...] = ()
    context_relations: tuple[str, ...] = ()
    semantic: SemanticQuery | None = None
    retrieval: RetrievalPlan | None = None


def retrieval_plan(
    query: str,
    *,
    object_ids: list[str] | None = None,
    ontology_pack: dict[str, Any] | None = None,
    semantic: SemanticQuery | None = None,
) -> RetrievalPlan | None:
    """Step 5 for one demand. A compound question has no single plan."""

    from app.question_pipeline import understand_question

    if semantic is not None and semantic.query:
        query = semantic.query
    plan = understand_question(query, object_ids, ontology_pack)
    if plan.route != "knowledge" or len(plan.demands) != 1 or plan.demands[0].paths is None:
        return None
    demand = plan.demands[0]
    paths = demand.paths
    assert paths is not None
    return RetrievalPlan(
        question_type=demand.question_type,
        path1=paths.path1,
        path2=paths.path2,
        path3=paths.path3,
        vector_is_recall_only=paths.path3_mode == "recall_only",
    )


def preflight_query(
    query: str,
    object_ids: list[str] | None = None,
    ontology_pack: dict[str, Any] | None = None,
) -> Preflight:
    """Read one turn before search. The model is not asked."""

    from app.question_pipeline import understand_question

    plan = understand_question(query, object_ids, ontology_pack)
    semantic = _semantic_from_plan(query, plan, object_ids)
    if plan.route != "knowledge":
        return Preflight(
            plan.route,
            topic=semantic.topic,
            premise_tokens=semantic.premise_tokens,
            question_type=semantic.question_type,
            entities=semantic.entities,
            conditions=semantic.conditions,
            negations=semantic.negations,
            references=semantic.references,
            context_relations=semantic.context_relations,
            semantic=semantic,
        )
    retrieval = None
    if len(plan.demands) == 1 and plan.demands[0].paths is not None:
        paths = plan.demands[0].paths
        retrieval = RetrievalPlan(
            question_type=plan.demands[0].question_type,
            path1=paths.path1,
            path2=paths.path2,
            path3=paths.path3,
            vector_is_recall_only=paths.path3_mode == "recall_only",
        )
    return Preflight(
        "knowledge",
        compound=len(plan.demands) > 1,
        negative=any(item.negation_topic for item in plan.demands),
        false_premise=any(item.premise_tokens for item in plan.demands),
        sub_questions=tuple(item.text for item in plan.demands) if len(plan.demands) > 1 else (),
        topic=semantic.topic,
        premise_tokens=semantic.premise_tokens,
        question_type=semantic.question_type,
        entities=semantic.entities,
        conditions=semantic.conditions,
        negations=semantic.negations,
        references=semantic.references,
        context_relations=semantic.context_relations,
        semantic=semantic,
        retrieval=retrieval,
    )

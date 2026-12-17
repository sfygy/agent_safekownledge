"""Step 1 view: intent, entities, conditions, negation, anaphora, and context.

This is a deterministic reading of the question before any retrieval call.
The ten-type is filled only when every demand shares one type.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.query.intent import QueryIntent, classify_query


@dataclass(frozen=True)
class SemanticQuery:
    """Deterministic semantic reading used before any retrieval call."""

    query: str
    intent: QueryIntent
    question_type: str | None
    entities: tuple[str, ...] = ()
    conditions: tuple[str, ...] = ()
    negations: tuple[str, ...] = ()
    references: tuple[str, ...] = ()
    context_relations: tuple[str, ...] = ()
    premise_tokens: tuple[str, ...] = ()
    topic: str = ""


def _flat_entities(question: str, object_ids: list[str] | None) -> tuple[str, ...]:
    from app.question_pipeline import extract_entities

    entities = extract_entities(question, object_ids)
    found: list[str] = []
    for group in (
        entities.object_ids,
        entities.tags,
        entities.equipment,
        entities.posts,
        entities.areas,
        entities.work_types,
        entities.hazards,
    ):
        for item in group:
            if item not in found:
                found.append(item)
    return tuple(found)


def _semantic_from_plan(query: str, plan: Any, object_ids: list[str] | None) -> SemanticQuery:
    """Step 1 view. The ten-type is filled only when every demand shares one type."""

    from app.question_pipeline import anaphora_mention, special_reading

    intent = classify_query(query)
    reading = special_reading(query)
    topic = next((item.negation_topic for item in plan.demands if item.negation_topic), reading.negation_topic)
    tokens = next((item.premise_tokens for item in plan.demands if item.premise_tokens), reading.premise_tokens)
    constraints = next((item.constraints for item in plan.demands if item.constraints), reading.constraints)
    types = {item.question_type for item in plan.demands}
    question_type = next(iter(types)) if len(types) == 1 else None
    mention = anaphora_mention(query)
    return SemanticQuery(
        query=query,
        intent=intent,
        question_type=question_type,
        entities=_flat_entities(query, object_ids),
        conditions=constraints,
        negations=(topic,) if topic else (),
        references=(mention,) if mention else (),
        context_relations=(plan.context_relation,) if plan.context_relation else (),
        premise_tokens=tokens,
        topic=topic,
    )


def parse_semantics(
    query: str,
    object_ids: list[str] | None = None,
    ontology_pack: dict[str, Any] | None = None,
) -> SemanticQuery:
    """Step 1. Intent, entities, conditions, negation, anaphora, and context."""

    from app.question_pipeline import understand_question

    plan = understand_question(query, object_ids, ontology_pack)
    return _semantic_from_plan(query, plan, object_ids)


semantic_parse = parse_semantics

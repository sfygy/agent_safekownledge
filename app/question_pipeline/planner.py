"""The reading of one turn: parse, split, classify, then attach special semantics.

Retrieval happens later. The ten-type classification comes from
``app.query.classify_query``; this module only reads the plan around it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.question_pipeline.classifiers import special_reading
from app.question_pipeline.decomposer import _context_relation, _needs_clarify, anaphora_mention, split_demands
from app.question_pipeline.entities import _clean_ids, _compact
from app.question_pipeline.path_router import PathDecision, decide_paths
from app.question_pipeline.rules import _EQUIPMENT_CATALOG, _UNSPECIFIED_CARD


@dataclass(frozen=True)
class Demand:
    text: str
    question_type: str
    negation_topic: str = ""
    premise_tokens: tuple[str, ...] = ()
    constraints: tuple[str, ...] = ()
    paths: PathDecision | None = None


@dataclass(frozen=True)
class QuestionPlan:
    """Reading of one turn. ``route`` is emergency, realtime_query, clarify, or knowledge."""

    route: str
    demands: tuple[Demand, ...] = ()
    context_relation: str = ""


def _demand(text: str, object_ids: tuple[str, ...], aligned: bool) -> Demand:
    from app.query import classify_query

    intent = classify_query(text)
    kind = intent.question_type if intent.scope == "knowledge_qa" and intent.question_type else "条款规定类"
    reading = special_reading(text)
    return Demand(
        text=text,
        question_type=kind,
        negation_topic=reading.negation_topic,
        premise_tokens=reading.premise_tokens,
        constraints=reading.constraints,
        paths=decide_paths(text, kind, aligned=aligned, object_ids=list(object_ids)),
    )


def understand_question(
    question: str,
    object_ids: list[str] | None = None,
    ontology_pack: dict[str, Any] | None = None,
) -> QuestionPlan:
    """Parse, split, classify, then attach special semantics. Retrieval is later."""

    from app.ontology import pack_has_objects
    from app.query import classify_query

    ids = _clean_ids(object_ids)
    intent = classify_query(question)
    if intent.scope != "knowledge_qa":
        return QuestionPlan(intent.scope)
    compact = _compact(question)
    aligned = pack_has_objects(ontology_pack)
    demands = tuple(_demand(part, ids, aligned) for part in split_demands(question))
    unresolved = any(_needs_clarify(_compact(item.text), ids) for item in demands)
    return QuestionPlan(
        "clarify" if unresolved else "knowledge",
        demands,
        _context_relation(compact, ids, unresolved),
    )


def cards_for_mention(
    mention: str,
    catalog: tuple[tuple[str, str, tuple[str, ...]], ...] | None = None,
) -> list[dict[str, str]]:
    """Type cards only. The id is never written as an equipment instance."""

    rows = _EQUIPMENT_CATALOG if catalog is None else catalog
    if not rows:
        return [dict(_UNSPECIFIED_CARD)]
    best: tuple[int, str, str] | None = None
    for card_id, label, aliases in rows:
        for alias in aliases:
            if mention and (mention == alias or mention.startswith(alias) or alias.startswith(mention)):
                if best is None or len(alias) > best[0]:
                    best = (len(alias), card_id, label)
    if best is None:
        return [dict(_UNSPECIFIED_CARD)]
    return [{"id": best[1], "label": best[2]}]


def clarify_result(question: str) -> dict[str, Any]:
    """Ask which equipment is meant. No path runs and no clause is guessed."""

    from app.query import classify_query

    intent = classify_query(question)
    mention = anaphora_mention(question)
    if mention:
        speech = f"无法确定所指的{mention}，请补充位号或设备类型。"
    else:
        speech = "无法确定所指设备，请补充位号或设备类型。"
    return {
        "status": "need_clarify",
        "speech": speech,
        "output": {
            "answer_status": "need_clarify",
            "question_type": intent.question_type,
            "paths_used": [],
            "citations": [],
            "conflicts": [],
            "suggest_intent": None,
        },
        "cards": cards_for_mention(mention),
    }

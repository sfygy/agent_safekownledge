"""Six reading steps for one knowledge question.

The steps stay in this order: parse (``entities``), split independent demands
(``decomposer``), assign one of the ten types to each demand, then mark
negation, false premises, conditions, and anaphora without turning those marks
into an eleventh type (``classifiers``). Path choice follows the design table
(``path_router``), and ``planner`` reads the whole turn. Static term lists and
the path table come from ``app/configs/question_rules.yaml`` through ``rules``.
Evidence checks live with citation assembly.

The private helpers stay importable from ``app.question_pipeline`` for callers
that used the single-module layout.
"""

from app.question_pipeline.classifiers import (
    _PREMISE_TOKEN,
    SpecialReading,
    _constraint_present,
    evidence_constraints,
    leaf_matches_constraints,
    negation_topic,
    premise_tokens,
    special_reading,
)
from app.question_pipeline.decomposer import (
    _VAGUE_REFERENCE,
    _alias_at_start,
    _context_relation,
    _equipment_at_start,
    _needs_clarify,
    _subject,
    anaphora_mention,
    split_demands,
)
from app.question_pipeline.entities import (
    _EQUIPMENT_TAG,
    Entities,
    _clean_ids,
    _compact,
    _find_terms,
    extract_entities,
    has_scope_entity,
)
from app.question_pipeline.path_router import PathDecision, decide_paths, path1_should_run
from app.question_pipeline.planner import (
    Demand,
    QuestionPlan,
    _demand,
    cards_for_mention,
    clarify_result,
    understand_question,
)
from app.question_pipeline.rules import (
    _AREAS,
    _ASKS_FOR_CONDITIONS,
    _CLARIFY_EQUIPMENT,
    _COMPOUND_CUES,
    _ENV_CONDITIONS,
    _EQUIPMENT,
    _EQUIPMENT_CATALOG,
    _FALSE_NEGATION,
    _HAZARDS,
    _NEGATIVE_MARKERS,
    _PATH1_ALWAYS,
    _PATH1_NEVER,
    _PATH3_MODE,
    _POSTS,
    _PREMISE_CUE,
    _PROCEDURE_CUES,
    _UNSPECIFIED_CARD,
    _VENTILATION_ABSENT,
    _VENTILATION_PRESENT,
    _WORK_TYPES,
)

__all__ = [
    "Demand",
    "Entities",
    "PathDecision",
    "QuestionPlan",
    "SpecialReading",
    "anaphora_mention",
    "cards_for_mention",
    "clarify_result",
    "decide_paths",
    "evidence_constraints",
    "extract_entities",
    "has_scope_entity",
    "leaf_matches_constraints",
    "negation_topic",
    "path1_should_run",
    "premise_tokens",
    "special_reading",
    "split_demands",
    "understand_question",
]

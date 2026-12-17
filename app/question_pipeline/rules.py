"""Static rule data for the reading steps, read from ``app/configs/question_rules.yaml``.

Term order is the match order used by the readers, so every sequence keeps
the order of the configuration file. The regular expressions and the
judgement logic stay in the modules that use this data.
"""

from __future__ import annotations

from app.configs import load_question_rules_config

_CONFIG = load_question_rules_config()

_COMPOUND_CUES = tuple(_CONFIG.reading.compound_cues)
_FALSE_NEGATION = tuple(_CONFIG.reading.false_negation)
_NEGATIVE_MARKERS = tuple(_CONFIG.reading.negative_markers)
_ASKS_FOR_CONDITIONS = tuple(_CONFIG.reading.asks_for_conditions)
_PREMISE_CUE = tuple(_CONFIG.reading.premise_cues)
_PROCEDURE_CUES = tuple(_CONFIG.reading.procedure_cues)
_VENTILATION_ABSENT = tuple(_CONFIG.reading.ventilation_absent)
_VENTILATION_PRESENT = _CONFIG.reading.ventilation_present

_WORK_TYPES = tuple(_CONFIG.entities.work_types)
_EQUIPMENT = tuple(_CONFIG.entities.equipment)
_HAZARDS = tuple(_CONFIG.entities.hazards)
_POSTS = tuple(_CONFIG.entities.posts)
_AREAS = tuple(_CONFIG.entities.areas)
_ENV_CONDITIONS = tuple(_CONFIG.entities.env_conditions)
_CLARIFY_EQUIPMENT = tuple(_CONFIG.entities.clarify_equipment)

# id is an equipment type, never an instance object id.
_EQUIPMENT_CATALOG = tuple(
    (item.id, item.label, tuple(item.aliases)) for item in _CONFIG.entities.equipment_catalog
)
_UNSPECIFIED_CARD = _CONFIG.entities.unspecified_card.model_dump()

# Path 3 still runs for every knowledge type: the design runs path 2 and path 3
# by default. recall_only is an evidence rule. optional means a vector miss
# does not by itself fail the answer.
_PATH3_MODE = dict(_CONFIG.paths.path3_mode)
_PATH1_NEVER = frozenset(_CONFIG.paths.path1_never)
_PATH1_ALWAYS = frozenset(_CONFIG.paths.path1_always)

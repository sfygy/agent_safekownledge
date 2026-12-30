"""Static cue words, question-type rules, leaf-type pools, and default limits.

Read from ``app/configs/question_rules.yaml``. List order is the match order,
so every sequence keeps the order of the configuration file. The regular
expressions, the scope order, fusion, and selection stay in the modules that
use this data.
"""

from __future__ import annotations

from app.configs import load_question_rules_config

_CONFIG = load_question_rules_config()

MAX_CITATIONS = _CONFIG.selection.max_citations
# Path 2 adds 15 when the whole question occurs in the leaf text, and 20
# when it occurs in the title or locator. Anything below that is character
# overlap, so path 3 is allowed to rank those hits.
_STRONG_KEYWORD_SCORE = _CONFIG.selection.strong_keyword_score
_RECALL_FLOOR = _CONFIG.selection.recall_floor

_EMERGENCY_MARKERS = tuple(_CONFIG.intent.emergency_markers)
_REALTIME_MARKERS = tuple(_CONFIG.intent.realtime_markers)
_REALTIME_CONTEXT = _CONFIG.intent.realtime_context
# A how-to, a limit, or a rule question can name a valve or DCS and still stay
# inside knowledge Q&A. These cues outrank a matched control pattern. A bare
# “应” is not a cue: it also matches 响应, 对应 and 供应. 泄漏, 应急, 检查 and
# 确认 occur inside imperatives, so they do not by themselves keep a command.
_KNOWLEDGE_CUES = tuple(_CONFIG.intent.knowledge_cues)
_OPENING_QUESTION_CUES = tuple(_CONFIG.intent.opening_question_cues)
_EQUIPMENT_HINTS = tuple(_CONFIG.intent.equipment_hints)
_FULL_QUESTION_CUES = tuple(_CONFIG.intent.full_question_cues)
_OUT_OF_SCOPE_SPEECH = dict(_CONFIG.intent.out_of_scope_speech)

# First match wins. Scope is decided before these rules.
_QUESTION_TYPE_RULES = tuple((rule.type, tuple(rule.markers)) for rule in _CONFIG.question_types)

_EXCLUSIVE_LEAF_TYPES = {
    kind: frozenset(types) for kind, types in _CONFIG.selection.exclusive_leaf_types.items()
}
_BOOST_LEAF_TYPES = {
    kind: frozenset(types) for kind, types in _CONFIG.selection.boost_leaf_types.items()
}
# Path 3 still runs for these types, but a vector leaf can be merged only when
# path 2 returned the same leaf. The other seven knowledge types may cite a
# vector leaf after its KingbaseES lookup has succeeded.
_VECTOR_RECALL_ONLY = frozenset(_CONFIG.selection.vector_recall_only)

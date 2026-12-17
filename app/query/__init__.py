"""Answer one question from the internal graph.

A question is parsed, split into independent demands, classified into one of
the ten types, then marked for negation, false premises, conditions, and
anaphora. Path 2 and path 3 run for a knowledge question. Path 1 follows the
design table. Quotes stay inside KingbaseES leaf text.

The package is split by responsibility: ``intent`` and ``question_types``
read the question, ``vector_gate`` and ``ranking`` shape the hit pool,
``selection`` chooses the citations, ``composer`` assembles the answer,
``context`` carries a short supplement across turns, ``semantics`` and
``preflight`` expose the pre-search readings, ``graph_bridge`` and
``compound`` enter the L1 graph, ``l2_*`` drive the L2 attempts, and
``orchestrator`` is the entry. Static cue words and limits come from
``app/configs/question_rules.yaml`` through ``rules``; the runtime switches
live in ``switches``.

Every name of the single-module layout stays importable from ``app.query``,
including the private helpers the tests patch.
"""

from app.citations import (
    _BOILERPLATE,
    _LOWER_BOUND,
    _PREMISE_SENTENCE,
    _UPPER_BOUND,
    _as_decimal,
    _bound_kind,
    _citation,
    _order_for_speech,
    _quote_block,
    _stricter,
    compose_speech,
    find_conflicts,
    unquoted_residue,
)
from app.config import (
    DEFAULT_CONCEPT_EXCLUSIVE_MODE,
    DEFAULT_FUSION_KEEP_RATIO,
    DEFAULT_FUSION_KEYWORD_WEIGHT,
    DEFAULT_FUSION_MODE,
    DEFAULT_FUSION_PRIORITY_WEIGHT,
    DEFAULT_FUSION_RRF_K,
    DEFAULT_FUSION_VECTOR_WEIGHT,
    DEFAULT_VECTOR_GATE_MODE,
    DEFAULT_VECTOR_MIN_SCORE,
)
from app.fusion import fusion_scores, rank_positions, rows_by_rank
from app.query.composer import (
    _completed,
    _empty_output,
    _not_found_speech,
    _out_of_scope,
    _prepend_premise,
    _store_failed,
    answer_from_hits,
    not_found_result,
    out_of_scope_result,
)
from app.query.compound import _answer_compound, _merge_compound_parts, _speech_for_kept
from app.query.context import (
    _apply_supplement,
    _is_full_question,
    _merge_prior_piece,
    _prior_user_texts,
    contextualize_question,
)
from app.query.graph_bridge import _answer_without_l2_plan, _invoke_graph, _l1_after_executor_failure, _object_ids
from app.query.intent import _CONTROL_PATTERNS, QueryIntent, _compact, _folded_latin, _is_equipment_control, classify_query
from app.query.l2_abort import L2AttemptAborted, RetryableL2Execution, _l2_aborted, _raise_if_l2_aborted
from app.query.l2_attempts import (
    _answer_knowledge_with_l2_attempts,
    _l2_attempt_budget,
    _l2_planner_enabled,
    _publish_l2_plan,
)
from app.query.l2_execution import _execute_l2_plan, _execution_failure_is_retryable, _l2_executor_enabled
from app.query.l2_plan_parse import _build_l2_fallback, _coerce_l2_plan
from app.query.l2_planning import (
    _call_planner,
    _plan_accepts,
    _provider_owns_attempt_budget,
    _rule_plan_or_none,
    _take_l2_plan,
)
from app.query.orchestrator import _resolve_l2_settings, answer_question
from app.query.parts import _allocate_citations, _citation_rows, _merge_ontology
from app.query.preflight import Preflight, RetrievalPlan, preflight_query, retrieval_plan
from app.query.question_types import (
    _ARABIC_DIGIT,
    _ARTICLE_NUMBER,
    _CHINESE_DIGITS,
    _CN_NUMERIC,
    _CN_NUMERIC_CHARS,
    _ITEM_NUMBER,
    _METHOD_NUMBER,
    _chinese_number,
    _locator_key,
    has_numeric_expression,
)
from app.query.ranking import _competitive, _fused_scores, _fusion_rrf_k, _rank_key, merge_hits
from app.query.rules import (
    _BOOST_LEAF_TYPES,
    _EMERGENCY_MARKERS,
    _EQUIPMENT_HINTS,
    _EXCLUSIVE_LEAF_TYPES,
    _FULL_QUESTION_CUES,
    _KNOWLEDGE_CUES,
    _OPENING_QUESTION_CUES,
    _OUT_OF_SCOPE_SPEECH,
    _QUESTION_TYPE_RULES,
    _REALTIME_MARKERS,
    _RECALL_FLOOR,
    _STRONG_KEYWORD_SCORE,
    _VECTOR_RECALL_ONLY,
    MAX_CITATIONS,
)
from app.query.selection import (
    _SELECT_DIAGNOSTICS,
    _complete_limit,
    _focus_text,
    get_last_select_diagnostics,
    select_citations,
)
from app.query.semantics import SemanticQuery, _flat_entities, _semantic_from_plan, parse_semantics, semantic_parse
from app.query.switches import (
    _env_choice,
    _env_float,
    _exclusive_leaf_types,
    _priority_leaf_types,
    concept_exclusive_mode,
    fusion_mode,
    vector_gate_mode,
    vector_min_score,
)
from app.query.vector_gate import filter_vector_hits

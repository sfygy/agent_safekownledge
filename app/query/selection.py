"""Choose the leaves whose original text can be cited.

A pool is narrowed by stated conditions, negation, exclusive leaf types, and
numeric expressions, and each narrowing falls back when it is empty. The
remaining pool is ordered by fusion mode and cut to the citation limit. A
snapshot of what fired is written to a per-context variable for funnel logs.
"""

from __future__ import annotations

from contextvars import ContextVar
from typing import Any

from app.query.intent import _compact
from app.query.question_types import _locator_key, has_numeric_expression
from app.query.ranking import _competitive, _fused_scores, _rank_key
from app.query.rules import _BOOST_LEAF_TYPES, _STRONG_KEYWORD_SCORE, MAX_CITATIONS
from app.query.switches import _exclusive_leaf_types, _priority_leaf_types, concept_exclusive_mode, fusion_mode

# Per-context snapshot written by ``select_citations`` for funnel logs.
# A fresh dict is stored each call so concurrent threads cannot clear/update a
# shared mutable module dict.
_SELECT_DIAGNOSTICS: ContextVar[dict[str, Any] | None] = ContextVar(
    "lng_select_diagnostics",
    default=None,
)


def get_last_select_diagnostics() -> dict[str, Any]:
    """Return a shallow copy of the current context's selection diagnostics."""

    snapshot = _SELECT_DIAGNOSTICS.get()
    if not snapshot:
        return {}
    copied = dict(snapshot)
    fired = copied.get("fallback_fired")
    if isinstance(fired, list):
        copied["fallback_fired"] = list(fired)
    chosen = copied.get("chosen_leaf_ids")
    if isinstance(chosen, list):
        copied["chosen_leaf_ids"] = list(chosen)
    return copied


def _complete_limit(hit: dict[str, Any]) -> bool:
    return all(hit.get(name) not in (None, "") for name in ("limit_value", "limit_unit", "limit_condition"))


def _numeric_pool(incoming: list[dict[str, Any]], fallback_fired: list[str]) -> list[dict[str, Any]]:
    complete = [hit for hit in incoming if _complete_limit(hit)]
    if complete:
        return complete
    numbered = [hit for hit in incoming if has_numeric_expression(str(hit.get("text") or ""))]
    if not numbered:
        fallback_fired.append("numeric_all")
        return incoming
    # A digit alone is weak evidence for enumeration or scope questions.
    # Keep the shared leader only if it also survived explicit constraints.
    for hit in incoming:
        if hit.get("keyword_rank") == hit.get("vector_rank") == 1 and hit not in numbered:
            numbered.append(hit)
    return numbered


def _focus_text(query: str) -> str:
    compact = _compact(query)
    for marker in ("什么是", "什么意思", "指的是", "的含义", "含义", "的定义", "定义"):
        compact = compact.replace(marker, "")
    return compact


def select_citations(
    hits: list[dict[str, Any]],
    question_type: str,
    limit: int,
    query: str = "",
) -> list[dict[str, Any]]:
    """Choose leaves whose original text can be cited.

    Exclusive definition/case pools, numeric expression pools, and negation
    pools fall back when empty: constraints restore the pre-filter set;
    negation prefers named ``shall_not``, then any ``shall_not``, then topic
    mentions, then all candidates; exclusive types prefer definition/case,
    then ``clause``, then all; numeric prefers complete limit fields, then
    leaves with a numeric expression, then all.
    """

    from app.question_pipeline import leaf_matches_constraints, special_reading

    reading = special_reading(query) if query else None
    incoming = list(hits)
    fallback_fired: list[str] = []
    if reading is not None and reading.constraints:
        constrained = [hit for hit in incoming if leaf_matches_constraints(hit, reading.constraints)]
        if constrained:
            incoming = constrained
        else:
            fallback_fired.append("constraint")

    if reading is not None and reading.negation_topic:
        topic = reading.negation_topic
        forbid = [hit for hit in incoming if hit.get("obligation") == "shall_not"]
        named = [hit for hit in forbid if topic in _compact(str(hit.get("text") or ""))]
        named_any = [hit for hit in incoming if topic in _compact(str(hit.get("text") or ""))]
        if named:
            pool = named
        elif forbid:
            pool = forbid
            fallback_fired.append("negation_shall_not")
        elif named_any:
            pool = named_any
            fallback_fired.append("negation_topic")
        else:
            pool = incoming
            fallback_fired.append("negation_all")
    else:
        exclusive = _exclusive_leaf_types(question_type)
        if exclusive is not None:
            preferred = [hit for hit in incoming if hit.get("leaf_type") in exclusive]
            focus = _focus_text(query)
            if preferred:
                pool = preferred
                if question_type == "概念原理类" and len(focus) >= 2:
                    named = [hit for hit in preferred if focus in _compact(hit.get("text") or "")]
                    if named:
                        pool = named
            else:
                related = [hit for hit in incoming if hit.get("leaf_type") == "clause"]
                if related:
                    pool = related
                    fallback_fired.append("exclusive_clause")
                else:
                    pool = incoming
                    fallback_fired.append("exclusive_all")
        elif question_type == "数值参数类":
            pool = _numeric_pool(incoming, fallback_fired)
        else:
            pool = incoming

    boost = _BOOST_LEAF_TYPES.get(question_type, frozenset())
    priority = _priority_leaf_types(question_type)
    mode = fusion_mode()
    pool.sort(key=lambda hit: _locator_key(str(hit.get("locator") or "")))
    if mode == "rrf":
        scores = _fused_scores(hits, boost, priority)
        pool.sort(key=lambda hit: -scores.get(str(hit.get("leaf_id") or ""), 0.0))
        ranked = _competitive(pool, scores)
        strong_truncated = False
    else:
        pool.sort(key=lambda hit: _rank_key(hit, boost, priority), reverse=True)
        strong = [hit for hit in pool if float(hit.get("keyword_score") or 0) >= _STRONG_KEYWORD_SCORE]
        ranked = strong or pool
        strong_truncated = bool(strong) and len(strong) < len(pool)
    chosen = ranked[: max(1, min(limit, MAX_CITATIONS))]
    _SELECT_DIAGNOSTICS.set(
        {
            "fallback_fired": list(fallback_fired),
            "pool_size_after": len(pool),
            "strong_hit_truncated": strong_truncated,
            "fusion_mode": mode,
            "concept_exclusive_mode": concept_exclusive_mode(),
            "chosen_leaf_ids": [str(hit.get("leaf_id") or "") for hit in chosen],
        }
    )
    return chosen

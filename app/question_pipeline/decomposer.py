"""Step 2: split independent demands and read anaphora.

A demand is split off only when at least two pieces each ask something. A
demonstrative such as 那台 without a resolvable equipment is an unresolved
anaphora, which the planner turns into a clarify route.
"""

from __future__ import annotations

import re

from app.question_pipeline.entities import _EQUIPMENT_TAG, _compact
from app.question_pipeline.rules import _CLARIFY_EQUIPMENT, _COMPOUND_CUES, _EQUIPMENT_CATALOG

_VAGUE_REFERENCE = re.compile(r"(那台|这台|这个|那个)([\u4e00-\u9fffA-Za-z0-9]{1,8})")


def _alias_at_start(tail: str) -> str:
    best = ""
    for _card_id, _label, aliases in _EQUIPMENT_CATALOG:
        for alias in aliases:
            if tail.startswith(alias) and len(alias) > len(best):
                best = alias
    return best


def _equipment_at_start(tail: str) -> str:
    best = ""
    for term in _CLARIFY_EQUIPMENT:
        if tail.startswith(term) and len(term) > len(best):
            best = term
    return best


def anaphora_mention(question: str) -> str:
    """Equipment word after a demonstrative. Empty when the tail names no equipment."""

    match = _VAGUE_REFERENCE.search(_compact(question))
    if match is None:
        return ""
    tail = match.group(2)
    return _alias_at_start(tail) or _equipment_at_start(tail)


def _needs_clarify(compact: str, object_ids: tuple[str, ...]) -> bool:
    if object_ids or _EQUIPMENT_TAG.search(compact):
        return False
    match = _VAGUE_REFERENCE.search(compact)
    if match is None:
        return False
    pronoun, tail = match.group(1), match.group(2)
    if pronoun in {"那台", "这台"}:
        return True
    return _alias_at_start(tail) != "" or _equipment_at_start(tail) != ""


def _context_relation(compact: str, object_ids: tuple[str, ...], unresolved: bool) -> str:
    if _VAGUE_REFERENCE.search(compact) is None:
        return ""
    if unresolved:
        return "unresolved_anaphora"
    if object_ids:
        return "object_ids_resolve_anaphora"
    if _EQUIPMENT_TAG.search(compact):
        return "tag_resolves_anaphora"
    return ""


def _subject(first: str) -> str:
    indexes = [first.find(cue) for cue in _COMPOUND_CUES if first.find(cue) > 0]
    if not indexes:
        return ""
    subject = first[: min(indexes)].strip("的")
    if len(subject) < 2:
        return ""
    return subject


def split_demands(question: str) -> tuple[str, ...]:
    """Split on enumeration only when at least two pieces each ask something."""

    parts = [part.strip(" ？?。！!") for part in re.split(r"[、；;]", question)]
    parts = [part for part in parts if part]
    if len(parts) < 2:
        return (question.strip(),)
    cued = [part for part in parts if any(cue in part for cue in _COMPOUND_CUES)]
    if len(cued) < 2:
        return (question.strip(),)
    subject = _subject(parts[0])
    if not subject:
        return tuple(parts)
    restored = [parts[0]]
    for part in parts[1:]:
        elided = part.startswith(_COMPOUND_CUES) and subject not in part
        restored.append(subject + part if elided else part)
    return tuple(restored)

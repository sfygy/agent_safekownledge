"""Step 1: names, tags, and already aligned object ids in one question.

This does not call the ontology. The term lists come from ``rules``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.question_pipeline.rules import _AREAS, _EQUIPMENT, _HAZARDS, _POSTS, _WORK_TYPES

_EQUIPMENT_TAG = re.compile(r"(?:[A-Za-z]{1,8}-\d+|\d+号|[一二三四五六七八九十]+号)")


@dataclass(frozen=True)
class Entities:
    object_ids: tuple[str, ...] = ()
    equipment: tuple[str, ...] = ()
    posts: tuple[str, ...] = ()
    areas: tuple[str, ...] = ()
    work_types: tuple[str, ...] = ()
    hazards: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _clean_ids(values: list[str] | None) -> tuple[str, ...]:
    if not values:
        return ()
    return tuple(item.strip() for item in values if isinstance(item, str) and item.strip())


def _find_terms(compact: str, terms: tuple[str, ...]) -> tuple[str, ...]:
    found: list[str] = []
    for term in sorted(terms, key=len, reverse=True):
        if term in compact and not any(term in earlier for earlier in found):
            found.append(term)
    return tuple(found)


def extract_entities(question: str, object_ids: list[str] | None = None) -> Entities:
    """Names, tags, and already aligned object ids. This does not call the ontology."""

    compact = _compact(question)
    tags: list[str] = []
    for match in _EQUIPMENT_TAG.finditer(compact):
        tag = match.group(0)
        if tag not in tags:
            tags.append(tag)
    return Entities(
        object_ids=_clean_ids(object_ids),
        equipment=_find_terms(compact, _EQUIPMENT),
        posts=_find_terms(compact, _POSTS),
        areas=_find_terms(compact, _AREAS),
        work_types=_find_terms(compact, _WORK_TYPES),
        hazards=_find_terms(compact, _HAZARDS),
        tags=tuple(tags),
    )


def has_scope_entity(question: str, object_ids: list[str] | None = None) -> bool:
    entities = extract_entities(question, object_ids)
    return bool(
        entities.object_ids
        or entities.equipment
        or entities.posts
        or entities.areas
        or entities.work_types
        or entities.hazards
        or entities.tags
    )

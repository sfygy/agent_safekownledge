"""Steps 3 and 4: negation, false premises, and stated conditions.

These marks sit beside the ten question types and never become an eleventh
type. A leaf with no condition is generic; a stated condition must meet the
question.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.question_pipeline.entities import _compact, _find_terms
from app.question_pipeline.rules import (
    _AREAS,
    _ASKS_FOR_CONDITIONS,
    _ENV_CONDITIONS,
    _FALSE_NEGATION,
    _NEGATIVE_MARKERS,
    _PREMISE_CUE,
    _PROCEDURE_CUES,
    _VENTILATION_ABSENT,
    _VENTILATION_PRESENT,
    _WORK_TYPES,
)

_PREMISE_TOKEN = re.compile(
    r"\d+(?:\.\d+)?(?:小时|天|次|级)?|[一二三四五六七八九十百]+(?:小时|天|次|级)?|每年|每月|每周|每天|一次"
)


@dataclass(frozen=True)
class SpecialReading:
    negation_topic: str = ""
    premise_tokens: tuple[str, ...] = ()
    constraints: tuple[str, ...] = ()


def negation_topic(compact: str) -> str:
    """Prohibition or exemption topic. Yes/no frames such as 能不能 are not negation."""

    shielded = compact
    for phrase in _FALSE_NEGATION:
        shielded = shielded.replace(phrase, "\u0000")
    for marker in _NEGATIVE_MARKERS:
        if marker not in shielded:
            continue
        topic = shielded.split(marker, 1)[1].replace("\u0000", "").strip("？?。的了吗")
        if marker == "不能" and any(cue in topic for cue in _PROCEDURE_CUES):
            return ""
        if len(topic) >= 2:
            return topic
    return ""


def premise_tokens(compact: str) -> tuple[str, ...]:
    confirmed = any(cue in compact for cue in _PREMISE_CUE) or ("不是" in compact and "吗" in compact)
    if not confirmed:
        return ()
    found: list[str] = []
    for token in _PREMISE_TOKEN.findall(compact):
        if token and token not in found:
            found.append(token)
    return tuple(found)


def evidence_constraints(compact: str) -> tuple[str, ...]:
    """Conditions the question already states. An open “什么情况下” asks for them instead."""

    found = list(_find_terms(compact, _ENV_CONDITIONS + _AREAS))
    if any(phrase in compact for phrase in _ASKS_FOR_CONDITIONS):
        return tuple(found)
    for term in _find_terms(compact, _WORK_TYPES):
        if term not in found:
            found.append(term)
    return tuple(found)


def special_reading(question: str) -> SpecialReading:
    compact = _compact(question)
    return SpecialReading(
        negation_topic=negation_topic(compact),
        premise_tokens=premise_tokens(compact),
        constraints=evidence_constraints(compact),
    )


def _constraint_present(token: str, haystack: str) -> bool:
    """Match a stated condition. A positive phrase does not match its 不/没 form."""

    if not token or not haystack:
        return False
    if token in _VENTILATION_ABSENT:
        return any(form in haystack for form in _VENTILATION_ABSENT)
    if token == _VENTILATION_PRESENT:
        start = 0
        while True:
            index = haystack.find(token, start)
            if index < 0:
                return False
            if index == 0 or haystack[index - 1] not in "不没":
                return True
            start = index + len(token)
    index = haystack.find(token)
    if index < 0:
        return False
    return index == 0 or haystack[index - 1] not in "不没"


def leaf_matches_constraints(hit: dict[str, Any], constraints: tuple[str, ...]) -> bool:
    """A leaf with no condition is generic. A stated condition must meet the question."""

    if not constraints:
        return True
    condition = _compact(str(hit.get("limit_condition") or ""))
    if not condition:
        return True
    text = _compact(str(hit.get("text") or ""))
    return any(_constraint_present(token, condition) or _constraint_present(token, text) for token in constraints)

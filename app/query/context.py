"""Multi-turn context: attach a short supplement to the earlier question.

A self-contained new question is kept as written. An empty ``prior_turn``
leaves the first turn unchanged.
"""

from __future__ import annotations

import re
from typing import Any

from app.query.intent import _compact
from app.query.rules import _EQUIPMENT_HINTS, _FULL_QUESTION_CUES, _OPENING_QUESTION_CUES


def _prior_user_texts(prior_turn: dict[str, Any]) -> list[str]:
    raw = prior_turn.get("user_texts")
    texts: list[str] = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, str) and item.strip():
                texts.append(item.strip())
    if texts:
        return texts
    question = prior_turn.get("question")
    if isinstance(question, str) and question.strip():
        return [question.strip()]
    return []


def _is_full_question(text: str) -> bool:
    compact = _compact(text)
    if any(compact.startswith(cue) for cue in _OPENING_QUESTION_CUES):
        return True
    return len(compact) >= 8 and any(cue in compact for cue in _FULL_QUESTION_CUES)


def _apply_supplement(base: str, supplement: str) -> str:
    """Attach a short reply such as an equipment name to the earlier question."""

    display = supplement.strip()
    compact_extra = _compact(display)
    if not compact_extra:
        return base
    base = re.sub(r"那台|这台|这个|那个", "", base, count=1)
    compact_base = _compact(base)
    if compact_extra in compact_base:
        return base
    best = ""
    for hint in _EQUIPMENT_HINTS:
        if (
            len(hint) > len(best)
            and hint != compact_extra
            and hint in compact_extra
            and hint in compact_base
            and hint in base
        ):
            best = hint
    if best:
        return base.replace(best, display, 1)
    if "设备" in base:
        return base.replace("设备", display, 1)
    return f"{display}{base.strip()}"


def _merge_prior_piece(base: str, extra: str) -> str:
    extra = extra.strip()
    if not extra:
        return base
    if _is_full_question(extra):
        return extra
    return _apply_supplement(base, extra)


def contextualize_question(query: str, prior_turn: dict[str, Any] | None = None) -> str:
    """Use the earlier question when this turn only adds a short supplement.

    A self-contained new question is kept as written. An empty ``prior_turn``
    leaves the first turn unchanged.
    """

    if not isinstance(prior_turn, dict):
        return query
    texts = _prior_user_texts(prior_turn)
    if not texts:
        return query
    merged = texts[0]
    for extra in texts[1:]:
        merged = _merge_prior_piece(merged, extra)
    return _merge_prior_piece(merged, query)

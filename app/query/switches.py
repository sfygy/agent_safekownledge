"""Runtime switches read from the environment, with their defaults.

Each switch is read at call time, so a test or a deployment can pin one
without reloading the package.
"""

from __future__ import annotations

import os

from app.config import (
    DEFAULT_CONCEPT_EXCLUSIVE_MODE,
    DEFAULT_FUSION_MODE,
    DEFAULT_VECTOR_GATE_MODE,
    DEFAULT_VECTOR_MIN_SCORE,
)
from app.query.rules import _EXCLUSIVE_LEAF_TYPES


def _env_choice(name: str, default: str, allowed: set[str]) -> str:
    raw = os.getenv(name, default).strip().lower()
    return raw if raw in allowed else default


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def concept_exclusive_mode() -> str:
    """`exclusive` keeps the definition-only pool, `prefer` keeps every candidate."""

    return _env_choice(
        "LNG_CONCEPT_EXCLUSIVE_MODE",
        DEFAULT_CONCEPT_EXCLUSIVE_MODE,
        {"exclusive", "prefer"},
    )


def fusion_mode() -> str:
    """`legacy` is the 15-point keyword cutoff, `rrf` is reciprocal rank fusion."""

    return _env_choice("LNG_FUSION_MODE", DEFAULT_FUSION_MODE, {"legacy", "rrf"})


def vector_gate_mode() -> str:
    """`strict` keeps a vector leaf only when path 2 found it too."""

    return _env_choice(
        "LNG_VECTOR_GATE_MODE",
        DEFAULT_VECTOR_GATE_MODE,
        {"strict", "threshold"},
    )


def vector_min_score() -> float:
    """Cosine floor a vector-only leaf must reach in `threshold` gate mode."""

    return _env_float("LNG_VECTOR_MIN_SCORE", DEFAULT_VECTOR_MIN_SCORE)


def _exclusive_leaf_types(question_type: str) -> frozenset[str] | None:
    """Leaf types a question type narrows to, or None when it narrows nothing."""

    if question_type == "概念原理类" and concept_exclusive_mode() == "prefer":
        return None
    return _EXCLUSIVE_LEAF_TYPES.get(question_type)


def _priority_leaf_types(question_type: str) -> frozenset[str]:
    """Leaf types that sort first without removing any candidate."""

    if question_type == "概念原理类" and concept_exclusive_mode() == "prefer":
        return frozenset({"definition"})
    return frozenset()

"""The path 3 gate: which vector leaves may join the keyword pool.

The three recall-only question types keep a vector leaf only when path 2
found the same leaf, or, in ``threshold`` gate mode, when its score reaches
the floor. The other seven types keep every vector leaf that was already
resolved to a KingbaseES row.
"""

from __future__ import annotations

from typing import Any

from app.query.rules import _VECTOR_RECALL_ONLY
from app.query.switches import vector_gate_mode, vector_min_score


def filter_vector_hits(
    question_type: str | None,
    keyword_hits: list[dict[str, Any]],
    vector_hits: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Drop vector-only leaves for the three recall-only question types.

    Clause, numeric, and material questions keep a vector leaf only when its
    ``leaf_id`` is also in the keyword hits. The other seven types keep every
    vector leaf that was already resolved to a KingbaseES row.
    """

    kind = question_type or "条款规定类"
    if kind not in _VECTOR_RECALL_ONLY:
        return list(vector_hits)
    keyword_ids = {hit.get("leaf_id") for hit in keyword_hits if hit.get("leaf_id")}
    if vector_gate_mode() == "strict":
        return [hit for hit in vector_hits if hit.get("leaf_id") in keyword_ids]
    floor = vector_min_score()
    return [
        hit
        for hit in vector_hits
        if hit.get("leaf_id") in keyword_ids or float(hit.get("score") or 0.0) >= floor
    ]

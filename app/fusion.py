"""Reciprocal rank fusion over ranked candidate lists.

Pure functions only: no database, no model, no environment, no clock. RRF
combines *positions* instead of raw scores, so a keyword scorer and a vector
scorer can keep their own scales and still be merged without a magic cutoff.

A third list can carry a question-type prior. It is ranked by the fused order
of the two retrieval lists, so a preferred leaf type moves up without
dropping any candidate.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any


DEFAULT_RRF_K = 60


def rank_positions(items: Iterable[Any]) -> dict[str, int]:
    """Map each leaf id to its 1-based position. The first occurrence wins.

    An item is either a hit mapping with a ``leaf_id`` or a bare id.
    """

    positions: dict[str, int] = {}
    for index, item in enumerate(items, start=1):
        leaf_id = item.get("leaf_id") if isinstance(item, Mapping) else item
        if not leaf_id or leaf_id in positions:
            continue
        positions[str(leaf_id)] = index
    return positions


def rows_by_rank(rows: Iterable[Mapping[str, Any]], key: str) -> list[Mapping[str, Any]]:
    """Order merged rows by a stored 1-based rank, dropping rows without one."""

    ranked = [(int(row[key]), row) for row in rows if isinstance(row.get(key), int)]
    ranked.sort(key=lambda item: item[0])
    return [row for _rank, row in ranked]


def reciprocal_rank_fusion(
    ranked_lists: Sequence[Sequence[Any]],
    *,
    k: int = DEFAULT_RRF_K,
    weights: Sequence[float] | None = None,
) -> list[tuple[str, float]]:
    """Fuse ranked lists into one ``(leaf_id, score)`` ranking.

    ``score = sum(weight_i / (k + rank_i))`` over the lists that contain the
    leaf. Ties keep first-seen order, so the result is deterministic.
    """

    if k < 1:
        raise ValueError("k must be >= 1")
    lists = [list(items) for items in ranked_lists]
    if weights is None:
        weights = [1.0] * len(lists)
    if len(weights) != len(lists):
        raise ValueError("weights and ranked_lists must have the same length")

    positions = [rank_positions(items) for items in lists]
    order: list[str] = []
    seen: set[str] = set()
    for mapping in positions:
        for leaf_id in mapping:
            if leaf_id not in seen:
                seen.add(leaf_id)
                order.append(leaf_id)

    scores: dict[str, float] = {}
    for leaf_id in order:
        total = 0.0
        for mapping, weight in zip(positions, weights):
            rank = mapping.get(leaf_id)
            if rank is None or weight == 0:
                continue
            total += float(weight) / (k + rank)
        scores[leaf_id] = total

    order_index = {leaf_id: index for index, leaf_id in enumerate(order)}
    ranked = sorted(order, key=lambda leaf_id: (-scores[leaf_id], order_index[leaf_id]))
    return [(leaf_id, scores[leaf_id]) for leaf_id in ranked]


def fusion_scores(
    keyword_hits: Sequence[Any],
    vector_hits: Sequence[Any],
    *,
    k: int = DEFAULT_RRF_K,
    keyword_weight: float = 1.0,
    vector_weight: float = 1.0,
    priority_ids: Iterable[str] = (),
    priority_weight: float = 0.0,
) -> tuple[dict[str, float], list[str]]:
    """Return ``(scores, order)`` for the keyword and vector candidate lists.

    ``priority_ids`` adds a third ranked list built from the fused order of
    the first two, so a preferred leaf type is promoted without excluding
    anything. ``priority_weight`` of 0 turns that list off.
    """

    fused = reciprocal_rank_fusion(
        [list(keyword_hits), list(vector_hits)],
        k=k,
        weights=[keyword_weight, vector_weight],
    )
    scores = dict(fused)
    order = [leaf_id for leaf_id, _score in fused]

    wanted = {str(leaf_id) for leaf_id in priority_ids}
    if wanted and priority_weight:
        for leaf_id, score in reciprocal_rank_fusion(
            [[item for item in order if item in wanted]],
            k=k,
            weights=[priority_weight],
        ):
            scores[leaf_id] = scores.get(leaf_id, 0.0) + score
        order_index = {leaf_id: index for index, leaf_id in enumerate(order)}
        order = sorted(order, key=lambda leaf_id: (-scores[leaf_id], order_index[leaf_id]))
    return scores, order

"""Merge the two paths into one pool and order that pool.

``merge_hits`` keeps one row per leaf id and records which paths found it.
``_rank_key`` is the legacy order; ``_fused_scores`` is reciprocal rank
fusion over the stored path ranks, and ``_competitive`` trims candidates that
are far behind the best fused score.
"""

from __future__ import annotations

import logging
from typing import Any

from app.config import (
    DEFAULT_FUSION_KEEP_RATIO,
    DEFAULT_FUSION_KEYWORD_WEIGHT,
    DEFAULT_FUSION_PRIORITY_WEIGHT,
    DEFAULT_FUSION_RRF_K,
    DEFAULT_FUSION_VECTOR_WEIGHT,
)
from app.fusion import fusion_scores, rank_positions, rows_by_rank
from app.query.rules import _STRONG_KEYWORD_SCORE
from app.query.switches import _env_float

logger = logging.getLogger(__name__)


def merge_hits(
    keyword_hits: list[dict[str, Any]],
    vector_hits: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Keep one row per leaf id and record which paths found it.

    ``vector_rank`` is the position inside the ``vector_hits`` list this call
    receives. The callers that gate path 3 (``agent_graph.compose``,
    ``PlanExecutor._merge_result``, ``EvidenceObserver.observe``) pass the
    admitted leaves from ``filter_vector_hits`` first, so there ``vector_rank``
    is the rank after the gate and a dropped vector leaf takes no position.
    Nothing after this call reorders a path.
    """

    merged: dict[str, dict[str, Any]] = {}
    for hit in keyword_hits:
        row = dict(hit)
        row["paths"] = ["keyword"]
        row["keyword_score"] = float(hit.get("score") or 0)
        row["vector_score"] = None
        merged[hit["leaf_id"]] = row
    for hit in vector_hits:
        existing = merged.get(hit["leaf_id"])
        if existing is None:
            row = dict(hit)
            row["paths"] = ["vector"]
            row["keyword_score"] = None
            row["vector_score"] = float(hit.get("score") or 0)
            merged[hit["leaf_id"]] = row
            continue
        if "vector" not in existing["paths"]:
            existing["paths"].append("vector")
        existing["vector_score"] = float(hit.get("score") or 0)
    # Positions are a property of the list each path passed in, not of the
    # merged pool, so the pool filters inside select_citations cannot distort
    # them. A vector gate applied before this call is part of the list: its
    # admitted leaves are ranked 1..n and the dropped ones hold no position.
    keyword_positions = rank_positions(keyword_hits)
    vector_positions = rank_positions(vector_hits)
    for leaf_id, row in merged.items():
        row["keyword_rank"] = keyword_positions.get(leaf_id)
        row["vector_rank"] = vector_positions.get(leaf_id)
    return list(merged.values())


def _rank_key(
    hit: dict[str, Any],
    boost: frozenset[str],
    priority: frozenset[str] = frozenset(),
) -> tuple[int, int, float, float, int]:
    """Legacy ordering: strong keyword first, then vector recall, then boost.

    `priority` adds a leading tier that keeps every candidate in the pool.
    An empty priority keeps the previous order exactly.
    """

    keyword = float(hit.get("keyword_score") or 0)
    vector = float(hit.get("vector_score") or 0)
    strong = keyword >= _STRONG_KEYWORD_SCORE
    paths = set(hit.get("paths") or [])
    both = {"keyword", "vector"} <= paths
    semantic = 0.0 if strong else vector + (0.05 if both else 0.0)
    return (
        1 if hit.get("leaf_type") in priority else 0,
        1 if strong else 0,
        keyword if strong else 0.0,
        semantic,
        1 if hit.get("leaf_type") in boost else 0,
    )


def _competitive(pool: list[dict[str, Any]], scores: dict[str, float]) -> list[dict[str, Any]]:
    """Drop candidates that are far behind the best fused score.

    The ratio is relative to the best candidate, so it does not depend on
    either scorer's scale. A ratio of 0 keeps every candidate.
    """

    ratio = _env_float("LNG_FUSION_KEEP_RATIO", DEFAULT_FUSION_KEEP_RATIO)
    if ratio <= 0 or not pool:
        return pool
    best = max(scores.get(str(hit.get("leaf_id") or ""), 0.0) for hit in pool)
    if best <= 0:
        return pool
    return [
        hit
        for hit in pool
        if scores.get(str(hit.get("leaf_id") or ""), 0.0) >= best * ratio
    ]


def _fusion_rrf_k() -> int:
    """Read `LNG_FUSION_RRF_K`, keeping it at 1 or more.

    A misconfigured value must not raise out of the answer path: `fusion_scores`
    rejects a k below 1, so 0 and negatives fall back to 1 and a value that is
    not a finite number falls back to the default.
    """

    raw = _env_float("LNG_FUSION_RRF_K", DEFAULT_FUSION_RRF_K)
    try:
        k = int(raw)
    except (OverflowError, ValueError):
        logger.warning("LNG_FUSION_RRF_K=%s is not a whole number, using %s", raw, DEFAULT_FUSION_RRF_K)
        return int(DEFAULT_FUSION_RRF_K)
    if k < 1:
        logger.warning("LNG_FUSION_RRF_K=%s is below 1, using 1", raw)
        return 1
    return k


def _fused_scores(
    hits: list[dict[str, Any]],
    boost: frozenset[str],
    priority: frozenset[str],
) -> dict[str, float]:
    """Reciprocal rank fusion score per leaf id, from the stored path ranks."""

    keyword_rows = rows_by_rank(hits, "keyword_rank")
    vector_rows = rows_by_rank(hits, "vector_rank")
    if not keyword_rows and not vector_rows:
        # A caller passed raw rows that never went through merge_hits.
        keyword_rows = list(hits)
    wanted = boost | priority
    priority_ids = [
        str(hit.get("leaf_id") or "")
        for hit in hits
        if hit.get("leaf_id") and hit.get("leaf_type") in wanted
    ]
    scores, _order = fusion_scores(
        keyword_rows,
        vector_rows,
        k=_fusion_rrf_k(),
        keyword_weight=_env_float("LNG_FUSION_KEYWORD_WEIGHT", DEFAULT_FUSION_KEYWORD_WEIGHT),
        vector_weight=_env_float("LNG_FUSION_VECTOR_WEIGHT", DEFAULT_FUSION_VECTOR_WEIGHT),
        priority_ids=priority_ids,
        priority_weight=_env_float("LNG_FUSION_PRIORITY_WEIGHT", DEFAULT_FUSION_PRIORITY_WEIGHT),
    )
    return scores

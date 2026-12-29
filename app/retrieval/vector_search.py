"""Path 3 vector search: Milvus recall, then a KingbaseES ``allowed status`` re-read.

Vector hits only supply leaf ids; the sentence returned to the caller is
always the KingbaseES original text. A vector hit whose leaf id is missing
from KingbaseES is discarded.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

from pymilvus import MilvusClient

from app.config import DEFAULT_MILVUS_SEARCH_TIMEOUT_SECONDS, load_settings
from app.retrieval.leaves import _public_hit
from app.storage_mapping import MILVUS_COLLECTION, MILVUS_PRIMARY_KEY
from app.text_embedder import BgeTextEmbedder


def _milvus_search_timeout_seconds() -> float:
    raw = os.getenv("MILVUS_SEARCH_TIMEOUT_SECONDS", "").strip()
    if not raw:
        return DEFAULT_MILVUS_SEARCH_TIMEOUT_SECONDS
    value = float(raw)
    if value <= 0:
        return DEFAULT_MILVUS_SEARCH_TIMEOUT_SECONDS
    return value


@lru_cache(maxsize=1)
def _embedder() -> BgeTextEmbedder:
    settings = load_settings()
    return BgeTextEmbedder(Path(settings.bge_model_path))


@lru_cache(maxsize=1)
def _milvus() -> MilvusClient:
    settings = load_settings()
    return MilvusClient(uri=settings.milvus_uri, token=settings.milvus_token or None)


def search_vectors(query: str, limit: int = 5) -> list[dict[str, Any]]:
    """Path 3: recall leaf ids, then keep only rows found in KingbaseES."""

    # The clients and the leaf re-read are resolved on the package so a caller
    # can replace one of them without reaching into this module.
    from app.retrieval import _embedder, _milvus, fetch_leaves

    normalized = query.strip()
    if len(normalized) < 2:
        return []
    vector = _embedder().encode([normalized])[0]
    hits = _milvus().search(
        collection_name=MILVUS_COLLECTION,
        data=[vector],
        limit=limit,
        output_fields=[MILVUS_PRIMARY_KEY],
        timeout=_milvus_search_timeout_seconds(),
    )
    ranked: list[tuple[str, float]] = []
    for hit in hits[0]:
        entity = hit.get("entity") or {}
        leaf_id = entity.get(MILVUS_PRIMARY_KEY) or hit.get("id")
        if not leaf_id:
            continue
        ranked.append((str(leaf_id), float(hit.get("distance", 0.0))))
    rows = fetch_leaves([leaf_id for leaf_id, _ in ranked])
    verified: list[dict[str, Any]] = []
    for leaf_id, score in ranked:
        row = rows.get(leaf_id)
        if row is None:
            continue
        verified.append(_public_hit(row, path="vector", score=score))
    return verified

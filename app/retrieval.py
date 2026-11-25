"""Path 2 keyword search and path 3 vector search.

Keyword hits are read from KingbaseES. Vector hits only supply leaf ids;
the sentence returned to the caller is always the KingbaseES original text.
A vector hit whose leaf id is missing from KingbaseES is discarded.
"""

from __future__ import annotations

import os
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row
from pymilvus import MilvusClient

from app.config import load_settings
from app.storage_mapping import KINGBASE_LEAF_FIELDS, MILVUS_COLLECTION, MILVUS_PRIMARY_KEY
from app.text_embedder import BgeTextEmbedder


LEAF_COLUMNS = (
    "leaf_id",
    "doc_id",
    "doc_name",
    "title_name",
    "locator",
    "leaf_type",
    "text",
    "keywords",
    "obligation",
    "limit_name",
    "limit_value",
    "limit_unit",
    "limit_condition",
    "level",
    "valid",
)

_KEYWORD_SQL = """
WITH matched AS (
    SELECT
        leaf_id,
        (
            (strpos(replace(title_name, ' ', ''), q) > 0)::int * 20
            + (strpos(replace(locator, ' ', ''), q) > 0)::int * 20
            + (strpos(replace(text, ' ', ''), q) > 0)::int * 15
            + (strpos(replace(coalesce(limit_name, ''), ' ', ''), q) > 0)::int * 15
            + (strpos(replace(coalesce(level, ''), ' ', ''), q) > 0)::int * 8
            + (
                SELECT coalesce(sum(
                    CASE
                        WHEN strpos(q, replace(term, ' ', '')) > 0 THEN length(replace(term, ' ', ''))
                        ELSE length(q)
                    END
                ), 0)::int
                FROM unnest(keywords || post || equipment_type || work_type || safety_topic) AS term
                WHERE length(replace(term, ' ', '')) >= 2
                  AND (
                    strpos(q, replace(term, ' ', '')) > 0
                    OR strpos(replace(term, ' ', ''), q) > 0
                  )
            )
            + (
                SELECT count(DISTINCT ch)::int
                FROM (
                    SELECT substring(q FROM idx FOR 1) AS ch
                    FROM generate_series(1, char_length(q)) AS idx
                ) AS chars
                WHERE ch <> ' '
                  AND strpos(
                    replace(title_name || locator || text || coalesce(limit_name, ''), ' ', ''),
                    ch
                  ) > 0
            )
        ) AS score
    FROM kb.kb_leaf
    CROSS JOIN (SELECT replace(%(query)s, ' ', '') AS q) AS query_text
    WHERE valid = '现行'
)
SELECT {columns}, matched.score
FROM matched
JOIN kb.kb_leaf AS leaf ON leaf.leaf_id = matched.leaf_id
WHERE matched.score > 0
ORDER BY matched.score DESC, leaf.locator
LIMIT %(limit)s
""".format(columns=", ".join(f"leaf.{name}" for name in LEAF_COLUMNS))

_BY_IDS_SQL = """
SELECT {columns}
FROM kb.kb_leaf
WHERE valid = '现行' AND leaf_id = ANY(%(ids)s)
""".format(columns=", ".join(LEAF_COLUMNS))

_CURRENT_LEAF_SQL = """
SELECT {columns}
FROM kb.kb_leaf
WHERE leaf_id = %(leaf_id)s AND valid = '现行'
""".format(columns=", ".join(KINGBASE_LEAF_FIELDS))


def _kingbase_password() -> str:
    configured = os.getenv("KINGBASE_PASSWORD", "")
    if configured:
        return configured
    completed = subprocess.run(
        ["docker", "exec", "kingbase", "bash", "-lc", 'printf %s "$DB_PASSWORD"'],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return completed.stdout


def connect_kingbase() -> psycopg.Connection:
    return psycopg.connect(
        host=os.getenv("KINGBASE_HOST", "127.0.0.1"),
        port=int(os.getenv("KINGBASE_PORT", "54321")),
        user=os.getenv("KINGBASE_USER", "system"),
        password=_kingbase_password(),
        dbname=os.getenv("KINGBASE_DB", "lng_kb"),
        row_factory=dict_row,
        connect_timeout=10,
    )


def _public_hit(row: dict[str, Any], *, path: str, score: float) -> dict[str, Any]:
    hit = {column: row[column] for column in LEAF_COLUMNS}
    hit["path"] = path
    hit["score"] = score
    return hit


def search_keywords(query: str, limit: int = 5) -> list[dict[str, Any]]:
    """Path 2: match title, locator, keywords, limits, and the clause text."""

    normalized = query.strip()
    if len(normalized.replace(" ", "")) < 2:
        return []
    with connect_kingbase() as connection:
        rows = connection.execute(_KEYWORD_SQL, {"query": normalized, "limit": limit}).fetchall()
    return [_public_hit(row, path="keyword", score=float(row["score"])) for row in rows]


def fetch_leaves(leaf_ids: list[str]) -> dict[str, dict[str, Any]]:
    if not leaf_ids:
        return {}
    with connect_kingbase() as connection:
        rows = connection.execute(_BY_IDS_SQL, {"ids": leaf_ids}).fetchall()
    return {row["leaf_id"]: row for row in rows}


def get_current_leaf(leaf_id: str) -> dict[str, Any] | None:
    """Return one current KingbaseES leaf, or None when it is missing or repealed."""

    normalized = leaf_id.strip()
    if not normalized:
        return None
    with connect_kingbase() as connection:
        row = connection.execute(_CURRENT_LEAF_SQL, {"leaf_id": normalized}).fetchone()
    if row is None:
        return None
    return {column: row[column] for column in KINGBASE_LEAF_FIELDS}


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

    normalized = query.strip()
    if len(normalized) < 2:
        return []
    vector = _embedder().encode([normalized])[0]
    hits = _milvus().search(
        collection_name=MILVUS_COLLECTION,
        data=[vector],
        limit=limit,
        output_fields=[MILVUS_PRIMARY_KEY],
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


def search_leaves(query: str, limit: int = 5) -> dict[str, list[dict[str, Any]]]:
    return {
        "keyword": search_keywords(query, limit=limit),
        "vector": search_vectors(query, limit=limit),
    }

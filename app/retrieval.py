"""Path 2 keyword search and path 3 vector search.

Keyword hits are read from KingbaseES. Vector hits only supply leaf ids;
the sentence returned to the caller is always the KingbaseES original text.
A vector hit whose leaf id is missing from KingbaseES is discarded.
"""

from __future__ import annotations

import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row
from pymilvus import MilvusClient

from app.config import (
    DEFAULT_KEYWORD_MODE,
    DEFAULT_KEYWORD_STRUCTURED,
    DEFAULT_KINGBASE_STATEMENT_TIMEOUT_MS,
    DEFAULT_MILVUS_SEARCH_TIMEOUT_SECONDS,
    load_settings,
)
from app.storage_mapping import KINGBASE_LEAF_FIELDS, MILVUS_COLLECTION, MILVUS_PRIMARY_KEY
from app.text_embedder import BgeTextEmbedder


logger = logging.getLogger(__name__)


class KingbaseConfigError(RuntimeError):
    """Raised when required KingbaseES connection credentials are not configured."""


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


def _kingbase_statement_timeout_ms() -> int:
    raw = os.getenv("KINGBASE_STATEMENT_TIMEOUT_MS", "").strip()
    if not raw:
        return DEFAULT_KINGBASE_STATEMENT_TIMEOUT_MS
    return max(0, int(raw))


def _milvus_search_timeout_seconds() -> float:
    raw = os.getenv("MILVUS_SEARCH_TIMEOUT_SECONDS", "").strip()
    if not raw:
        return DEFAULT_MILVUS_SEARCH_TIMEOUT_SECONDS
    value = float(raw)
    if value <= 0:
        return DEFAULT_MILVUS_SEARCH_TIMEOUT_SECONDS
    return value


def _kingbase_credentials(*, readonly: bool = True) -> tuple[str, str]:
    """Resolve KingbaseES credentials strictly from environment variables.

    Read-only queries prefer the dedicated ``kb_reader`` account when
    ``KINGBASE_READONLY_PASSWORD`` is configured and otherwise fall back to
    ``KINGBASE_USER`` / ``KINGBASE_PASSWORD``. Write/admin callers require
    ``KINGBASE_PASSWORD``. Never spawns external container commands.
    """

    if readonly:
        readonly_password = os.getenv("KINGBASE_READONLY_PASSWORD", "").strip()
        if readonly_password:
            readonly_user = os.getenv("KINGBASE_READONLY_USER", "kb_reader").strip() or "kb_reader"
            return readonly_user, readonly_password
        password = os.getenv("KINGBASE_PASSWORD", "").strip()
        if password:
            user = os.getenv("KINGBASE_USER", "system").strip() or "system"
            return user, password
        raise KingbaseConfigError(
            "未配置 KingbaseES 口令：请设置环境变量 KINGBASE_PASSWORD（或只读查询口令 KINGBASE_READONLY_PASSWORD）"
        )

    password = os.getenv("KINGBASE_PASSWORD", "").strip()
    if password:
        user = os.getenv("KINGBASE_USER", "system").strip() or "system"
        return user, password
    raise KingbaseConfigError("未配置 KingbaseES 写入口令：请设置环境变量 KINGBASE_PASSWORD")


def _kingbase_password() -> str:
    _, password = _kingbase_credentials(readonly=False)
    return password


def _kingbase_options(statement_timeout_ms: int | None) -> str | None:
    existing = os.getenv("PGOPTIONS", "").strip()
    parts = [existing] if existing else []
    if statement_timeout_ms is not None and statement_timeout_ms > 0 and "statement_timeout" not in existing:
        parts.append(f"-c statement_timeout={int(statement_timeout_ms)}")
    combined = " ".join(parts).strip()
    return combined or None


def connect_kingbase(
    *,
    readonly: bool = True,
    statement_timeout_ms: int | None = None,
) -> psycopg.Connection:
    user, password = _kingbase_credentials(readonly=readonly)
    effective_timeout = (
        _kingbase_statement_timeout_ms()
        if statement_timeout_ms is None and readonly
        else statement_timeout_ms
    )
    kwargs: dict[str, Any] = {
        "host": os.getenv("KINGBASE_HOST", "127.0.0.1"),
        "port": int(os.getenv("KINGBASE_PORT", "54321")),
        "user": user,
        "password": password,
        "dbname": os.getenv("KINGBASE_DB", "lng_kb"),
        "row_factory": dict_row,
        "connect_timeout": 10,
    }
    options = _kingbase_options(effective_timeout)
    if options is not None:
        kwargs["options"] = options
    return psycopg.connect(**kwargs)


def _public_hit(row: dict[str, Any], *, path: str, score: float) -> dict[str, Any]:
    hit = {column: row[column] for column in LEAF_COLUMNS}
    hit["path"] = path
    hit["score"] = score
    return hit


KEYWORD_MODES = ("legacy", "zh", "bm25")

# The decoupled side table each layered mode ranks from. Both hold one row per
# leaf keyed by the leaf primary key, so the staleness probe is a PK lookup.
_SIDE_INDEX_TABLES = {"zh": "kb.kb_leaf_zh_doc", "bm25": "kb.kb_leaf_bm25_stat"}

# One current leaf the side table does not cover, or no row when it covers all
# of them. The side tables carry no foreign key to kb.kb_leaf, so a leaf reload
# leaves this behind until scripts/build_keyword_mode_index.py runs again.
_STALE_SIDE_INDEX_SQL = """
SELECT leaf.leaf_id
FROM kb.kb_leaf AS leaf
WHERE leaf.valid = '现行'
  AND NOT EXISTS (
      SELECT 1 FROM {side_table} AS side WHERE side.leaf_id = leaf.leaf_id
  )
LIMIT 1
"""


def keyword_mode() -> str:
    """Read the path 2 engine from `LNG_KEYWORD_MODE`."""

    raw = os.getenv("LNG_KEYWORD_MODE", DEFAULT_KEYWORD_MODE).strip().lower()
    return raw if raw in KEYWORD_MODES else DEFAULT_KEYWORD_MODE


def keyword_structured() -> bool:
    """Whether the layered modes also apply the parsed clause/value/level filter."""

    raw = os.getenv("LNG_KEYWORD_STRUCTURED", "").strip().lower()
    if not raw:
        return DEFAULT_KEYWORD_STRUCTURED
    return raw in {"1", "true", "yes", "on"}


def _stale_side_index_leaf(mode: str) -> str | None:
    """Return one current leaf the mode's side table does not cover, or None.

    This runs only after an empty layered answer, so a healthy index costs one
    PK-indexed ``LIMIT 1`` read. A database error is left to the caller.
    """

    table = _SIDE_INDEX_TABLES.get(mode)
    if table is None:
        return None
    with connect_kingbase() as connection:
        row = connection.execute(_STALE_SIDE_INDEX_SQL.format(side_table=table)).fetchone()
    return None if row is None else str(row["leaf_id"])


def _layered_keyword_hits(query: str, limit: int, mode: str) -> list[dict[str, Any]] | None:
    """Run one layered keyword mode, or return None to keep the legacy scorer.

    `None` means the caller must degrade to the legacy string scorer: the
    question has no indexable token, the side index has not been built, the
    side tables cannot be read, or the side index no longer covers every
    current leaf. Every such degrade is logged, because a missing, unreadable,
    or stale index is otherwise invisible. An empty list is a real answer and
    is returned as is only after the side index was confirmed to cover the
    current leaves.
    """

    from app.keyword_modes.pipeline import KeywordModeIndexMissing, LayeredKeywordSearch
    from app.keyword_modes.tokenize import content_tokens, unique_tokens

    if not unique_tokens(content_tokens(query)):
        logger.debug(
            "keyword mode %s: the question has no indexable token, using the legacy scorer",
            mode,
        )
        return None

    if mode == "zh":
        from app.keyword_modes.zh_mode import ZhTextRank

        strategy: Any = ZhTextRank()
    else:
        from app.keyword_modes.bm25_mode import Bm25Rank

        strategy = Bm25Rank()
    try:
        hits = LayeredKeywordSearch(strategy).search(
            query,
            limit=limit,
            include_text=True,
            use_structured=keyword_structured(),
        )
    except KeywordModeIndexMissing:
        logger.warning(
            "keyword mode %s: the side index is missing, using the legacy scorer; "
            "run scripts/build_keyword_mode_index.py on this database",
            mode,
        )
        return None
    except psycopg.Error as exc:
        # A side table that cannot be read (missing SELECT privilege, a
        # damaged table) is a fault of this mode only. The legacy scorer reads
        # kb.kb_leaf, so a database that is really down still raises when it
        # connects and path_keyword still records keyword_error.
        logger.warning(
            "keyword mode %s: the side index could not be read (%s: %s), using the legacy scorer",
            mode,
            type(exc).__name__,
            exc,
        )
        return None
    if hits:
        return [dict(hit, keyword_mode=mode, score=float(hit.get("score") or 0.0)) for hit in hits]
    try:
        uncovered = _stale_side_index_leaf(mode)
    except psycopg.Error as exc:
        logger.warning(
            "keyword mode %s: the side index coverage check failed (%s: %s), using the legacy scorer",
            mode,
            type(exc).__name__,
            exc,
        )
        return None
    if uncovered is not None:
        logger.warning(
            "keyword mode %s: the side index does not cover current leaf %s "
            "(leaves reloaded without a rebuild?), using the legacy scorer; "
            "run scripts/build_keyword_mode_index.py on this database",
            mode,
            uncovered,
        )
        return None
    return []


def search_keywords(query: str, limit: int = 5) -> list[dict[str, Any]]:
    """Path 2: match title, locator, keywords, limits, and the clause text."""

    normalized = query.strip()
    if len(normalized.replace(" ", "")) < 2:
        return []
    mode = keyword_mode()
    if mode != "legacy":
        hits = _layered_keyword_hits(normalized, limit, mode)
        if hits is not None:
            return hits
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


def search_leaves(query: str, limit: int = 5) -> dict[str, list[dict[str, Any]]]:
    return {
        "keyword": search_keywords(query, limit=limit),
        "vector": search_vectors(query, limit=limit),
    }

"""Layered keyword modes (M-1 Chinese index, M-2 BM25) and their degrade probes.

Each mode ranks from a decoupled side table. A mode degrades to the legacy
string scorer when the question has no indexable token, the side index is
missing or unreadable, or the side index no longer covers every current leaf.
Every degrade is logged, because a missing, unreadable, or stale index is
otherwise invisible.
"""

from __future__ import annotations

import logging
from typing import Any

from app.keyword_modes.filters import allowed_sql
from app.db_schema import OPENGAUSS_SCHEMA
from app import db_driver as psycopg

logger = logging.getLogger(__name__)

# The decoupled side table each layered mode ranks from. Both hold one row per
# leaf keyed by the leaf primary key, so the staleness probe is a PK lookup.
_SIDE_INDEX_TABLES = {"zh": f"{OPENGAUSS_SCHEMA}.kb_leaf_zh_doc", "bm25": f"{OPENGAUSS_SCHEMA}.kb_leaf_bm25_stat"}

# One current leaf the side table does not cover, or no row when it covers all
# of them. The side tables carry no foreign key to kb_leaf, so a leaf reload
# leaves this behind until scripts/build_keyword_mode_index.py runs again.
_STALE_SIDE_INDEX_SQL = f"""
SELECT leaf.leaf_id
FROM {OPENGAUSS_SCHEMA}.kb_leaf AS leaf
WHERE {allowed_sql("leaf.valid")}
  AND NOT EXISTS (
      SELECT 1 FROM {{side_table}} AS side WHERE side.leaf_id = leaf.leaf_id
  )
LIMIT 1
"""


def _stale_side_index_leaf(mode: str) -> str | None:
    """Return one current leaf the mode's side table does not cover, or None.

    This runs only after an empty layered answer, so a healthy index costs one
    PK-indexed ``LIMIT 1`` read. A database error is left to the caller.
    """

    from app.retrieval import connect_kingbase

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
    from app.retrieval import keyword_structured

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
        # kb_leaf, so a database that is really down still raises when it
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

"""Path 2 keyword search and path 3 vector search.

Keyword hits are read from KingbaseES. Vector hits only supply leaf ids;
the sentence returned to the caller is always the KingbaseES original text.
A vector hit whose leaf id is missing from KingbaseES is discarded.

``connection`` owns the KingbaseES connection, ``leaves`` the leaf reads,
``keyword_search`` the legacy scorer and the mode switch, ``layered_modes``
the M-1/M-2 side-table modes with their degrade probes, and ``vector_search``
the Milvus recall with its KingbaseES re-read. Names a caller used from the
single-module layout stay importable from ``app.retrieval``.
"""

from typing import Any

from app import db_driver as psycopg

from app.retrieval.connection import (
    KingbaseConfigError,
    _kingbase_credentials,
    _kingbase_options,
    _kingbase_password,
    _opengauss_statement_timeout_ms,
    connect_kingbase,
)
from app.retrieval.keyword_search import KEYWORD_MODES, _KEYWORD_SQL, keyword_mode, keyword_structured, search_keywords
from app.retrieval.layered_modes import (
    _SIDE_INDEX_TABLES,
    _STALE_SIDE_INDEX_SQL,
    _layered_keyword_hits,
    _stale_side_index_leaf,
)
from app.retrieval.leaves import (
    LEAF_COLUMNS,
    _BY_IDS_SQL,
    _CURRENT_LEAF_SQL,
    _public_hit,
    fetch_leaves,
    get_current_leaf,
)
from app.retrieval.vector_search import (
    _embedder,
    _milvus,
    _milvus_search_timeout_seconds,
    search_vectors,
)

__all__ = [
    "KEYWORD_MODES",
    "LEAF_COLUMNS",
    "KingbaseConfigError",
    "connect_kingbase",
    "fetch_leaves",
    "get_current_leaf",
    "keyword_mode",
    "keyword_structured",
    "search_keywords",
    "search_leaves",
    "search_vectors",
]


def search_leaves(query: str, limit: int = 5) -> dict[str, list[dict[str, Any]]]:
    from app.retrieval import search_keywords, search_vectors

    return {
        "keyword": search_keywords(query, limit=limit),
        "vector": search_vectors(query, limit=limit),
    }

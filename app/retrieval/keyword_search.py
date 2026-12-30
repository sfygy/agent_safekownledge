"""Path 2 keyword search: the legacy string scorer and the mode switch.

The legacy scorer ranks ``kb_leaf`` rows by whole-question occurrence in
title, locator, text, limit name, and level, then by keyword and character
overlap. A layered mode (``layered_modes``) may answer first; this module
keeps the legacy scorer when the layered mode degrades.
"""

from __future__ import annotations

import os
from typing import Any

from app.v4_sidecar import enrich
from app.keyword_modes.filters import allowed_sql
from app.db_schema import OPENGAUSS_SCHEMA
from app.config import DEFAULT_KEYWORD_MODE, DEFAULT_KEYWORD_STRUCTURED
from app.retrieval.leaves import LEAF_COLUMNS, _public_hit

_KEYWORD_SQL = f"""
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
    FROM {OPENGAUSS_SCHEMA}.kb_leaf
    CROSS JOIN (SELECT replace(%(query)s, ' ', '') AS q) AS query_text
    WHERE {allowed_sql()}
)
SELECT {{columns}}, matched.score
FROM matched
JOIN {OPENGAUSS_SCHEMA}.kb_leaf AS leaf ON leaf.leaf_id = matched.leaf_id
WHERE matched.score > 0
ORDER BY matched.score DESC, leaf.locator
LIMIT %(limit)s
""".format(columns=", ".join(f"leaf.{name}" for name in LEAF_COLUMNS))

KEYWORD_MODES = ("legacy", "zh", "bm25")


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


def search_keywords(query: str, limit: int = 5) -> list[dict[str, Any]]:
    """Path 2: match title, locator, keywords, limits, and the clause text."""

    from app.retrieval import connect_kingbase
    from app.retrieval.layered_modes import _layered_keyword_hits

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
        hits = [_public_hit(row, path="keyword", score=float(row["score"])) for row in rows]
        enrich(connection, hits)
        return hits

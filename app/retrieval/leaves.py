"""KingbaseES leaf reads: the public hit shape, batch fetch, and one current leaf.

``connect_kingbase`` is looked up on the package at call time so a caller can
replace the connection without touching this module.
"""

from __future__ import annotations

from typing import Any

from app.storage_mapping import KINGBASE_LEAF_FIELDS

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


def _public_hit(row: dict[str, Any], *, path: str, score: float) -> dict[str, Any]:
    hit = {column: row[column] for column in LEAF_COLUMNS}
    hit["path"] = path
    hit["score"] = score
    return hit


def fetch_leaves(leaf_ids: list[str]) -> dict[str, dict[str, Any]]:
    from app.retrieval import connect_kingbase

    if not leaf_ids:
        return {}
    with connect_kingbase() as connection:
        rows = connection.execute(_BY_IDS_SQL, {"ids": leaf_ids}).fetchall()
    return {row["leaf_id"]: row for row in rows}


def get_current_leaf(leaf_id: str) -> dict[str, Any] | None:
    """Return one current KingbaseES leaf, or None when it is missing or repealed."""

    from app.retrieval import connect_kingbase

    normalized = leaf_id.strip()
    if not normalized:
        return None
    with connect_kingbase() as connection:
        row = connection.execute(_CURRENT_LEAF_SQL, {"leaf_id": normalized}).fetchone()
    if row is None:
        return None
    return {column: row[column] for column in KINGBASE_LEAF_FIELDS}

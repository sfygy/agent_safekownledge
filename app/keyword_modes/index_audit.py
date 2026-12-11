"""Read-only facts about the live leaf table and the side tables.

A side-index build must not change the live leaves, and its result can be
checked against the leaf counts. Nothing here writes.
"""

from __future__ import annotations

from typing import Any


def leaf_snapshot(connection: Any) -> dict[str, Any]:
    """Read the live leaf table facts that a side-index build must not change."""

    total = connection.execute("SELECT count(*) AS n FROM kb.kb_leaf").fetchone()
    current = connection.execute(
        "SELECT count(*) AS n FROM kb.kb_leaf WHERE valid = '现行'"
    ).fetchone()
    types = connection.execute(
        "SELECT leaf_type, count(*) AS n FROM kb.kb_leaf GROUP BY leaf_type ORDER BY leaf_type"
    ).fetchall()
    constraints = connection.execute(
        "SELECT conname FROM pg_constraint WHERE conrelid = 'kb.kb_leaf'::regclass ORDER BY conname"
    ).fetchall()
    return {
        "kb_leaf_total": int(total["n"]),
        "kb_leaf_current": int(current["n"]),
        "leaf_type_counts": {str(row["leaf_type"]): int(row["n"]) for row in types},
        "constraints": [str(row["conname"]) for row in constraints],
    }


def index_snapshot(connection: Any) -> dict[str, int]:
    """Count the side tables so a rebuild can be checked against the leaves.

    A table that has not been created yet counts as zero, so the same call
    works before and after the first build.
    """

    counts: dict[str, int] = {}
    for name in ("kb_leaf_zh_doc", "kb_leaf_bm25_stat"):
        counts[name] = _count(connection, f"SELECT count(*) AS n FROM kb.{name}", f"kb.{name}")
    counts["kb_leaf_bm25_posting"] = _count(
        connection,
        "SELECT count(*) AS n FROM kb.kb_leaf_bm25_posting",
        "kb.kb_leaf_bm25_posting",
    )
    counts["kb_leaf_bm25_posting_leaves"] = _count(
        connection,
        "SELECT count(DISTINCT leaf_id) AS n FROM kb.kb_leaf_bm25_posting",
        "kb.kb_leaf_bm25_posting",
    )
    return counts


def _count(connection: Any, sql: str, table: str) -> int:
    exists = connection.execute(
        "SELECT to_regclass(%(name)s) AS regclass", {"name": table}
    ).fetchone()
    if exists is None or exists["regclass"] is None:
        return 0
    row = connection.execute(sql).fetchone()
    return int(row["n"])

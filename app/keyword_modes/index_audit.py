"""Read-only facts about the live leaf table and the side tables.

A side-index build must not change the live leaves, and its result can be
checked against the leaf counts. Nothing here writes.
"""

from __future__ import annotations

from typing import Any

from app.db_schema import OPENGAUSS_SCHEMA, site_schema_provisioned


def leaf_snapshot(connection: Any) -> dict[str, Any]:
    """Read the live leaf table facts that a side-index build must not change."""

    total = connection.execute(f"SELECT count(*) AS n FROM {OPENGAUSS_SCHEMA}.kb_leaf").fetchone()
    current = connection.execute(
        f"SELECT count(*) AS n FROM {OPENGAUSS_SCHEMA}.kb_leaf WHERE valid = '现行'"
    ).fetchone()
    types = connection.execute(
        f"SELECT leaf_type, count(*) AS n FROM {OPENGAUSS_SCHEMA}.kb_leaf GROUP BY leaf_type ORDER BY leaf_type"
    ).fetchall()
    constraints = connection.execute(
        f"SELECT conname FROM pg_constraint WHERE conrelid = '{OPENGAUSS_SCHEMA}.kb_leaf'::regclass ORDER BY conname"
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
        counts[name] = _count(connection, f"SELECT count(*) AS n FROM {OPENGAUSS_SCHEMA}.{name}", f"{OPENGAUSS_SCHEMA}.{name}")
    counts["kb_leaf_bm25_posting"] = _count(
        connection,
        f"SELECT count(*) AS n FROM {OPENGAUSS_SCHEMA}.kb_leaf_bm25_posting",
        f"{OPENGAUSS_SCHEMA}.kb_leaf_bm25_posting",
    )
    counts["kb_leaf_bm25_posting_leaves"] = _count(
        connection,
        f"SELECT count(DISTINCT leaf_id) AS n FROM {OPENGAUSS_SCHEMA}.kb_leaf_bm25_posting",
        f"{OPENGAUSS_SCHEMA}.kb_leaf_bm25_posting",
    )
    return counts


def table_exists(connection: Any, name: str) -> bool:
    probe = "SELECT to_regclass(%(name)s) AS regclass"
    if site_schema_provisioned() or OPENGAUSS_SCHEMA == "safeqa_v4":
        probe = """
            SELECT c.oid AS regclass FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname || '.' || c.relname = %(name)s
              AND c.relkind IN ('r', 'p', 'v', 'm')
        """
    row = connection.execute(probe, {"name": name}).fetchone()
    return row is not None and row["regclass"] is not None


def _count(connection: Any, sql: str, table: str) -> int:
    if not table_exists(connection, table):
        return 0
    row = connection.execute(sql).fetchone()
    return int(row["n"])

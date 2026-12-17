"""KingbaseES writes for the reviewed-leaf import.

Every function runs on the caller's connection and does not commit, so the
document row, the batch row, and the leaf rows share one transaction.
"""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from app.db_driver import Json
from app.db_schema import OPENGAUSS_SCHEMA, require_text, validate_document_text, validate_leaf_text
from app.leaf_schema import LEAF_FIELDS


def leaf_row(record: dict[str, Any]) -> tuple[Any, ...]:
    validate_leaf_text(record)
    rendered: list[Any] = []
    for name in LEAF_FIELDS:
        value = record[name]
        rendered.append(Json(value) if name == "ontology_refs" else value)
    return tuple(rendered)


def upsert_sql() -> str:
    columns = ", ".join(LEAF_FIELDS)
    placeholders = ", ".join(["%s"] * len(LEAF_FIELDS))
    assignments = ", ".join(f"{name} = EXCLUDED.{name}" for name in LEAF_FIELDS if name != "leaf_id")
    return (
        f"INSERT INTO {OPENGAUSS_SCHEMA}.kb_leaf ({columns}) VALUES ({placeholders}) "
        f"ON CONFLICT (leaf_id) DO UPDATE SET {assignments}"
    )


def upsert_document(connection: Any, source: dict[str, Any]) -> None:
    validate_document_text(source)
    connection.execute(
        f"""
        INSERT INTO {OPENGAUSS_SCHEMA}.kb_document (doc_id, doc_name, level, valid, source_sha256, page_count)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (doc_id) DO UPDATE SET
            doc_name = EXCLUDED.doc_name,
            level = EXCLUDED.level,
            valid = EXCLUDED.valid,
            source_sha256 = EXCLUDED.source_sha256,
            page_count = EXCLUDED.page_count
        """,
        (
            source["doc_id"],
            source["doc_name"],
            source["level"],
            source["valid"],
            source["sha256"],
            int(source["pages"]),
        ),
    )


def insert_batch(connection: Any, source: dict[str, Any], leaf_count: int, source_file: str) -> None:
    require_text(doc_id=source["doc_id"], source_file=source_file)
    connection.execute(
        f"""
        INSERT INTO {OPENGAUSS_SCHEMA}.kb_ingest_batch (batch_id, doc_id, leaf_count, source_file)
        VALUES (%s, %s, %s, %s)
        """,
        (
            f"batch-{uuid4().hex[:12]}",
            source["doc_id"],
            leaf_count,
            source_file,
        ),
    )


def upsert_leaves(connection: Any, records: list[dict[str, Any]]) -> None:
    connection.executemany(upsert_sql(), [leaf_row(record) for record in records])


def count_leaves(connection: Any) -> int:
    return connection.execute(f"SELECT count(*) AS n FROM {OPENGAUSS_SCHEMA}.kb_leaf").fetchone()["n"]

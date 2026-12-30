"""Build the side indexes used by the Chinese and BM25 modes.

Reading kb_leaf is the only contact with the live table. Writes go to
kb_leaf_zh_doc, kb_leaf_bm25_stat, and kb_leaf_bm25_posting.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# The read-only facts a build is checked against live in index_audit and stay
# importable from here for the build script and its tests.
from app.db_schema import OPENGAUSS_SCHEMA, render_kb_ddl, site_schema_provisioned
from app.keyword_modes.index_audit import index_snapshot, leaf_snapshot
from app.keyword_modes.tokenize import content_tokens, locator_token
from app.keyword_modes.zh_mode import render_tsvector


SQL_PATH = Path(__file__).resolve().parents[2] / "sql" / "keyword_modes.sql"

# Title, keywords, and locator outrank a value name. Body text stays at 1
# and is stored in its own field so a search can leave it out.
_HEAD_FIELDS = (
    ("title_name", 3, "A"),
    ("keywords", 3, "A"),
    ("locator", 3, "A"),
    ("limit_name", 2, "B"),
)


@dataclass(frozen=True)
class LeafIndex:
    leaf_id: str
    document_head: str
    document_text: str
    postings: tuple[tuple[str, str, int], ...]
    head_tokens: int
    text_tokens: int


def sql_statements(script: str) -> list[str]:
    statements: list[str] = []
    for chunk in script.split(";"):
        lines = [line for line in chunk.splitlines() if not line.strip().startswith("--")]
        statement = "\n".join(lines).strip()
        if statement:
            statements.append(statement)
    return statements


def _parts(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value if str(item).strip()]
    return [str(value)]


def _field_tokens(field: str, value: object, cut: Any) -> list[str]:
    tokens: list[str] = []
    for part in _parts(value):
        tokens.extend(content_tokens(part, cut=cut))
        if field == "locator":
            extra = locator_token(part)
            if extra and extra not in tokens:
                tokens.append(extra)
    return tokens


def compile_leaf(leaf: Mapping[str, Any], *, cut: Any = None) -> LeafIndex:
    """Turn one leaf into a weighted tsvector and BM25 postings."""

    head_sequence: list[tuple[str, str]] = []
    head_counts: Counter[str] = Counter()
    head_length = 0
    for field, boost, weight in _HEAD_FIELDS:
        tokens = _field_tokens(field, leaf.get(field), cut)
        head_length += len(tokens)
        for token in tokens:
            head_sequence.append((token, weight))
            head_counts[token] += boost
    text_tokens = _field_tokens("text", leaf.get("text"), cut)
    text_counts: Counter[str] = Counter(text_tokens)
    postings = tuple(
        (token, "head", tf) for token, tf in sorted(head_counts.items())
    ) + tuple((token, "text", tf) for token, tf in sorted(text_counts.items()))
    return LeafIndex(
        leaf_id=str(leaf["leaf_id"]),
        document_head=render_tsvector(head_sequence),
        document_text=render_tsvector((token, "C") for token in text_tokens),
        postings=postings,
        head_tokens=head_length,
        text_tokens=len(text_tokens),
    )


def apply_ddl(connection: Any, script: str | None = None) -> None:
    if script is None and (site_schema_provisioned() or OPENGAUSS_SCHEMA == "safeqa_v4"):
        return
    text = script if script is not None else SQL_PATH.read_text(encoding="utf-8")
    for statement in sql_statements(render_kb_ddl(text)):
        connection.execute(statement)


def write_index(connection: Any, compiled: list[LeafIndex]) -> dict[str, int]:
    connection.execute(f"DELETE FROM {OPENGAUSS_SCHEMA}.kb_leaf_bm25_posting")
    connection.execute(f"DELETE FROM {OPENGAUSS_SCHEMA}.kb_leaf_bm25_stat")
    connection.execute(f"DELETE FROM {OPENGAUSS_SCHEMA}.kb_leaf_zh_doc")
    if compiled:
        with connection.cursor() as cursor:
            cursor.executemany(
                f"""
                INSERT INTO {OPENGAUSS_SCHEMA}.kb_leaf_zh_doc (leaf_id, document_head, document_text)
                VALUES (%(leaf_id)s, %(document_head)s::tsvector, %(document_text)s::tsvector)
                """,
                [
                    {
                        "leaf_id": item.leaf_id,
                        # Whitespace parses as an empty vector even when '' is NULL.
                        "document_head": item.document_head or " ",
                        "document_text": item.document_text or " ",
                    }
                    for item in compiled
                ],
            )
            cursor.executemany(
                f"""
                INSERT INTO {OPENGAUSS_SCHEMA}.kb_leaf_bm25_stat (leaf_id, head_tokens, text_tokens)
                VALUES (%(leaf_id)s, %(head_tokens)s, %(text_tokens)s)
                """,
                [
                    {
                        "leaf_id": item.leaf_id,
                        "head_tokens": item.head_tokens,
                        "text_tokens": item.text_tokens,
                    }
                    for item in compiled
                ],
            )
            postings = [
                {"leaf_id": item.leaf_id, "token": token, "field": field, "tf": tf}
                for item in compiled
                for token, field, tf in item.postings
            ]
            if postings:
                cursor.executemany(
                    f"""
                    INSERT INTO {OPENGAUSS_SCHEMA}.kb_leaf_bm25_posting (leaf_id, token, field, tf)
                    VALUES (%(leaf_id)s, %(token)s, %(field)s, %(tf)s)
                    """,
                    postings,
                )
    else:
        postings = []
    return {"leaves": len(compiled), "postings": len(postings)}


def build_keyword_mode_index(connection: Any, *, cut: Any = None) -> dict[str, int]:
    """Create the side tables and refill them from the current leaves.

    The isolated v4 import also admits pending leaves.
    """

    apply_ddl(connection)
    predicate = "valid = '现行'"
    if OPENGAUSS_SCHEMA == "safeqa_v4":
        predicate = "valid IN ('现行', '待确认')"
    rows = connection.execute(
        f"""
        SELECT leaf_id, title_name, locator, keywords, limit_name, text
        FROM {OPENGAUSS_SCHEMA}.kb_leaf
        WHERE {predicate}
        """
    ).fetchall()
    compiled = [compile_leaf(row, cut=cut) for row in rows]
    written = write_index(connection, compiled)
    return written

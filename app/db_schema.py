"""Validated SQL identifiers. Set the environment before importing SQL modules."""

import os
import re
from pathlib import Path

from app.env import _load_dotenv
from app.site_databases import SITE_DATABASES

_load_dotenv(Path(__file__).resolve().parents[1] / ".env", keys={
    "MILVUS_COLLECTION", "MILVUS_URI",
    "OPENGAUSS_DB", "OPENGAUSS_SCHEMA", "OPENGAUSS_HOST", "OPENGAUSS_PORT",
    "OPENGAUSS_USER", "OPENGAUSS_PASSWORD", "OPENGAUSS_READONLY_USER",
    "OPENGAUSS_READONLY_PASSWORD", "OPENGAUSS_STATEMENT_TIMEOUT_MS", "A2A_OPENGAUSS_SCHEMA", "LNG_DB_DRIVER",
})


def schema_name(key: str, default: str) -> str:
    value = os.getenv(key, default)
    if value == "" and key == "A2A_OPENGAUSS_SCHEMA":
        return default
    if not re.fullmatch(r"[a-z_][a-z0-9_]*", value):
        raise ValueError(f"Invalid schema identifier for {key}")
    return value


OPENGAUSS_SCHEMA = schema_name("OPENGAUSS_SCHEMA", "safeqa")


def site_schema_provisioned() -> bool:
    """The agents database uses the DBA script, including its indexes."""
    return OPENGAUSS_SCHEMA == "safeqa" and os.getenv("OPENGAUSS_DB", "agents") in SITE_DATABASES


def render_kb_ddl(template: str) -> str:
    """Render the repository DDL and migration templates before adding data."""
    template = re.sub(r"\bkb(?=\.)", OPENGAUSS_SCHEMA, template)
    template = template.replace("SCHEMA IF NOT EXISTS kb;", f"SCHEMA IF NOT EXISTS {OPENGAUSS_SCHEMA};")
    template = template.replace("SCHEMA kb;", f"SCHEMA {OPENGAUSS_SCHEMA};")
    template = template.replace("SCHEMA kb TO", f"SCHEMA {OPENGAUSS_SCHEMA} TO")
    return template.replace("nsp.nspname = 'kb'", f"nsp.nspname = '{OPENGAUSS_SCHEMA}'")


def normalize_leaf_row(row: dict) -> dict:
    """Restore the empty obligation allowed by the leaf contract in A mode."""
    if "obligation" in row and row["obligation"] is None:
        return {**row, "obligation": ""}
    return row


def validate_leaf_text(record: dict) -> None:
    require_text(**{name: record[name] for name in (
        "leaf_id", "doc_id", "doc_name", "title_name", "locator", "leaf_type",
        "text", "level", "valid",
    )})


def validate_document_text(source: dict) -> None:
    require_text(**{name: source[name] for name in ("doc_id", "doc_name", "level", "valid", "sha256")})


def require_text(**fields: object) -> None:
    """Some database compatibility modes convert empty strings to NULL."""
    for name, value in fields.items():
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} must be non-empty text")


SIDECARS = ("kb_chunk_raw", "kb_chunk_leaf_map", "kb_figure_assets")


def installed_sidecars(connection, schema: str) -> set[str]:
    """Support both tuple and dict cursors used by the import scripts."""
    rows = connection.execute(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = %s AND table_name = ANY(%s)",
        (schema, list(SIDECARS)),
    ).fetchall()
    return {row["table_name"] if isinstance(row, dict) else row[0] for row in rows}


def has_v4_links(connection) -> bool:
    """Optional 004 capability. Never require an upgrade at service startup."""
    row = connection.execute(
        """SELECT count(*) = 2 AND EXISTS (
               SELECT 1 FROM information_schema.tables
               WHERE table_schema = %s AND table_name = 'kb_figure_assets'
           ) AS ready
           FROM information_schema.columns
           WHERE table_schema = %s AND table_name = 'kb_chunk_raw'
             AND column_name IN ('related_table_ids', 'related_figure_ids')""",
        (OPENGAUSS_SCHEMA, OPENGAUSS_SCHEMA),
    ).fetchone()
    return row["ready"]

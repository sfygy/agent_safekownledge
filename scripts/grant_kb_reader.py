"""Optional DBA provisioning of kb_reader. Site startup only needs agents_user."""

from __future__ import annotations

import json
import os
from pathlib import Path

from app.db_schema import OPENGAUSS_SCHEMA, SIDECARS, installed_sidecars, render_kb_ddl
from app import db_driver as psycopg
from app.db_driver import sql

from app.db_connection import connect_kingbase
from app.site_databases import guard_knowledge_write


def _statements(path: Path) -> list[str]:
    statements = []
    for raw in path.read_text(encoding="utf-8").split(";"):
        lines = [line for line in raw.splitlines() if line.strip() and not line.strip().startswith("--")]
        statement = "\n".join(lines).strip()
        if statement:
            statements.append(statement)
    return statements


ROOT = Path(__file__).resolve().parents[1]
GRANT_SQL = ROOT / "sql" / "kb_readonly.sql"
ROLE = "kb_reader"


def _ensure_role(connection: psycopg.Connection, password: str) -> str:
    connection.autocommit = True
    exists = connection.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (ROLE,)).fetchone()
    statement = "ALTER USER kb_reader WITH PASSWORD {}"
    action = "updated"
    if exists is None:
        statement = "CREATE USER kb_reader WITH PASSWORD {}"
        action = "created"
    try:
        connection.execute(sql.SQL(statement).format(sql.Literal(password)))
    except psycopg.Error as exc:
        raise RuntimeError(f"role statement failed: {psycopg.sqlstate(exc)}") from None
    database = sql.Identifier(os.getenv("OPENGAUSS_DB", "agents"))
    connection.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO kb_reader").format(database))
    missing = set(SIDECARS) - installed_sidecars(connection, OPENGAUSS_SCHEMA)
    for grant in _statements(GRANT_SQL):
        if any(f"TABLE kb.{table} " in grant for table in missing):
            continue
        if not grant.startswith("GRANT CONNECT"):
            connection.execute(render_kb_ddl(grant))
    return action


def _reader_denied(connection: psycopg.Connection, query: str, params: tuple[object, ...]) -> str:
    try:
        connection.execute(query, params)
    except psycopg.Error as exc:
        connection.rollback()
        if psycopg.sqlstate(exc) != "42501":
            raise
        return "42501"
    connection.rollback()
    raise RuntimeError("read-only role was able to change a leaf")


def main() -> int:
    try:
        guard_knowledge_write()
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    password = os.getenv("OPENGAUSS_READONLY_PASSWORD", "")
    if not password.strip() or os.getenv("OPENGAUSS_READONLY_USER", "").strip() not in ("", ROLE):
        raise SystemExit("Set OPENGAUSS_READONLY_PASSWORD for kb_reader before provisioning")
    with connect_kingbase(readonly=False) as admin:
        action = _ensure_role(admin, password)

    with connect_kingbase() as reader:
        overview = reader.execute(
            f"""
            SELECT leaf_id, doc_name, locator, text
            FROM {OPENGAUSS_SCHEMA}.v_kb_leaf_overview
            WHERE valid = '现行'
            ORDER BY leaf_id LIMIT 1
            """
        ).fetchone() or {}
        count = reader.execute(
            f"SELECT count(*) AS n FROM {OPENGAUSS_SCHEMA}.v_kb_leaf_overview WHERE valid = '现行'"
        ).fetchone()["n"]
        denied = {
            "update": _reader_denied(
                reader,
                f"UPDATE {OPENGAUSS_SCHEMA}.kb_leaf SET text = text WHERE leaf_id = %s",
                (overview.get("leaf_id"),),
            ),
            "insert": _reader_denied(
                reader,
                f"""
                INSERT INTO {OPENGAUSS_SCHEMA}.kb_document (doc_id, doc_name, level, valid, source_sha256, page_count)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                ("doc-readonly-probe", "探针", "集团级", "现行", "0" * 64, 1),
            ),
        }

    print(json.dumps({
        "role": action,
        "user": ROLE,
        "leaf_count": int(count),
        "sample_leaf_id": overview.get("leaf_id"),
        "sample_locator": overview.get("locator"),
        "sample_doc_name": overview.get("doc_name"),
        "sample_has_definition": "逸散性泄漏" in overview.get("text", ""),
        "denied": denied,
        "password_printed": False,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

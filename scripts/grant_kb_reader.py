"""Create the local read-only Kingbase role used by DBeaver.

The password is read from KINGBASE_READONLY_PASSWORD. When that variable is
missing, a new value is appended to the gitignored .env file. The password is
not printed.
"""

from __future__ import annotations

import json
import os
import secrets
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from app.retrieval import connect_kingbase


def _statements(path: Path) -> list[str]:
    statements = []
    for raw in path.read_text(encoding="utf-8").split(";"):
        lines = [line for line in raw.splitlines() if line.strip() and not line.strip().startswith("--")]
        statement = "\n".join(lines).strip()
        if statement:
            statements.append(statement)
    return statements


ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = ROOT / ".env"
GRANT_SQL = ROOT / "sql" / "kb_readonly.sql"
ROLE = "kb_reader"


def _load_env_file() -> None:
    if not ENV_PATH.exists():
        return
    for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _password() -> str:
    configured = os.getenv("KINGBASE_READONLY_PASSWORD", "").strip()
    if configured:
        return configured
    generated = secrets.token_urlsafe(18)
    with ENV_PATH.open("a", encoding="utf-8") as stream:
        stream.write(f"\nKINGBASE_READONLY_PASSWORD={generated}\n")
    os.environ["KINGBASE_READONLY_PASSWORD"] = generated
    return generated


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
        raise RuntimeError(f"role statement failed: {exc.sqlstate}") from None
    for grant in _statements(GRANT_SQL):
        connection.execute(grant)
    return action


def _reader_denied(connection: psycopg.Connection, query: str, params: tuple[object, ...]) -> str:
    try:
        connection.execute(query, params)
    except psycopg.Error as exc:
        connection.rollback()
        return exc.sqlstate or exc.__class__.__name__
    connection.rollback()
    raise RuntimeError("read-only role was able to change a leaf")


def main() -> int:
    _load_env_file()
    password = _password()
    with connect_kingbase(readonly=False) as admin:
        action = _ensure_role(admin, password)
        host = os.getenv("KINGBASE_HOST", "127.0.0.1")
        port = int(os.getenv("KINGBASE_PORT", "54321"))
        dbname = os.getenv("KINGBASE_DB", "lng_kb")

    with psycopg.connect(
        host=host,
        port=port,
        user=ROLE,
        password=password,
        dbname=dbname,
        row_factory=dict_row,
        connect_timeout=10,
    ) as reader:
        overview = reader.execute(
            """
            SELECT leaf_id, doc_name, locator, text
            FROM kb.v_kb_leaf_overview
            WHERE locator = %s AND valid = '现行'
            """,
            ("第三条（二）",),
        ).fetchone()
        count = reader.execute(
            "SELECT count(*) AS n FROM kb.v_kb_leaf_overview WHERE valid = '现行'"
        ).fetchone()["n"]
        denied = {
            "update": _reader_denied(
                reader,
                "UPDATE kb.kb_leaf SET text = text WHERE leaf_id = %s",
                (overview["leaf_id"],),
            ),
            "insert": _reader_denied(
                reader,
                """
                INSERT INTO kb.kb_document (doc_id, doc_name, level, valid, source_sha256, page_count)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                ("doc-readonly-probe", "探针", "集团级", "现行", "0" * 64, 1),
            ),
        }

    print(json.dumps({
        "role": action,
        "user": ROLE,
        "leaf_count": int(count),
        "sample_leaf_id": overview["leaf_id"],
        "sample_locator": overview["locator"],
        "sample_doc_name": overview["doc_name"],
        "sample_has_definition": "逸散性泄漏" in overview["text"],
        "denied": denied,
        "password_printed": False,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

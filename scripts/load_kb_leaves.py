"""Create the KingbaseES leaf tables and load the reviewed JSONL leaves.

The loaded columns are the design-document fields plus title_name. Review-only
columns are not written. Milvus is not populated by this script.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.leaf_schema import LEAF_FIELDS, validate_leaf_record
from app.storage_mapping import STRING_LIST_FIELDS
from scripts.load_guards import guard_kingbase_load, kingbase_database_name


DEFAULT_JSONL = ROOT / "artifacts" / "phase2" / "leaves.jsonl"
DEFAULT_MANIFEST = ROOT / "artifacts" / "phase2" / "leaf_manifest.json"
DEFAULT_SCHEMA = ROOT / "sql" / "kb_leaf.sql"
DEFAULT_MIGRATION = ROOT / "sql" / "migrations" / "001_unique_doc_id_locator.sql"

# R-01: kb.kb_leaf must be unique per (doc_id, locator). The legacy schema had a
# global UNIQUE (locator), which rejects two documents that both use '第一条'.
_UNIQUE_CONSTRAINT_SQL = """
SELECT con.conname,
       (SELECT array_agg(att.attname::text ORDER BY key_pos.ord)
          FROM unnest(con.conkey) WITH ORDINALITY AS key_pos(attnum, ord)
          JOIN pg_attribute AS att
            ON att.attrelid = con.conrelid AND att.attnum = key_pos.attnum) AS columns
  FROM pg_constraint AS con
  JOIN pg_class AS rel ON rel.oid = con.conrelid
  JOIN pg_namespace AS nsp ON nsp.oid = rel.relnamespace
 WHERE nsp.nspname = 'kb'
   AND rel.relname = 'kb_leaf'
   AND con.contype = 'u'
 ORDER BY con.conname
"""


def _unique_constraint_columns(connection) -> list[list[str]]:
    rows = connection.execute(_UNIQUE_CONSTRAINT_SQL).fetchall()
    return [[str(column) for column in row[1]] for row in rows]


def ensure_doc_locator_unique(connection, *, migration_sql: str, apply_migration: bool) -> dict[str, object]:
    """Refuse a legacy UNIQUE (locator) on kb.kb_leaf; migrate only on request.

    ``CREATE TABLE IF NOT EXISTS`` leaves an already existing legacy table
    untouched, so the constraint is verified instead of assumed. The migration
    is idempotent and only ever touches the connected database.
    """

    columns = _unique_constraint_columns(connection)
    legacy = [cols for cols in columns if cols == ["locator"]]
    migrated = False
    if legacy and apply_migration:
        connection.execute(migration_sql)
        migrated = True
        columns = _unique_constraint_columns(connection)
        legacy = [cols for cols in columns if cols == ["locator"]]
    if legacy:
        raise SystemExit(
            "kb.kb_leaf 仍是单列 UNIQUE (locator)，跨文档同名条款会被拒绝；"
            "请先对该库执行 sql/migrations/001_unique_doc_id_locator.sql，"
            "或显式传入 --apply-composite-unique-migration"
        )
    if ["doc_id", "locator"] not in columns:
        raise SystemExit("kb.kb_leaf 缺少 UNIQUE (doc_id, locator)，拒绝加载")
    return {"unique_constraints": columns, "migrated": migrated}


def _sql_literal(value: object) -> str:
    if value is None:
        return "NULL"
    return "'" + str(value).replace("'", "''") + "'"


def _sql_text_array(values: list[str]) -> str:
    if not values:
        return "ARRAY[]::text[]"
    return "ARRAY[" + ", ".join(_sql_literal(item) for item in values) + "]::text[]"


def _sql_json(value: object) -> str:
    return _sql_literal(json.dumps(value, ensure_ascii=False)) + "::jsonb"


def _leaf_values(record: dict[str, object]) -> str:
    rendered: list[str] = []
    for field in LEAF_FIELDS:
        value = record[field]
        if field in STRING_LIST_FIELDS:
            rendered.append(_sql_text_array(value))  # type: ignore[arg-type]
        elif field == "ontology_refs":
            rendered.append(_sql_json(value))
        else:
            rendered.append(_sql_literal(value))
    return ", ".join(rendered)


def _read_jsonl(path: Path) -> list[dict[str, object]]:
    records: list[dict[str, object]] = []
    with path.open("r", encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            record = json.loads(line)
            errors = validate_leaf_record(record, line_number=line_number)
            if errors:
                raise SystemExit("\n".join(errors))
            records.append(record)
    return records


def _split_sql(script: str) -> list[str]:
    """Split a SQL script on semicolons that are outside quotes and line comments."""

    statements: list[str] = []
    current: list[str] = []
    in_single = False
    in_line_comment = False
    index = 0
    while index < len(script):
        char = script[index]
        nxt = script[index + 1] if index + 1 < len(script) else ""
        if in_line_comment:
            current.append(char)
            if char == "\n":
                in_line_comment = False
            index += 1
            continue
        if in_single:
            current.append(char)
            if char == "'" and nxt == "'":
                current.append(nxt)
                index += 2
                continue
            if char == "'":
                in_single = False
            index += 1
            continue
        if char == "-" and nxt == "-":
            in_line_comment = True
            current.append(char)
            index += 1
            continue
        if char == "'":
            in_single = True
            current.append(char)
            index += 1
            continue
        if char == ";":
            statement = "".join(current).strip()
            if statement:
                statements.append(statement)
            current = []
            index += 1
            continue
        current.append(char)
        index += 1
    tail = "".join(current).strip()
    if tail:
        statements.append(tail)
    return statements


def _source(manifest: dict[str, object]) -> dict[str, object]:
    source = manifest["source_pdf"]
    if not isinstance(source, dict):
        raise SystemExit("manifest source_pdf is missing")
    return source


def _document_sql(manifest: dict[str, object]) -> str:
    source = _source(manifest)
    doc_id = str(source["doc_id"])
    return (
        "INSERT INTO kb.kb_document (doc_id, doc_name, level, valid, source_sha256, page_count) "
        f"VALUES ({_sql_literal(doc_id)}, {_sql_literal(source['doc_name'])}, "
        f"{_sql_literal(source['level'])}, {_sql_literal(source['valid'])}, "
        f"{_sql_literal(source['sha256'])}, {int(source['pages'])});"
    )


def _batch_sql(records: list[dict[str, object]], manifest: dict[str, object]) -> str:
    source = _source(manifest)
    doc_id = str(source["doc_id"])
    batch_id = f"batch-{doc_id}"
    source_file = str(source.get("path") or "leaves.jsonl")
    return (
        "INSERT INTO kb.kb_ingest_batch (batch_id, doc_id, leaf_count, source_file) "
        f"VALUES ({_sql_literal(batch_id)}, {_sql_literal(doc_id)}, {len(records)}, "
        f"{_sql_literal(source_file)});"
    )


def _insert_sql(records: list[dict[str, object]]) -> list[str]:
    columns = ", ".join(LEAF_FIELDS)
    return [
        f"INSERT INTO kb.kb_leaf ({columns}) VALUES ({_leaf_values(record)});"
        for record in records
    ]


def _build_sql(schema_sql: str, records: list[dict[str, object]], manifest: dict[str, object]) -> str:
    return "\n".join(
        [
            schema_sql.rstrip(),
            "BEGIN;",
            "TRUNCATE TABLE kb.kb_leaf, kb.kb_ingest_batch, kb.kb_document;",
            _document_sql(manifest),
            _batch_sql(records, manifest),
            *_insert_sql(records),
            "COMMIT;",
            "",
        ]
    )


def _data_statements(records: list[dict[str, object]], manifest: dict[str, object]) -> list[str]:
    statements = [
        "TRUNCATE TABLE kb.kb_leaf, kb.kb_ingest_batch, kb.kb_document",
        _document_sql(manifest).rstrip(";"),
        _batch_sql(records, manifest).rstrip(";"),
    ]
    statements.extend(statement.rstrip(";") for statement in _insert_sql(records))
    return statements


def _connect(dbname: str, *, autocommit: bool):
    import psycopg

    return psycopg.connect(
        host=os.getenv("KINGBASE_HOST", "127.0.0.1"),
        port=int(os.getenv("KINGBASE_PORT", "54321")),
        user=os.getenv("KINGBASE_USER", "system"),
        password=os.environ["KINGBASE_PASSWORD"],
        dbname=dbname,
        connect_timeout=10,
        autocommit=autocommit,
    )


def _database_missing(exc: BaseException) -> bool:
    message = str(exc).lower()
    return "does not exist" in message or "不存在" in message


def _ensure_database() -> str:
    import psycopg

    target = kingbase_database_name()
    try:
        with _connect(target, autocommit=True):
            return target
    except psycopg.OperationalError as exc:
        if not _database_missing(exc):
            raise SystemExit(f"无法连接 KingbaseES 数据库 {target}: {exc}") from exc

    for maintenance in ("kingbase", "test", "postgres", "template1", "security"):
        try:
            with _connect(maintenance, autocommit=True) as connection:
                row = connection.execute(
                    "SELECT 1 FROM pg_database WHERE datname = %s",
                    (target,),
                ).fetchone()
                if row is None:
                    connection.execute(f"CREATE DATABASE {target}")
            return target
        except psycopg.OperationalError as exc:
            if _database_missing(exc):
                continue
            raise SystemExit(f"无法连接 KingbaseES 维护库 {maintenance}: {exc}") from exc
    raise SystemExit(f"找不到可连接的 KingbaseES 维护库，无法创建 {target}")


def _load_via_psycopg(
    schema_sql: str,
    records: list[dict[str, object]],
    manifest: dict[str, object],
    *,
    migration_sql: str = "",
    apply_migration: bool = False,
) -> None:
    target = _ensure_database()
    with _connect(target, autocommit=True) as connection:
        for statement in _split_sql(schema_sql):
            connection.execute(statement)
        constraint_state = ensure_doc_locator_unique(
            connection,
            migration_sql=migration_sql,
            apply_migration=apply_migration,
        )
    with _connect(target, autocommit=False) as connection:
        for statement in _data_statements(records, manifest):
            connection.execute(statement)
        count = connection.execute("SELECT count(*) FROM kb.kb_leaf").fetchone()
    loaded = int(count[0]) if count is not None else 0
    print(loaded)
    print(
        json.dumps(
            {
                "database": target,
                "table": "kb.kb_leaf",
                "loaded": len(records),
                "unique_constraints": constraint_state["unique_constraints"],
                "migrated": constraint_state["migrated"],
            },
            ensure_ascii=False,
        )
    )
    if loaded != len(records):
        raise SystemExit(f"loaded {loaded} leaves, expected {len(records)}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jsonl", type=Path, default=DEFAULT_JSONL)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--schema", type=Path, default=DEFAULT_SCHEMA)
    parser.add_argument("--migration", type=Path, default=DEFAULT_MIGRATION)
    parser.add_argument(
        "--allow-baseline",
        action="store_true",
        help="显式允许写入生产 Kingbase 库 lng_kb",
    )
    parser.add_argument(
        "--apply-composite-unique-migration",
        action="store_true",
        help="目标库仍是单列 UNIQUE (locator) 时，先对目标库执行 001_unique_doc_id_locator.sql",
    )
    args = parser.parse_args()
    guard_kingbase_load(allow_baseline=args.allow_baseline)
    jsonl_path = args.jsonl if args.jsonl.is_absolute() else ROOT / args.jsonl
    manifest_path = args.manifest if args.manifest.is_absolute() else ROOT / args.manifest
    schema_path = args.schema if args.schema.is_absolute() else ROOT / args.schema
    migration_path = args.migration if args.migration.is_absolute() else ROOT / args.migration

    records = _read_jsonl(jsonl_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    schema_sql = schema_path.read_text(encoding="utf-8")
    migration_sql = migration_path.read_text(encoding="utf-8")
    _load_via_psycopg(
        schema_sql,
        records,
        manifest,
        migration_sql=migration_sql,
        apply_migration=args.apply_composite_unique_migration,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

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

from app.db_schema import (
    OPENGAUSS_SCHEMA, installed_sidecars, render_kb_ddl, require_text, site_schema_provisioned,
    validate_document_text, validate_leaf_text,
)
from app.leaf_schema import LEAF_FIELDS, validate_leaf_record
from app.storage_mapping import STRING_LIST_FIELDS
from scripts.load_guards import SITE_DATABASES, guard_kingbase_load, kingbase_database_name


DEFAULT_JSONL = ROOT / "artifacts" / "phase2" / "leaves.jsonl"
DEFAULT_MANIFEST = ROOT / "artifacts" / "phase2" / "leaf_manifest.json"
DEFAULT_SCHEMA = ROOT / "sql" / "kb_leaf.sql"
DEFAULT_MIGRATION = ROOT / "sql" / "migrations" / "001_unique_doc_id_locator.sql"

# R-01: kb_leaf must be unique per (doc_id, locator). The legacy schema had a
# global UNIQUE (locator), which rejects two documents that both use '第一条'.
_UNIQUE_CONSTRAINT_SQL = f"""
SELECT con.conname,
       (SELECT array_agg(att.attname::text ORDER BY pos)
          FROM generate_subscripts(con.conkey, 1) AS pos
          JOIN pg_attribute AS att
            ON att.attrelid = con.conrelid AND att.attnum = con.conkey[pos]) AS columns
  FROM pg_constraint AS con
  JOIN pg_class AS rel ON rel.oid = con.conrelid
  JOIN pg_namespace AS nsp ON nsp.oid = rel.relnamespace
 WHERE nsp.nspname = '{OPENGAUSS_SCHEMA}'
   AND rel.relname = 'kb_leaf'
   AND con.contype = 'u'
 ORDER BY con.conname
"""


def _unique_constraint_columns(connection) -> list[list[str]]:
    rows = connection.execute(_UNIQUE_CONSTRAINT_SQL).fetchall()
    return [[str(column) for column in row[1]] for row in rows]


def ensure_doc_locator_unique(connection, *, migration_sql: str, apply_migration: bool) -> dict[str, object]:
    """Refuse a legacy UNIQUE (locator) on kb_leaf; migrate only on request.

    ``CREATE TABLE IF NOT EXISTS`` leaves an already existing legacy table
    untouched, so the constraint is verified instead of assumed. The migration
    is idempotent and only ever touches the connected database.
    """

    columns = _unique_constraint_columns(connection)
    legacy = [cols for cols in columns if cols == ["locator"]]
    migrated = False
    if legacy and apply_migration:
        connection.execute(render_kb_ddl(migration_sql))
        migrated = True
        columns = _unique_constraint_columns(connection)
        legacy = [cols for cols in columns if cols == ["locator"]]
    if legacy:
        raise SystemExit(
            f"{OPENGAUSS_SCHEMA}.kb_leaf 仍是单列 UNIQUE (locator)，跨文档同名条款会被拒绝；"
            "请先对该库执行 sql/migrations/001_unique_doc_id_locator.sql，"
            "或显式传入 --apply-composite-unique-migration"
        )
    if ["doc_id", "locator"] not in columns:
        raise SystemExit(f"{OPENGAUSS_SCHEMA}.kb_leaf 缺少 UNIQUE (doc_id, locator)，拒绝加载")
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
    validate_leaf_text(record)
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


def read_schema(path: Path) -> str:
    if site_schema_provisioned() and path.resolve() == DEFAULT_SCHEMA.resolve():
        return ""
    return path.read_text(encoding="utf-8")


def _split_sql(script: str) -> list[str]:
    """Split a SQL script on semicolons that are outside quotes and line comments."""

    script = render_kb_ddl(script)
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
    validate_document_text(source)
    return source


def _document_sql(manifest: dict[str, object]) -> str:
    source = _source(manifest)
    doc_id = str(source["doc_id"])
    return (
        f"INSERT INTO {OPENGAUSS_SCHEMA}.kb_document (doc_id, doc_name, level, valid, source_sha256, page_count) "
        f"VALUES ({_sql_literal(doc_id)}, {_sql_literal(source['doc_name'])}, "
        f"{_sql_literal(source['level'])}, {_sql_literal(source['valid'])}, "
        f"{_sql_literal(source['sha256'])}, {int(source['pages'])});"
    )


def _batch_sql(records: list[dict[str, object]], manifest: dict[str, object]) -> str:
    source = _source(manifest)
    doc_id = str(source["doc_id"])
    batch_id = f"batch-{doc_id}"
    source_file = str(source.get("path") or "leaves.jsonl")
    require_text(source_file=source_file)
    return (
        f"INSERT INTO {OPENGAUSS_SCHEMA}.kb_ingest_batch (batch_id, doc_id, leaf_count, source_file) "
        f"VALUES ({_sql_literal(batch_id)}, {_sql_literal(doc_id)}, {len(records)}, "
        f"{_sql_literal(source_file)});"
    )


def _insert_sql(records: list[dict[str, object]]) -> list[str]:
    columns = ", ".join(LEAF_FIELDS)
    return [
        f"INSERT INTO {OPENGAUSS_SCHEMA}.kb_leaf ({columns}) VALUES ({_leaf_values(record)});"
        for record in records
    ]


def reload_sql(connection, *, include_raw=False):
    tables = ["kb_leaf", "kb_ingest_batch", "kb_document"]
    if connection is not None:
        installed = installed_sidecars(connection, OPENGAUSS_SCHEMA)
        if include_raw and "kb_chunk_leaf_map" not in installed:
            raise ValueError("missing kb_chunk_leaf_map")
        if "kb_chunk_leaf_map" in installed:
            tables.insert(0, "kb_chunk_leaf_map")
        if "kb_figure_assets" in installed:
            tables.insert(0, "kb_figure_assets")
    if include_raw:
        tables.append("kb_chunk_raw")
    return "TRUNCATE TABLE " + ", ".join(f"{OPENGAUSS_SCHEMA}.{name}" for name in tables)


def _data_statements(records: list[dict[str, object]], manifest: dict[str, object], connection=None) -> list[str]:
    statements = [
        reload_sql(connection),
        _document_sql(manifest).rstrip(";"),
        _batch_sql(records, manifest).rstrip(";"),
    ]
    statements.extend(statement.rstrip(";") for statement in _insert_sql(records))
    return statements


def _connect(dbname: str, *, autocommit: bool):
    from app.db_connection import connect_kingbase

    return connect_kingbase(readonly=False, dbname=dbname, autocommit=autocommit, row_factory=None)


def _database_missing(exc: BaseException) -> bool:
    message = str(exc).lower()
    return "does not exist" in message or "不存在" in message


def _ensure_database() -> str:
    from app import db_driver as psycopg

    target = kingbase_database_name()
    if target in SITE_DATABASES:
        return target  # This database is managed by the site DBA.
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


def commit_and_count_leaves(connection) -> int:
    connection.commit()
    row = connection.execute(f"SELECT count(*) FROM {OPENGAUSS_SCHEMA}.kb_leaf").fetchone()
    if row is None:
        raise SystemExit("导入已提交，未能读取叶子总数，请核查数据库")
    return int(row[0])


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
        for statement in _data_statements(records, manifest, connection):
            connection.execute(statement)
        loaded = commit_and_count_leaves(connection)
    print(loaded)
    print(
        json.dumps(
            {
                "database": target,
                "table": f"{OPENGAUSS_SCHEMA}.kb_leaf",
                "loaded": loaded,
                "expected": len(records),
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
        help="允许重装本地 lng_kb，禁止单文档覆盖 agents.safeqa",
    )
    parser.add_argument(
        "--apply-composite-unique-migration",
        action="store_true",
        help="目标库仍是单列 UNIQUE (locator) 时，先对目标库执行 001_unique_doc_id_locator.sql",
    )
    args = parser.parse_args()
    target_db = guard_kingbase_load(allow_baseline=args.allow_baseline)
    if target_db in SITE_DATABASES and OPENGAUSS_SCHEMA == "safeqa":
        raise SystemExit(
            f"禁止单文档覆盖 {target_db}.safeqa，请使用 scripts/load_eval_documents.py "
            "--bundle-dir formal_903/docs --allow-baseline 校验导入 10 份资料、903 条正式叶子"
        )
    jsonl_path = args.jsonl if args.jsonl.is_absolute() else ROOT / args.jsonl
    manifest_path = args.manifest if args.manifest.is_absolute() else ROOT / args.manifest
    schema_path = args.schema if args.schema.is_absolute() else ROOT / args.schema
    migration_path = args.migration if args.migration.is_absolute() else ROOT / args.migration

    records = _read_jsonl(jsonl_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    schema_sql = read_schema(schema_path)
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

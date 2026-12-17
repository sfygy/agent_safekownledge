"""Load converted documents into an evaluation or explicitly approved production database.

By default the knowledge tables are truncated once, then every document is inserted.
``--append`` keeps existing rows and inserts only the given documents.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db_schema import OPENGAUSS_SCHEMA
from scripts.load_guards import SITE_DATABASES, formal_leaf_ids, guard_kingbase_load
from scripts.load_kb_leaves import (
    _batch_sql,
    _connect,
    _document_sql,
    _ensure_database,
    _insert_sql,
    _read_jsonl,
    _split_sql,
    commit_and_count_leaves,
    read_schema,
    ensure_doc_locator_unique,
)

DEFAULT_SCHEMA = ROOT / "sql" / "kb_leaf.sql"
DEFAULT_MIGRATION = ROOT / "sql" / "migrations" / "001_unique_doc_id_locator.sql"

# A locator is unique inside one document, not across documents: two documents
# may both have '第一条'. leaf_id stays globally unique.
_CONFLICT_SQL = (
    f"SELECT leaf_id FROM {OPENGAUSS_SCHEMA}.kb_leaf "
    "WHERE leaf_id = ANY(%s) OR (doc_id = %s AND locator = ANY(%s)) LIMIT 1"
)


def _existing_conflict(connection, doc_id: str, records: list[dict[str, object]]) -> str | None:
    """Return the leaf_id already stored for this document, if any."""

    leaf_ids = [str(record["leaf_id"]) for record in records]
    locators = [str(record["locator"]) for record in records]
    conflict = connection.execute(_CONFLICT_SQL, (leaf_ids, doc_id, locators)).fetchone()
    return str(conflict[0]) if conflict is not None else None


def _document_paths(args: argparse.Namespace) -> list[tuple[Path, Path]]:
    if args.bundle_dir is None:
        if not args.jsonl or len(args.jsonl) != len(args.manifest):
            raise SystemExit("请提供 --bundle-dir 或数量一致的 --jsonl 与 --manifest")
        return list(zip(args.jsonl, args.manifest, strict=True))
    if args.jsonl or args.manifest:
        raise SystemExit("--bundle-dir 不能与 --jsonl 或 --manifest 混用")
    root = ROOT / args.bundle_dir
    if not root.is_dir():
        raise SystemExit(f"文档目录不存在: {root}")
    paths = []
    for directory in sorted(root.iterdir()):
        if directory.is_dir():
            leaves = directory / "leaves.jsonl"
            manifest = directory / "manifest.json"
            if not leaves.is_file() or not manifest.is_file():
                raise SystemExit(f"{directory} 缺少 leaves.jsonl 或 manifest.json")
            paths.append((leaves, manifest))
    if not paths:
        raise SystemExit(f"{root} 没有文档子目录")
    return paths


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jsonl", type=Path, action="append", default=[])
    parser.add_argument("--manifest", type=Path, action="append", default=[])
    parser.add_argument("--bundle-dir", type=Path, help="按子目录名顺序加载 leaves.jsonl 和 manifest.json")
    parser.add_argument("--allow-baseline", action="store_true", help="显式允许写入生产库")
    parser.add_argument("--schema", type=Path, default=DEFAULT_SCHEMA)
    parser.add_argument("--migration", type=Path, default=DEFAULT_MIGRATION)
    parser.add_argument(
        "--append",
        action="store_true",
        help="保留评测库已有叶子，只插入本次文档",
    )
    parser.add_argument(
        "--apply-composite-unique-migration",
        action="store_true",
        help="评测库仍是单列 UNIQUE (locator) 时，先对该库执行 001_unique_doc_id_locator.sql",
    )
    args = parser.parse_args()
    paths = _document_paths(args)
    target_db = guard_kingbase_load(allow_baseline=args.allow_baseline)

    batches = []
    for jsonl_path, manifest_path in paths:
        records = _read_jsonl(ROOT / jsonl_path)
        manifest = json.loads((ROOT / manifest_path).read_text(encoding="utf-8"))
        doc_ids = {str(record["doc_id"]) for record in records}
        if doc_ids != {str(manifest["source_pdf"]["doc_id"])}:
            raise SystemExit(f"{jsonl_path} 的 doc_id 与 manifest 不一致")
        batches.append((records, manifest))

    if target_db in SITE_DATABASES and OPENGAUSS_SCHEMA == "safeqa" and not args.append:
        formal_leaf_ids(row for rows, _ in batches for row in rows)

    schema_sql = read_schema(args.schema if args.schema.is_absolute() else ROOT / args.schema)
    migration_sql = (args.migration if args.migration.is_absolute() else ROOT / args.migration).read_text(
        encoding="utf-8"
    )
    target = _ensure_database()
    with _connect(target, autocommit=True) as connection:
        for statement in _split_sql(schema_sql):
            connection.execute(statement)
        constraint_state = ensure_doc_locator_unique(
            connection,
            migration_sql=migration_sql,
            apply_migration=args.apply_composite_unique_migration,
        )
    with _connect(target, autocommit=False) as connection:
        before = int(connection.execute(f"SELECT count(*) FROM {OPENGAUSS_SCHEMA}.kb_leaf").fetchone()[0])
        if not args.append:
            connection.execute(f"TRUNCATE TABLE {OPENGAUSS_SCHEMA}.kb_leaf, {OPENGAUSS_SCHEMA}.kb_ingest_batch, {OPENGAUSS_SCHEMA}.kb_document")
            before = 0
        loaded = 0
        for records, manifest in batches:
            doc_id = str(manifest["source_pdf"]["doc_id"])
            existing = connection.execute(
                f"SELECT 1 FROM {OPENGAUSS_SCHEMA}.kb_document WHERE doc_id = %s",
                (doc_id,),
            ).fetchone()
            if existing is not None:
                raise SystemExit(f"评测库已有文档 {doc_id}，追加已停止")
            conflict = _existing_conflict(connection, doc_id, records)
            if conflict is not None:
                raise SystemExit(f"评测库已有叶子或定位 {conflict}，追加已停止")
            connection.execute(_document_sql(manifest).rstrip(";"))
            connection.execute(_batch_sql(records, manifest).rstrip(";"))
            for statement in _insert_sql(records):
                connection.execute(statement.rstrip(";"))
            loaded += len(records)
        actual = commit_and_count_leaves(connection)
    print(
        json.dumps(
            {
                "database": target,
                "before": before,
                "added": loaded,
                "loaded": actual,
                "expected": before + loaded,
                "unique_constraints": constraint_state["unique_constraints"],
                "migrated": constraint_state["migrated"],
            },
            ensure_ascii=False,
        )
    )
    if actual != before + loaded:
        raise SystemExit(f"loaded {actual} leaves, expected {before + loaded}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

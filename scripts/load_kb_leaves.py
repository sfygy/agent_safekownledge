"""Create the KingbaseES leaf tables and load the reviewed JSONL leaves.

The loaded columns are the design-document fields plus title_name. Review-only
columns are not written. Milvus is not populated by this script.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.leaf_schema import LEAF_FIELDS, validate_leaf_record
from app.storage_mapping import STRING_LIST_FIELDS


DEFAULT_JSONL = ROOT / "artifacts" / "phase2" / "leaves.jsonl"
DEFAULT_MANIFEST = ROOT / "artifacts" / "phase2" / "leaf_manifest.json"
DEFAULT_SCHEMA = ROOT / "sql" / "kb_leaf.sql"
CONTAINER = "kingbase"
KSQL = "/home/kingbase/install/kingbase/bin/ksql"
REMOTE_SQL = "/tmp/kb_leaf_load.sql"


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


def _build_sql(schema_sql: str, records: list[dict[str, object]], manifest: dict[str, object]) -> str:
    source = manifest["source_pdf"]
    if not isinstance(source, dict):
        raise SystemExit("manifest source_pdf is missing")
    doc_id = str(source["doc_id"])
    batch_id = f"batch-{doc_id}"
    columns = ", ".join(LEAF_FIELDS)
    inserts = [
        f"INSERT INTO kb.kb_leaf ({columns}) VALUES ({_leaf_values(record)});"
        for record in records
    ]
    document_sql = (
        "INSERT INTO kb.kb_document (doc_id, doc_name, level, valid, source_sha256, page_count) "
        f"VALUES ({_sql_literal(doc_id)}, {_sql_literal(source['doc_name'])}, "
        f"{_sql_literal(source['level'])}, {_sql_literal(source['valid'])}, "
        f"{_sql_literal(source['sha256'])}, {int(source['pages'])});"
    )
    batch_sql = (
        "INSERT INTO kb.kb_ingest_batch (batch_id, doc_id, leaf_count, source_file) "
        f"VALUES ({_sql_literal(batch_id)}, {_sql_literal(doc_id)}, {len(records)}, "
        f"{_sql_literal('artifacts/phase2/leaves.jsonl')});"
    )
    return "\n".join(
        [
            schema_sql.rstrip(),
            "BEGIN;",
            "TRUNCATE TABLE kb.kb_leaf, kb.kb_ingest_batch, kb.kb_document;",
            document_sql,
            batch_sql,
            *inserts,
            "COMMIT;",
            "",
        ]
    )


def _run(command: list[str]) -> None:
    completed = subprocess.run(command, check=False, text=True, capture_output=True)
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip()
        raise SystemExit(detail or f"command failed: {' '.join(command)}")
    if completed.stdout.strip():
        print(completed.stdout.strip())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jsonl", type=Path, default=DEFAULT_JSONL)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--schema", type=Path, default=DEFAULT_SCHEMA)
    args = parser.parse_args()
    jsonl_path = args.jsonl if args.jsonl.is_absolute() else ROOT / args.jsonl
    manifest_path = args.manifest if args.manifest.is_absolute() else ROOT / args.manifest
    schema_path = args.schema if args.schema.is_absolute() else ROOT / args.schema

    records = _read_jsonl(jsonl_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    sql_path = ROOT / "artifacts" / "phase2" / "kb_leaf_load.sql"
    sql_path.write_text(
        _build_sql(schema_path.read_text(encoding="utf-8"), records, manifest),
        encoding="utf-8",
    )

    _run(["docker", "cp", str(sql_path), f"{CONTAINER}:{REMOTE_SQL}"])
    _run(
        [
            "docker",
            "exec",
            CONTAINER,
            "bash",
            "-lc",
            f"export PGPASSWORD=\"$DB_PASSWORD\"; {KSQL} -U \"$DB_USER\" -d lng_kb -v ON_ERROR_STOP=1 -f {REMOTE_SQL}",
        ]
    )
    _run(
        [
            "docker",
            "exec",
            CONTAINER,
            "bash",
            "-lc",
            (
                "export PGPASSWORD=\"$DB_PASSWORD\"; "
                f"{KSQL} -U \"$DB_USER\" -d lng_kb -c "
                "\"SELECT count(*) AS leaf_count FROM kb.kb_leaf;\""
            ),
        ]
    )
    print(json.dumps({"database": "lng_kb", "table": "kb.kb_leaf", "loaded": len(records)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Create the clause_chunks collection and store one vector per leaf.

The collection keeps leaf_id and the embedding of text. The sentence is read
back from KingbaseES after a vector hit.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pymilvus import DataType, MilvusClient

from app.config import load_settings
from app.leaf_schema import validate_leaf_record
from app.storage_mapping import (
    MILVUS_COLLECTION,
    MILVUS_PRIMARY_KEY,
    MILVUS_VECTOR_DIMENSION,
    MILVUS_VECTOR_FIELD,
    MILVUS_VECTOR_SOURCE_FIELD,
)
from app.text_embedder import BgeTextEmbedder


DEFAULT_JSONL = ROOT / "artifacts" / "phase2" / "leaves.jsonl"
CONTAINER = "kingbase"
KSQL = "/home/kingbase/install/kingbase/bin/ksql"


def _read_leaves(path: Path) -> list[dict[str, object]]:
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


def _ensure_collection(client: MilvusClient) -> None:
    if client.has_collection(MILVUS_COLLECTION):
        client.drop_collection(MILVUS_COLLECTION)
    schema = client.create_schema(auto_id=False, enable_dynamic_field=False)
    schema.add_field(MILVUS_PRIMARY_KEY, DataType.VARCHAR, is_primary=True, max_length=64)
    schema.add_field(MILVUS_VECTOR_FIELD, DataType.FLOAT_VECTOR, dim=MILVUS_VECTOR_DIMENSION)
    index = client.prepare_index_params()
    index.add_index(field_name=MILVUS_VECTOR_FIELD, index_type="AUTOINDEX", metric_type="COSINE")
    client.create_collection(collection_name=MILVUS_COLLECTION, schema=schema, index_params=index)


def _kingbase_text(leaf_id: str) -> str:
    password = os.getenv("KINGBASE_PASSWORD", "").strip()
    if password:
        import psycopg

        with psycopg.connect(
            host=os.getenv("KINGBASE_HOST", "127.0.0.1"),
            port=int(os.getenv("KINGBASE_PORT", "54321")),
            user=os.getenv("KINGBASE_USER", "system"),
            password=password,
            dbname=os.getenv("KINGBASE_DB", "lng_kb"),
            connect_timeout=10,
        ) as connection:
            row = connection.execute(
                "SELECT text FROM kb.kb_leaf WHERE leaf_id = %s",
                (leaf_id,),
            ).fetchone()
        if row is None or row[0] is None:
            raise SystemExit(f"kingbase leaf text missing: {leaf_id}")
        return str(row[0])

    sql = f"SELECT text FROM kb.kb_leaf WHERE leaf_id = '{leaf_id}';"
    completed = subprocess.run(
        [
            "docker",
            "exec",
            CONTAINER,
            "bash",
            "-lc",
            f"export PGPASSWORD=\"$DB_PASSWORD\"; {KSQL} -U \"$DB_USER\" -d lng_kb -tA -c \"{sql}\"",
        ],
        check=False,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
    )
    if completed.returncode != 0:
        raise SystemExit((completed.stderr or completed.stdout).strip())
    return completed.stdout.strip()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jsonl", type=Path, default=DEFAULT_JSONL)
    args = parser.parse_args()
    jsonl_path = args.jsonl if args.jsonl.is_absolute() else ROOT / args.jsonl
    records = _read_leaves(jsonl_path)
    settings = load_settings(ROOT)
    embedder = BgeTextEmbedder(Path(settings.bge_model_path))
    vectors = embedder.encode([str(record[MILVUS_VECTOR_SOURCE_FIELD]) for record in records])
    if any(len(vector) != MILVUS_VECTOR_DIMENSION for vector in vectors):
        raise SystemExit("embedding dimension does not match the Milvus schema")

    client = MilvusClient(uri=settings.milvus_uri, token=settings.milvus_token or None)
    _ensure_collection(client)
    client.insert(
        MILVUS_COLLECTION,
        [
            {MILVUS_PRIMARY_KEY: record["leaf_id"], MILVUS_VECTOR_FIELD: vector}
            for record, vector in zip(records, vectors)
        ],
    )
    client.flush(MILVUS_COLLECTION)
    stats = client.get_collection_stats(MILVUS_COLLECTION)
    sample = records[0]
    hits = client.search(
        collection_name=MILVUS_COLLECTION,
        data=[vectors[0]],
        limit=1,
        output_fields=[MILVUS_PRIMARY_KEY],
    )
    hit_id = hits[0][0]["entity"][MILVUS_PRIMARY_KEY]
    source_text = _kingbase_text(hit_id)
    matched = hit_id == sample["leaf_id"] and source_text == sample["text"]
    print(
        json.dumps(
            {
                "collection": MILVUS_COLLECTION,
                "entity_count": stats.get("row_count", stats),
                "sample_leaf_id": hit_id,
                "kingbase_text_matches": matched,
            },
            ensure_ascii=False,
        )
    )
    if not matched:
        raise SystemExit("vector hit did not match the KingbaseES leaf text")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

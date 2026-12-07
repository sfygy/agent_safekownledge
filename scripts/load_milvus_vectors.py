"""Create the clause_chunks collection and store one vector per leaf.

The collection keeps leaf_id and the embedding of text. The sentence is read
back from KingbaseES after a vector hit.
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

from pymilvus import DataType, MilvusClient

from app.config import load_settings
from app.leaf_schema import validate_leaf_record
from app.storage_mapping import (
    MILVUS_PRIMARY_KEY,
    MILVUS_VECTOR_DIMENSION,
    MILVUS_VECTOR_FIELD,
    MILVUS_VECTOR_SOURCE_FIELD,
)
from app.text_embedder import BgeTextEmbedder
from scripts.load_guards import guard_milvus_load, kingbase_database_name


DEFAULT_JSONL = ROOT / "artifacts" / "phase2" / "leaves.jsonl"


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


def _ensure_collection(client: MilvusClient, collection_name: str, *, append: bool) -> int:
    if client.has_collection(collection_name):
        if append:
            stats = client.get_collection_stats(collection_name)
            return int(stats.get("row_count", 0))
        client.drop_collection(collection_name)
    elif append:
        raise SystemExit(f"Milvus 集合不存在，不能追加: {collection_name}")
    schema = client.create_schema(auto_id=False, enable_dynamic_field=False)
    schema.add_field(MILVUS_PRIMARY_KEY, DataType.VARCHAR, is_primary=True, max_length=64)
    schema.add_field(MILVUS_VECTOR_FIELD, DataType.FLOAT_VECTOR, dim=MILVUS_VECTOR_DIMENSION)
    index = client.prepare_index_params()
    index.add_index(field_name=MILVUS_VECTOR_FIELD, index_type="AUTOINDEX", metric_type="COSINE")
    client.create_collection(collection_name=collection_name, schema=schema, index_params=index)
    return 0


def _kingbase_text(leaf_id: str) -> str:
    import psycopg

    with psycopg.connect(
        host=os.getenv("KINGBASE_HOST", "127.0.0.1"),
        port=int(os.getenv("KINGBASE_PORT", "54321")),
        user=os.getenv("KINGBASE_USER", "system"),
        password=os.environ["KINGBASE_PASSWORD"],
        dbname=kingbase_database_name(),
        connect_timeout=10,
    ) as connection:
        row = connection.execute(
            "SELECT text FROM kb.kb_leaf WHERE leaf_id = %s",
            (leaf_id,),
        ).fetchone()
    if row is None or row[0] is None:
        raise SystemExit(f"kingbase leaf text missing: {leaf_id}")
    return str(row[0])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jsonl", type=Path, default=DEFAULT_JSONL)
    parser.add_argument(
        "--allow-baseline",
        action="store_true",
        help="显式允许写入生产 Milvus Collection clause_chunks",
    )
    parser.add_argument(
        "--append",
        action="store_true",
        help="保留已有向量，只插入本次 JSONL",
    )
    args = parser.parse_args()
    collection = guard_milvus_load(allow_baseline=args.allow_baseline)
    jsonl_path = args.jsonl if args.jsonl.is_absolute() else ROOT / args.jsonl
    records = _read_leaves(jsonl_path)
    settings = load_settings(ROOT)
    embedder = BgeTextEmbedder(Path(settings.bge_model_path))
    vectors = embedder.encode([str(record[MILVUS_VECTOR_SOURCE_FIELD]) for record in records])
    if any(len(vector) != MILVUS_VECTOR_DIMENSION for vector in vectors):
        raise SystemExit("embedding dimension does not match the Milvus schema")

    client = MilvusClient(uri=settings.milvus_uri, token=settings.milvus_token or None)
    before = _ensure_collection(client, collection, append=args.append)
    if args.append:
        leaf_ids = [str(record["leaf_id"]) for record in records]
        quoted = ", ".join(json.dumps(leaf_id) for leaf_id in leaf_ids)
        existing = client.query(
            collection_name=collection,
            filter=f"{MILVUS_PRIMARY_KEY} in [{quoted}]",
            output_fields=[MILVUS_PRIMARY_KEY],
            limit=len(leaf_ids),
        )
        if existing:
            raise SystemExit(f"Milvus 已有叶子 {existing[0].get(MILVUS_PRIMARY_KEY)}，追加已停止")
    client.insert(
        collection,
        [
            {MILVUS_PRIMARY_KEY: record["leaf_id"], MILVUS_VECTOR_FIELD: vector}
            for record, vector in zip(records, vectors)
        ],
    )
    client.flush(collection)
    stats = client.get_collection_stats(collection)
    sample = records[0]
    hits = client.search(
        collection_name=collection,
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
                "collection": collection,
                "before": before,
                "added": len(records),
                "entity_count": stats.get("row_count", stats),
                "device": str(embedder.device),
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

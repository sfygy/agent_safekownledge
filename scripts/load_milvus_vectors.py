"""Create the clause_chunks collection and store one vector per leaf.

The collection keeps leaf_id and the embedding of text. The sentence is read
back from KingbaseES after a vector hit.

``--embedding-text context`` encodes ``doc_name + title_name + locator + text``
instead of the bare ``text``. Only the embedding input changes: Milvus still
stores leaf_id and the vector only, and the cited sentence is still re-read from
KingbaseES.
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
EMBEDDING_TEXT_MODES = ("text", "context")
CONTEXT_FIELDS = ("doc_name", "title_name", "locator", MILVUS_VECTOR_SOURCE_FIELD)
CONTEXT_SEPARATOR = "\n"


def build_embedding_text(record: dict[str, object], mode: str = "text") -> str:
    """Return the string that is encoded into the leaf vector.

    ``text`` is the historical input. ``context`` prefixes the document name,
    the title path and the locator so a short clause keeps its document and
    article context in the vector.
    """

    if mode == "text":
        return str(record[MILVUS_VECTOR_SOURCE_FIELD])
    if mode == "context":
        parts = [str(record.get(field) or "").strip() for field in CONTEXT_FIELDS]
        return CONTEXT_SEPARATOR.join(part for part in parts if part)
    raise ValueError(f"unsupported embedding text mode: {mode!r}")


def vector_dimension_errors(vectors: list[list[float]]) -> list[int]:
    """Indexes of vectors whose length differs from the Milvus schema."""

    return [index for index, vector in enumerate(vectors) if len(vector) != MILVUS_VECTOR_DIMENSION]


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
    parser.add_argument(
        "--embedding-text",
        choices=EMBEDDING_TEXT_MODES,
        default="text",
        help="text=只编码正文（默认）；context=编码 doc_name + title_name + locator + text",
    )
    args = parser.parse_args()
    collection = guard_milvus_load(allow_baseline=args.allow_baseline)
    jsonl_path = args.jsonl if args.jsonl.is_absolute() else ROOT / args.jsonl
    records = _read_leaves(jsonl_path)
    settings = load_settings(ROOT)
    embedder = BgeTextEmbedder(Path(settings.bge_model_path))
    vectors = embedder.encode([build_embedding_text(record, args.embedding_text) for record in records])
    dimension_errors = vector_dimension_errors(vectors)
    if dimension_errors:
        raise SystemExit(
            f"embedding dimension does not match the Milvus schema: {dimension_errors[:5]}"
        )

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
                "embedding_text": args.embedding_text,
                "vector_dimension": len(vectors[0]) if vectors else 0,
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

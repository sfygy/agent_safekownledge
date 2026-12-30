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
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pymilvus import DataType, MilvusClient

from app.db_schema import OPENGAUSS_SCHEMA
from app.config import load_settings
from app.leaf_schema import validate_leaf_record
from app.storage_mapping import (
    MILVUS_PRIMARY_KEY,
    MILVUS_VECTOR_DIMENSION,
    MILVUS_VECTOR_FIELD,
    MILVUS_VECTOR_SOURCE_FIELD,
)
from app.text_embedder import BgeTextEmbedder
from scripts.v4_vectors import audit_tokens, read_v4_leaves, verify_leaf_ids
from scripts.load_guards import (
    PRODUCTION_MILVUS_COLLECTION, SITE_DATABASES, formal_leaf_ids, guard_milvus_load, kingbase_database_name,
)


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


def _verify_production_ids(expected: set[str]) -> None:
    from app.db_connection import connect_kingbase

    database = kingbase_database_name()
    if database not in SITE_DATABASES or OPENGAUSS_SCHEMA != "safeqa":
        raise SystemExit("生产集合 clause_chunks 必须核对 agents 的 safeqa")
    with connect_kingbase(dbname=database, row_factory=None) as connection:
        rows = connection.execute(f"SELECT leaf_id FROM {OPENGAUSS_SCHEMA}.kb_leaf").fetchall()
    actual = {row[0] for row in rows}
    if len(rows) != len(expected) or actual != expected:
        raise SystemExit(
            f"safeqa.kb_leaf 与 JSONL 不一致：数据库 {len(rows)} 条，"
            f"缺少 {len(expected - actual)} 条，多出 {len(actual - expected)} 条"
        )


def _create_collection(client: MilvusClient, collection_name: str) -> None:
    schema = client.create_schema(auto_id=False, enable_dynamic_field=False)
    schema.add_field(MILVUS_PRIMARY_KEY, DataType.VARCHAR, is_primary=True, max_length=64)
    schema.add_field(MILVUS_VECTOR_FIELD, DataType.FLOAT_VECTOR, dim=MILVUS_VECTOR_DIMENSION)
    index = client.prepare_index_params()
    index.add_index(field_name=MILVUS_VECTOR_FIELD, index_type="AUTOINDEX", metric_type="COSINE")
    client.create_collection(collection_name=collection_name, schema=schema, index_params=index)


def _kingbase_text(leaf_id: str) -> str:
    from app.db_connection import connect_kingbase

    with connect_kingbase(dbname=kingbase_database_name(), row_factory=None) as connection:
        row = connection.execute(
            f"SELECT text FROM {OPENGAUSS_SCHEMA}.kb_leaf WHERE leaf_id = %s",
            (leaf_id,),
        ).fetchone()
    if row is None or row[0] is None:
        raise SystemExit(f"kingbase leaf text missing: {leaf_id}")
    return str(row[0])


def _write_and_verify(client, collection, records, vectors, expected_count: int) -> tuple[int, str]:
    client.insert(
        collection,
        [
            {MILVUS_PRIMARY_KEY: record["leaf_id"], MILVUS_VECTOR_FIELD: vector}
            for record, vector in zip(records, vectors)
        ],
    )
    if hasattr(client, "flush"):
        client.flush(collection)
    verify_leaf_ids(client, collection)
    stats = client.get_collection_stats(collection)
    count = int(stats["row_count"])
    if count != expected_count:
        raise SystemExit(f"Milvus {collection} 行数 {count}，预期 {expected_count}")
    sample = records[0]
    hits = client.search(
        collection_name=collection,
        data=[vectors[0]],
        limit=1,
        output_fields=[MILVUS_PRIMARY_KEY],
    )
    hit_id = hits[0][0]["entity"][MILVUS_PRIMARY_KEY]
    source_text = _kingbase_text(hit_id)
    if collection.startswith("clause_chunks_v4") and hit_id != sample["leaf_id"]:
        # Identical passages at distinct locations can tie at rank one.
        matching = next((r for r in records if r["leaf_id"] == hit_id), None)
        if matching and matching["text"] == sample["text"]:
            sample = matching
    if hit_id != sample["leaf_id"] or source_text != sample["text"]:
        raise SystemExit("vector hit did not match the openGauss leaf text")
    return count, hit_id


def _rebuild(client: MilvusClient, collection: str, records, vectors) -> tuple[int, str]:
    staging = f"{collection}_staging"
    has_live = client.has_collection(collection)
    has_staging = client.has_collection(staging)
    recovery = f"rename_collection('{staging}', '{collection}')"
    if not has_live and has_staging:
        raise SystemExit(
            f"目标集合 {collection} 不存在，但临时集合 {staging} 仍存在，已中止清理以防数据丢失；"
            f"请先核对 {staging} 行数后再手动执行 {recovery} 或人工清理。"
        )
    if has_live and has_staging:
        client.drop_collection(staging)
    try:
        _create_collection(client, staging)
        result = _write_and_verify(client, staging, records, vectors, len(records))
    except (Exception, SystemExit):
        try:
            if client.has_collection(staging):
                client.drop_collection(staging)
        except Exception:
            print(f"请检查未清理的临时集合 {staging}", file=sys.stderr)
        raise

    # Preserve the verified staging collection if the final rename fails.
    rename = client.rename_collection
    replacing = client.has_collection(collection)
    if replacing:
        client.drop_collection(collection)
    try:
        rename(old_name=staging, new_name=collection)
    except Exception as exc:
        status = f"已删除旧集合 {collection}" if replacing else f"目标集合 {collection} 原本不存在"
        raise SystemExit(
            f"{status}，但将 {staging}（已写入并核验 {result[0]} 条）重命名为 {collection} 失败: {exc}；"
            f"请先核对 {staging} 数据后手动执行 {recovery}，切勿直接重跑删集合。"
        ) from exc
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jsonl", type=Path, default=None)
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
    settings = load_settings(ROOT)
    collection = guard_milvus_load(allow_baseline=args.allow_baseline)
    v4 = OPENGAUSS_SCHEMA == "safeqa_v4" or collection == "clause_chunks_v4"
    if v4:
        if args.jsonl or args.append:
            raise SystemExit("v4 rebuilds from the complete safeqa_v4 leaf pool")
        records = read_v4_leaves(collection)
    else:
        records = _read_leaves(ROOT / (args.jsonl or DEFAULT_JSONL))
    if not records:
        raise SystemExit("没有可导入的叶子")
    expected = formal_leaf_ids(records) if collection == PRODUCTION_MILVUS_COLLECTION else None
    embedder = BgeTextEmbedder(Path(settings.bge_model_path))
    texts = [build_embedding_text(record, args.embedding_text) for record in records]
    if v4:
        audit_tokens(embedder.tokenizer, records, texts)
    vectors = embedder.encode(texts)
    if len(vectors) != len(records):
        raise SystemExit("向量数量与叶子数量不一致")
    dimension_errors = vector_dimension_errors(vectors)
    if dimension_errors:
        raise SystemExit(
            f"embedding dimension does not match the Milvus schema: {dimension_errors[:5]}"
        )

    if expected is not None:
        _verify_production_ids(expected)
    client = MilvusClient(uri=settings.milvus_uri, token=settings.milvus_token or None)
    before = 0
    if args.append:
        if not client.has_collection(collection):
            raise SystemExit(f"Milvus 集合不存在，不能追加: {collection}")
        before = int(client.get_collection_stats(collection)["row_count"])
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
        count, hit_id = _write_and_verify(client, collection, records, vectors, before + len(records))
    else:
        count, hit_id = _rebuild(client, collection, records, vectors)
        verify_leaf_ids(client, collection)
    print(
        json.dumps(
            {
                "collection": collection,
                "before": before,
                "added": len(records),
                "entity_count": count,
                "device": str(embedder.device),
                "embedding_text": args.embedding_text,
                "vector_dimension": len(vectors[0]) if vectors else 0,
                "sample_leaf_id": hit_id,
                "kingbase_text_matches": True,
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

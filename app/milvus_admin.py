"""Read-only views of Milvus collections.

These responses identify vectors and their primary keys. They do not turn a
vector hit into cited clause text. The sentence stays in KingbaseES.
"""

from __future__ import annotations

from typing import Any

from pymilvus import DataType

from app.storage_mapping import MILVUS_COLLECTION, MILVUS_PRIMARY_KEY


_VECTOR_PREVIEW = 8


def _client(client: Any) -> Any:
    if client is not None:
        return client
    from app.retrieval import _milvus

    return _milvus()


def _type_name(type_code: Any) -> str:
    try:
        return DataType(type_code).name
    except Exception:
        return str(type_code)


def _field(field: dict[str, Any]) -> dict[str, Any]:
    params = field.get("params") or {}
    item: dict[str, Any] = {
        "name": field.get("name"),
        "type": _type_name(field.get("type")),
        "primary": bool(field.get("is_primary")),
    }
    if "dim" in params:
        item["dimension"] = int(params["dim"])
    if "max_length" in params:
        item["max_length"] = int(params["max_length"])
    return item


def list_collections(client: Any = None) -> dict[str, Any]:
    """List collection names, row counts, and field definitions."""

    milvus = _client(client)
    collections = []
    for name in milvus.list_collections():
        description = milvus.describe_collection(name)
        stats = milvus.get_collection_stats(name)
        collections.append(
            {
                "name": name,
                "row_count": int(stats.get("row_count") or 0),
                "fields": [_field(field) for field in description.get("fields") or []],
            }
        )
    return {"collections": collections}


def _known(milvus: Any, name: str) -> bool:
    return name in set(milvus.list_collections())


def _sample_filter(description: dict[str, Any]) -> str:
    for field in description.get("fields") or []:
        rendered = _field(field)
        if rendered["type"] == "FLOAT_VECTOR":
            continue
        name = str(rendered["name"])
        if rendered["type"] == "VARCHAR":
            return f'{name} != ""'
        if rendered["type"].startswith("INT"):
            return f"{name} >= 0"
    return ""


def _is_vector(value: Any) -> bool:
    if not isinstance(value, (list, tuple)) or len(value) < 16:
        return False
    return all(isinstance(number, (int, float)) for number in value[:_VECTOR_PREVIEW])


def _public_row(row: dict[str, Any]) -> dict[str, Any]:
    item: dict[str, Any] = {}
    for key, value in row.items():
        if _is_vector(value):
            numbers = [float(number) for number in value]
            item["vector_dimension"] = len(numbers)
            item["vector_preview"] = [round(number, 6) for number in numbers[:_VECTOR_PREVIEW]]
            continue
        item[key] = value
    return item


def sample_collection(name: str, limit: int = 5, client: Any = None) -> dict[str, Any] | None:
    """Return a few primary keys and a short vector preview."""

    milvus = _client(client)
    if not _known(milvus, name):
        return None
    description = milvus.describe_collection(name)
    rows = milvus.query(
        collection_name=name,
        filter=_sample_filter(description),
        limit=limit,
    )
    return {"collection": name, "samples": [_public_row(row) for row in rows]}


def search_collection(
    name: str,
    query: str,
    limit: int = 5,
    client: Any = None,
    encode: Any = None,
) -> dict[str, Any] | None:
    """Recall primary keys by the query vector. Scores are not quotations."""

    milvus = _client(client)
    if not _known(milvus, name):
        return None
    if encode is None:
        from app.retrieval import _embedder

        encode = _embedder().encode
    from app.retrieval import _milvus_search_timeout_seconds

    vector = encode([query.strip()])[0]
    hits = milvus.search(
        collection_name=name,
        data=[vector],
        limit=limit,
        output_fields=[MILVUS_PRIMARY_KEY],
        timeout=_milvus_search_timeout_seconds(),
    )
    ranked = []
    for hit in hits[0]:
        entity = hit.get("entity") or {}
        primary = entity.get(MILVUS_PRIMARY_KEY) or hit.get("id")
        if not primary:
            continue
        ranked.append({"leaf_id": str(primary), "score": float(hit.get("distance", 0.0))})
    return {"collection": name, "query": query.strip(), "hits": ranked}


def default_collection() -> str:
    return MILVUS_COLLECTION

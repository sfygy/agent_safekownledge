"""Vector input text construction for the Milvus loader (no Milvus, no model)."""

from __future__ import annotations

import sys
from unittest.mock import MagicMock, call

import pytest

pytest.importorskip("pymilvus")
pytest.importorskip("torch")
pytest.importorskip("transformers")

from app.storage_mapping import MILVUS_VECTOR_DIMENSION, MILVUS_VECTOR_SOURCE_FIELD  # noqa: E402
from scripts.load_milvus_vectors import (  # noqa: E402
    CONTEXT_FIELDS,
    EMBEDDING_TEXT_MODES,
    build_embedding_text,
    vector_dimension_errors,
)

RECORD = {
    "leaf_id": "kb-safety-2026-0123456789ab",
    "doc_name": "示例规范",
    "title_name": "第一章 总则",
    "locator": "示例规范·第一条",
    "text": "正文甲",
}


def test_default_mode_encodes_text_only() -> None:
    assert build_embedding_text(RECORD) == "正文甲"
    assert build_embedding_text(RECORD, "text") == RECORD[MILVUS_VECTOR_SOURCE_FIELD]


def test_context_mode_prefixes_document_title_and_locator() -> None:
    assert build_embedding_text(RECORD, "context") == "示例规范\n第一章 总则\n示例规范·第一条\n正文甲"
    assert CONTEXT_FIELDS == ("doc_name", "title_name", "locator", "text")


def test_context_mode_skips_blank_parts() -> None:
    record = dict(RECORD, title_name="")
    assert build_embedding_text(record, "context") == "示例规范\n示例规范·第一条\n正文甲"


def test_unknown_mode_is_rejected() -> None:
    with pytest.raises(ValueError):
        build_embedding_text(RECORD, "title_only")
    assert EMBEDDING_TEXT_MODES == ("text", "context")


def test_dimension_check_flags_wrong_lengths() -> None:
    good = [0.0] * MILVUS_VECTOR_DIMENSION
    assert MILVUS_VECTOR_DIMENSION == 1024
    assert vector_dimension_errors([good, good]) == []
    assert vector_dimension_errors([good, [0.0] * 768, []]) == [1, 2]

@pytest.fixture
def production(monkeypatch, tmp_path):
    from app import db_connection
    from scripts import load_milvus_vectors as loader

    monkeypatch.setattr(loader, "ROOT", tmp_path)
    monkeypatch.setattr(loader, "OPENGAUSS_SCHEMA", "safeqa")
    monkeypatch.setenv("OPENGAUSS_DB", "agents")
    monkeypatch.setenv("OPENGAUSS_PASSWORD", "offline")
    monkeypatch.delenv("MILVUS_COLLECTION", raising=False)
    monkeypatch.delenv("MILVUS_URI", raising=False)
    (tmp_path / ".env").write_text("MILVUS_COLLECTION=clause_chunks\nMILVUS_URI=http://offline\n")
    monkeypatch.setattr(sys, "argv", ["load", "--allow-baseline"])
    records = [
        dict(RECORD, leaf_id=f"kb-safety-2026-{i:012x}", doc_id=f"doc-{i % 10}")
        for i in range(903)
    ]
    rows = [(record["leaf_id"],) for record in records]
    monkeypatch.setattr(loader, "_read_leaves", lambda path: records)

    def connection(**kwargs):
        db = MagicMock()
        cursor = db.__enter__.return_value.execute.return_value
        cursor.fetchall.return_value = rows if "row_factory" in kwargs else [{"leaf_id": key} for key, in rows]
        cursor.fetchone.return_value = {"regclass": 1}
        return db

    monkeypatch.setattr(db_connection, "connect_kingbase", connection)
    embedder = MagicMock()
    embedder.return_value.encode.return_value = [[0.0] * MILVUS_VECTOR_DIMENSION] * len(records)
    monkeypatch.setattr(loader, "BgeTextEmbedder", embedder)
    client = MagicMock()
    client.search.return_value = [[{"entity": records[0]}]]
    client.query_iterator.side_effect = lambda **kwargs: MagicMock(next=MagicMock(side_effect=[records, []]))
    client.get_collection_stats.return_value = {"row_count": len(records)}
    monkeypatch.setattr(loader, "MilvusClient", MagicMock(return_value=client))
    monkeypatch.setattr(loader, "_kingbase_text", lambda leaf_id: RECORD["text"])
    return loader, records, rows, client


@pytest.mark.parametrize("fault", ["baseline", "duplicate", "documents", "missing", "extra", "swap"])
def test_invalid_production_input_never_drops_collection(production, fault):
    loader, records, rows, client = production
    if fault == "baseline":
        del records[105:]
    elif fault == "duplicate":
        records[-1]["leaf_id"] = records[0]["leaf_id"]
    elif fault == "documents":
        for record in records:
            record["doc_id"] = "single"
    elif fault == "missing":
        rows.pop()
    elif fault == "extra":
        rows.append(("extra",))
    else:
        rows[-1] = ("different",)
    with pytest.raises(SystemExit, match="903|不一致"):
        loader.main()
    client.drop_collection.assert_not_called()
    client.insert.assert_not_called()


def test_matching_production_ids_allow_rebuild(production):
    loader, records, rows, client = production
    rows.reverse()
    assert loader.main() == 0
    assert loader.MilvusClient.call_args.kwargs["uri"] == "http://offline"
    staging = "clause_chunks_staging"
    assert client.create_collection.call_args.kwargs["collection_name"] == staging
    assert client.insert.call_args.args[0] == staging
    client.flush.assert_called_once_with(staging)
    client.get_collection_stats.assert_called_once_with(staging)
    assert client.search.call_args.kwargs["collection_name"] == staging
    assert [name for name, _, _ in client.method_calls] == [
        "has_collection", "has_collection", "drop_collection", "create_schema", "prepare_index_params",
        "create_collection", "insert", "flush", "query_iterator", "get_collection_stats", "search",
        "has_collection", "drop_collection", "rename_collection", "query_iterator",
    ]
    assert client.drop_collection.call_args_list == [call(staging), call("clause_chunks")]
    client.rename_collection.assert_called_once_with(old_name=staging, new_name="clause_chunks")
    assert len(client.insert.call_args.args[1]) == 903


@pytest.mark.parametrize("operation", ["create_collection", "insert", "flush", "get_collection_stats", "search"])
def test_staging_failure_preserves_original(production, operation):
    loader, _, _, client = production
    getattr(client, operation).side_effect = RuntimeError(operation)
    with pytest.raises(RuntimeError, match=operation):
        loader.main()
    assert client.drop_collection.call_args_list == [call("clause_chunks_staging")] * 2
    client.rename_collection.assert_not_called()


@pytest.mark.parametrize("fault", ["count", "sample"])
def test_failed_verification_cannot_publish(production, fault):
    loader, records, _, client = production
    if fault == "count":
        client.get_collection_stats.return_value = {"row_count": 902}
    else:
        client.search.return_value = [[{"entity": records[1]}]]
    with pytest.raises(SystemExit):
        loader.main()
    assert call("clause_chunks") not in client.drop_collection.call_args_list
    client.rename_collection.assert_not_called()


def test_failed_rename_then_retry_preserves_only_verified_collection(production):
    loader, records, _, client = production
    live = "clause_chunks"
    staging = "clause_chunks_staging"
    recovery = f"rename_collection('{staging}', '{live}')"
    collections = {live: []}

    def create(collection_name, **kwargs):
        assert collection_name not in collections
        collections[collection_name] = []

    def insert(name, rows):
        collections[name].extend(rows)

    client.has_collection.side_effect = collections.__contains__
    client.drop_collection.side_effect = collections.pop
    client.create_collection.side_effect = create
    client.insert.side_effect = insert
    client.get_collection_stats.side_effect = lambda name: {"row_count": len(collections[name])}
    client.rename_collection.side_effect = RuntimeError("rename unavailable")

    with pytest.raises(SystemExit) as first:
        loader.main()
    assert "已删除旧集合 clause_chunks" in str(first.value)
    assert "已写入并核验 903 条" in str(first.value)
    assert "rename unavailable" in str(first.value)
    assert recovery in str(first.value)
    client.drop_collection.assert_called_once_with(live)
    assert set(collections) == {staging}
    saved = collections[staging]
    assert [row["leaf_id"] for row in saved] == [record["leaf_id"] for record in records]

    client.reset_mock()
    with pytest.raises(SystemExit) as retry:
        loader.main()
    assert "目标集合 clause_chunks 不存在" in str(retry.value)
    assert "已中止清理以防数据丢失" in str(retry.value)
    assert recovery in str(retry.value)
    assert client.method_calls == [call.has_collection(live), call.has_collection(staging)]
    client.drop_collection.assert_not_called()
    assert set(collections) == {staging}
    assert collections[staging] is saved
    assert len(saved) == 903


def test_append_does_not_replace_collection(production, monkeypatch):
    loader, _, _, client = production
    monkeypatch.setenv("MILVUS_COLLECTION", "clause_chunks_eval")
    monkeypatch.setattr(sys, "argv", ["load", "--append"])
    client.query.return_value = []
    client.get_collection_stats.side_effect = [{"row_count": 2}, {"row_count": 905}]
    assert loader.main() == 0
    assert client.insert.call_args.args[0] == "clause_chunks_eval"
    client.drop_collection.assert_not_called()
    client.rename_collection.assert_not_called()


@pytest.mark.parametrize("source", ["kb_leaf", "kb_leaf_zh_doc", "kb_leaf_bm25_stat", "vectors"])
@pytest.mark.parametrize("change", ["missing", "extra"])
def test_leaf_id_mismatch(monkeypatch, source, change):
    from scripts.v4_vectors import verify_leaf_ids

    def rows(table):
        ids = ["a", "b"]
        if source == table:
            ids = ["a"] if change == "missing" else ["a", "b", "c"]
        return [{"leaf_id": key} for key in ids]

    db = MagicMock()
    monkeypatch.setattr("app.db_connection.connect_kingbase", lambda **kwargs: db)
    monkeypatch.setattr("app.keyword_modes.index_audit.table_exists", lambda *_: True)
    db.__enter__.return_value.execute.side_effect = lambda sql: MagicMock(
        fetchall=MagicMock(return_value=rows(sql.split(".")[-1]))
    )
    client = MagicMock()
    iterator = client.query_iterator.return_value
    iterator.next.side_effect = [rows("vectors"), []]
    with pytest.raises(SystemExit, match="leaf_id mismatch.*missing=.*extra=") as error:
        verify_leaf_ids(client, "vectors")
    assert source in str(error.value)
    iterator.close.assert_called_once()


def test_absent_indexes_and_multiple_batches(production, monkeypatch, capsys):
    from scripts.v4_vectors import verify_leaf_ids

    _, records, _, client = production
    monkeypatch.setattr("app.keyword_modes.index_audit.table_exists", lambda *_: False)
    client.query_iterator.side_effect = None
    client.query_iterator.return_value.next.side_effect = [records[:500], records[500:], []]
    assert verify_leaf_ids(client, "vectors") == {"vectors": 903}
    assert capsys.readouterr().err.count("skip absent table") == 2


def test_stale_staging_ids_block_publish(production):
    loader, records, _, client = production
    client.query_iterator.side_effect = None
    swapped = records[:-1] + [dict(records[-1], leaf_id="stale")]
    client.query_iterator.return_value.next.side_effect = [swapped, []]
    with pytest.raises(SystemExit, match="missing=1 .*extra=1 .*stale"):
        loader.main()
    client.rename_collection.assert_not_called()
    assert call("clause_chunks") not in client.drop_collection.call_args_list

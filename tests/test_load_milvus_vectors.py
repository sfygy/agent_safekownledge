"""Vector input text construction for the Milvus loader (no Milvus, no model)."""

from __future__ import annotations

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

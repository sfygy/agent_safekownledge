"""Leaf record assembly and the whole-document split entry point."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from app.leaf_schema import LEAF_FIELDS
from app.leaf_splitter.classifier import (
    _classify_leaf_type,
    _extract_limit,
    _infer_obligation,
    _ordered_terms,
    _question_types,
    _stable_leaf_id,
    _title_name,
)
from app.leaf_splitter.domain_data import (
    AREA_TERMS,
    DOC_LEVEL,
    DOC_NAME,
    DOC_VALID,
    EQUIPMENT_TERMS,
    HAZARD_TERMS,
    KEYWORD_TERMS,
    POST_TERMS,
    WORK_TYPES,
)
from app.leaf_splitter.attachments import _parse_attachment_one, _parse_attachment_two
from app.leaf_splitter.pdf_reader import _normalize_text, extract_source_lines, sha256
from app.leaf_splitter.section_parser import RawLeaf, _parse_articles, _split_article


def build_leaf(raw_leaf: RawLeaf, doc_id: str) -> dict[str, Any]:
    text = _normalize_text(raw_leaf.text)
    limit = _extract_limit(raw_leaf)
    leaf_type = _classify_leaf_type(raw_leaf, limit)
    keywords = _ordered_terms(text, KEYWORD_TERMS)
    if limit and limit["limit_name"] not in keywords:
        keywords.append(limit["limit_name"])
    return {
        "leaf_id": _stable_leaf_id(doc_id, raw_leaf.locator),
        "doc_id": doc_id,
        "doc_name": DOC_NAME,
        "title_name": _title_name(raw_leaf.locator),
        "locator": raw_leaf.locator,
        "leaf_type": leaf_type,
        "question_types": _question_types(leaf_type, text),
        "text": text,
        "keywords": keywords,
        "obligation": _infer_obligation(text),
        "limit_name": limit["limit_name"] if limit else None,
        "limit_value": limit["limit_value"] if limit else None,
        "limit_unit": limit["limit_unit"] if limit else None,
        "limit_condition": limit["limit_condition"] if limit else None,
        "work_type": _ordered_terms(text, WORK_TYPES),
        "post": _ordered_terms(text, POST_TERMS),
        "equipment_type": _ordered_terms(text, EQUIPMENT_TERMS),
        "area": _ordered_terms(text, AREA_TERMS),
        "hazard": _ordered_terms(text, HAZARD_TERMS),
        # The supplied repository has no approved safety-topic dictionary.
        # Leave this field empty until that dictionary is provided.
        "safety_topic": [],
        "level": DOC_LEVEL,
        "valid": DOC_VALID,
        "ontology_refs": [],
    }


def split_pdf(pdf_path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Split the source PDF and return leaves, review rows, and a manifest."""

    source_lines = extract_source_lines(pdf_path)
    articles = _parse_articles(source_lines)
    raw_leaves: list[RawLeaf] = []
    for article in articles:
        raw_leaves.extend(_split_article(article))
    raw_leaves.extend(_parse_attachment_one(source_lines))
    raw_leaves.extend(_parse_attachment_two(source_lines))

    digest = sha256(pdf_path)
    doc_id = f"doc-{digest[:16]}"
    leaves = [build_leaf(raw_leaf, doc_id) for raw_leaf in raw_leaves]
    review_rows = [
        {
            "leaf_id": leaf["leaf_id"],
            "title_name": leaf["title_name"],
            "locator": leaf["locator"],
            "page_start": raw_leaf.page_start,
            "page_end": raw_leaf.page_end,
            "split_rule": raw_leaf.split_rule,
            "leaf_type": leaf["leaf_type"],
            "question_types": leaf["question_types"],
            "limit_complete": all(
                leaf[field] not in (None, "")
                for field in ("limit_name", "limit_value", "limit_unit", "limit_condition")
            ),
            "safety_topic_status": "待安全主题字典确认",
            "ontology_status": "未提供本体对象映射，保持空数组",
        }
        for raw_leaf, leaf in zip(raw_leaves, leaves)
    ]
    manifest = {
        "phase": "phase2",
        "source_pdf": {
            "path": str(pdf_path),
            "sha256": digest,
            "doc_id": doc_id,
            "doc_name": DOC_NAME,
            "level": DOC_LEVEL,
            "valid": DOC_VALID,
            "pages": len({line.page for line in source_lines}),
        },
        "split_rules": {
            "article": "管理细则按条款切分",
            "subclause": "（一）等子条款独立成叶子，并保留条款标题上下文",
            "nested_number": "子条款下的 1.、2. 等编号继续独立成叶子",
            "attachment1_matrix": "附件1按区域级别和密封点位置级别的矩阵单元切分",
            "attachment2_method": "附件2按泄漏检测方法切分",
        },
        "counts": {
            "article_count": len(articles),
            "body_leaf_count": sum(1 for raw in raw_leaves if raw.split_rule in {"article", "subclause", "nested_number"}),
            "attachment1_leaf_count": sum(1 for raw in raw_leaves if raw.split_rule == "attachment1_matrix"),
            "attachment2_leaf_count": sum(1 for raw in raw_leaves if raw.split_rule == "attachment2_method"),
            "total_leaf_count": len(leaves),
        },
        "counts_by_leaf_type": dict(Counter(leaf["leaf_type"] for leaf in leaves)),
        "counts_by_split_rule": dict(Counter(raw.split_rule for raw in raw_leaves)),
        "counts_by_title_name": dict(Counter(leaf["title_name"] for leaf in leaves)),
        "leaf_schema": {
            "field_count": len(LEAF_FIELDS),
            "fields": list(LEAF_FIELDS),
        },
        "review_notes": [
            "safety_topic 字段因仓库未提供安全主题字典而保持空数组",
            "ontology_refs 字段因未提供本体对象 ID 映射而保持空数组",
            "条款标题作为同一条款子叶子的上下文保留在 text 和 keywords 中",
            "title_name 写入正式叶子：有节时拼接为章标题加节标题，例如“第三章 管理内容第一节 密封点管理”；没有节时只写章标题",
            "文档第34条说明暂行细则同时废止，本次文档按现行版本处理",
        ],
    }
    return leaves, review_rows, manifest


def leaf_field_order(record: dict[str, Any]) -> dict[str, Any]:
    """Return a leaf mapping in the design document's field order."""

    return {field: record[field] for field in LEAF_FIELDS}

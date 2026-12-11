"""Deterministic business-level leaf splitting for the leakage-management PDF.

The split runs in four stages: ``pdf_reader`` extracts and cleans source
lines, ``section_parser`` cuts articles and attachments into raw leaves,
``classifier`` derives type, tags, and limits, and ``builder`` assembles the
23-field leaf records. Static domain data comes from
``app/configs/leaf_splitter.yaml`` through ``domain_data``.

The private stage helpers stay importable from ``app.leaf_splitter`` for
callers that used the single-module layout.
"""

from app.leaf_splitter.attachments import (
    _attachment_lines,
    _parse_attachment_one,
    _parse_attachment_two,
)
from app.leaf_splitter.builder import build_leaf, leaf_field_order, split_pdf
from app.leaf_splitter.classifier import (
    _article_number,
    _classify_leaf_type,
    _classify_locator,
    _extract_limit,
    _infer_obligation,
    _ordered_terms,
    _question_types,
    _stable_leaf_id,
    _subitem_condition,
    _subitem_number,
    _title_name,
)
from app.leaf_splitter.domain_data import (
    AREA_TERMS,
    ARTICLE_CONTEXT_HEADINGS,
    CHAPTER_RANGES,
    DOC_LEVEL,
    DOC_NAME,
    DOC_VALID,
    EQUIPMENT_TERMS,
    HAZARD_TERMS,
    KEYWORD_TERMS,
    OBLIGATION_TERMS,
    POST_TERMS,
    SECTION_RANGES,
    WORK_TYPES,
)
from app.leaf_splitter.patterns import (
    ARTICLE_PATTERN,
    CHINESE_DIGITS,
    METHOD_PATTERN,
    NESTED_NUMBER_PATTERN,
    SUBITEM_PATTERN,
    _chinese_number,
)
from app.leaf_splitter.pdf_reader import (
    SourceLine,
    _clean_line,
    _is_page_marker,
    _is_structural_heading,
    _join_lines,
    _normalize_text,
    extract_source_lines,
    sha256,
)
from app.leaf_splitter.section_parser import (
    RawLeaf,
    _compose_text,
    _context_prefix,
    _parse_articles,
    _split_article,
)

__all__ = [
    "AREA_TERMS",
    "ARTICLE_CONTEXT_HEADINGS",
    "ARTICLE_PATTERN",
    "CHAPTER_RANGES",
    "CHINESE_DIGITS",
    "DOC_LEVEL",
    "DOC_NAME",
    "DOC_VALID",
    "EQUIPMENT_TERMS",
    "HAZARD_TERMS",
    "KEYWORD_TERMS",
    "METHOD_PATTERN",
    "NESTED_NUMBER_PATTERN",
    "OBLIGATION_TERMS",
    "POST_TERMS",
    "SECTION_RANGES",
    "SUBITEM_PATTERN",
    "WORK_TYPES",
    "RawLeaf",
    "SourceLine",
    "build_leaf",
    "extract_source_lines",
    "leaf_field_order",
    "sha256",
    "split_pdf",
]

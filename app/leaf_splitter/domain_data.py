"""Static domain data for the splitter, read from ``app/configs/leaf_splitter.yaml``.

The term order is the match priority used by ``_ordered_terms``, so every
sequence keeps the order of the configuration file.
"""

from __future__ import annotations

from app.configs import load_leaf_splitter_config

_CONFIG = load_leaf_splitter_config()

DOC_NAME = _CONFIG.doc_name
DOC_LEVEL = _CONFIG.doc_level
DOC_VALID = _CONFIG.doc_valid

KEYWORD_TERMS = tuple(_CONFIG.keyword_terms)
WORK_TYPES = tuple(_CONFIG.work_types)
POST_TERMS = tuple(_CONFIG.post_terms)
EQUIPMENT_TERMS = tuple(_CONFIG.equipment_terms)
AREA_TERMS = tuple(_CONFIG.area_terms)
HAZARD_TERMS = tuple(_CONFIG.hazard_terms)

# Checked in this order: a prohibition wins over a duty, a duty over a permission.
OBLIGATION_TERMS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("shall_not", tuple(_CONFIG.obligation_terms.shall_not)),
    ("shall", tuple(_CONFIG.obligation_terms.shall)),
    ("may", tuple(_CONFIG.obligation_terms.may)),
)

CHAPTER_RANGES = tuple(
    (item.start, item.end, item.title) for item in _CONFIG.chapter_ranges
)
SECTION_RANGES = tuple(
    (item.start, item.end, item.title) for item in _CONFIG.section_ranges
)
ARTICLE_CONTEXT_HEADINGS = tuple(_CONFIG.article_context_headings)

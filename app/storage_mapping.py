"""Field mapping from reviewed leaves to KingbaseES and Milvus.

The relational columns follow section 6.6 of the safety-knowledge design
document. ``title_name`` is an added leaf attribute on top of that field
set. Review-only columns stay in the workbook and are not stored.
"""

from __future__ import annotations

import os

from app.db_schema import OPENGAUSS_SCHEMA
from app.leaf_schema import LEAF_FIELDS


DESIGN_LEAF_FIELDS = tuple(field for field in LEAF_FIELDS if field != "title_name")

# Supplement to the design document. It is stored with the leaf so a question
# that names a chapter or section can match this attribute.
SUPPLEMENTAL_LEAF_FIELDS = ("title_name",)

OPENGAUSS_LEAF_FIELDS = LEAF_FIELDS

REVIEW_ONLY_FIELDS = (
    "page_start",
    "page_end",
    "split_rule",
    "limit_complete",
    "safety_topic_status",
    "ontology_status",
    "序号",
    "页码起",
    "页码止",
    "切分规则",
    "限值字段完整",
    "安全主题状态",
    "本体映射状态",
    "复核状态",
    "切分结论",
    "字段修订",
    "复核人",
    "复核日期",
)

OPENGAUSS_LEAF_TABLE = f"{OPENGAUSS_SCHEMA}.kb_leaf"
OPENGAUSS_DOCUMENT_TABLE = f"{OPENGAUSS_SCHEMA}.kb_document"
OPENGAUSS_BATCH_TABLE = f"{OPENGAUSS_SCHEMA}.kb_ingest_batch"

# The vector collection keeps only the join key and the embedding of text.
# The sentence itself remains in KingbaseES and is not copied into Milvus.
MILVUS_COLLECTION = os.getenv("MILVUS_COLLECTION", "clause_chunks").strip() or "clause_chunks"
MILVUS_PRIMARY_KEY = "leaf_id"
MILVUS_VECTOR_FIELD = "vector"
MILVUS_VECTOR_SOURCE_FIELD = "text"
MILVUS_VECTOR_DIMENSION = 1024

STRING_LIST_FIELDS = (
    "question_types",
    "keywords",
    "work_type",
    "post",
    "equipment_type",
    "area",
    "hazard",
    "safety_topic",
)

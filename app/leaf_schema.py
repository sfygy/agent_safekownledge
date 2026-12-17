"""Schema and validation helpers for safety knowledge leaves.

The leaf fields follow section 6.6 of the safety knowledge-base design
document.  Validation lives in the application package so the splitter and
future database ingestion code use the same contract.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any


LEAF_FIELDS = (
    "leaf_id",
    "doc_id",
    "doc_name",
    "title_name",
    "locator",
    "leaf_type",
    "question_types",
    "text",
    "keywords",
    "obligation",
    "limit_name",
    "limit_value",
    "limit_unit",
    "limit_condition",
    "work_type",
    "post",
    "equipment_type",
    "area",
    "hazard",
    "safety_topic",
    "level",
    "valid",
    "ontology_refs",
)

LEAF_TYPES = {
    "clause",
    "step",
    "case",
    "check_item",
    "limit",
    "definition",
    "responsibility",
}

QUESTION_TYPES = {
    "条款规定类",
    "数值参数类",
    "流程步骤类",
    "职责归属类",
    "是否判定类",
    "概念原理类",
    "比较差异类",
    "查找定位类",
    "物料设备属性类",
    "案例经验类",
}

OBLIGATIONS = {"", "shall", "shall_not", "may"}
VALID_VALUES = {"现行", "废止", "待确认"}
LEAF_ID_PATTERN = re.compile(r"^kb-safety-2026-[0-9a-f]{12}$")


def _is_string_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def validate_leaf_record(record: Mapping[str, Any], line_number: int | None = None) -> list[str]:
    """Return human-readable validation errors for one JSONL record."""

    prefix = f"line {line_number}: " if line_number is not None else ""
    errors: list[str] = []
    if set(record) != set(LEAF_FIELDS):
        missing = sorted(set(LEAF_FIELDS) - set(record))
        extra = sorted(set(record) - set(LEAF_FIELDS))
        if missing:
            errors.append(prefix + f"missing fields {missing}")
        if extra:
            errors.append(prefix + f"unexpected fields {extra}")
        return errors

    required_strings = (
        "leaf_id",
        "doc_id",
        "doc_name",
        "title_name",
        "locator",
        "leaf_type",
        "text",
        "level",
        "valid",
    )
    for field in required_strings:
        value = record[field]
        if not isinstance(value, str) or not value.strip():
            errors.append(prefix + f"{field} must be a non-empty string")

    leaf_id = record["leaf_id"]
    if isinstance(leaf_id, str) and not LEAF_ID_PATTERN.fullmatch(leaf_id):
        errors.append(prefix + "leaf_id does not match kb-safety-2026-<12 hex chars>")

    leaf_type = record["leaf_type"]
    if leaf_type not in LEAF_TYPES:
        errors.append(prefix + f"unsupported leaf_type {leaf_type!r}")

    question_types = record["question_types"]
    if not _is_string_list(question_types) or not question_types:
        errors.append(prefix + "question_types must be a non-empty string list")
    elif any(item not in QUESTION_TYPES for item in question_types):
        errors.append(prefix + "question_types contains an unsupported value")

    keywords = record["keywords"]
    if not _is_string_list(keywords):
        errors.append(prefix + "keywords must be a string list")

    obligation = record["obligation"]
    if obligation not in OBLIGATIONS:
        errors.append(prefix + f"unsupported obligation {obligation!r}")

    if record["valid"] not in VALID_VALUES:
        errors.append(prefix + f"unsupported valid value {record['valid']!r}")

    for field in ("work_type", "post", "equipment_type", "area", "hazard", "safety_topic"):
        if not _is_string_list(record[field]):
            errors.append(prefix + f"{field} must be a string list")

    if not isinstance(record["ontology_refs"], list):
        errors.append(prefix + "ontology_refs must be a list")

    limit_fields = ("limit_name", "limit_value", "limit_unit", "limit_condition")
    filled_limits = [record[field] not in (None, "") for field in limit_fields]
    if any(filled_limits) and not all(filled_limits):
        errors.append(prefix + "limit fields must be filled together")
    if leaf_type == "limit" and not all(filled_limits):
        errors.append(prefix + "limit leaves require all four limit fields")

    return errors


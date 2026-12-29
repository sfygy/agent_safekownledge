"""Layer 1 of the keyword modes: the structured filter read from a question."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.configs.v4_ingest import load_rules
from app.db_schema import OPENGAUSS_SCHEMA

_CLAUSE_RE = re.compile(
    r"第[0-9０-９零一二三四五六七八九十百千]+条"
    r"(?:（[0-9０-９零一二三四五六七八九十百千]+）)?"
)
_VALUE_RE = re.compile(
    r"(?P<value>\d+(?:\.\d+)?)\s*"
    r"(?P<unit>%|％|ppm|mg/m³|mg/m3|MPa|kPa|℃|°C|mm|cm|分钟|小时|吨|m)"
)
_LEVELS = ("分公司级", "集团级", "公司级", "企业级", "站场级", "站队级")
_UNIT_ALIASES = {"％": "%"}

_ALLOWED = load_rules().allowed_retrieval_valid_statuses
_SPLIT_LOCATOR = (
    "OR regexp_replace(leaf.locator, '#p[0-9]+$', '') = %(locator)s"
    if OPENGAUSS_SCHEMA == "safeqa_v4" else ""
)


def allowed_sql(column="valid"):
    # Values are restricted to the closed, non-repealed enum by V4Rules.
    return "(" + " OR ".join(f"{column} = '{status}'" for status in _ALLOWED) + ")"


LAYER1_PREDICATE = f"""
{allowed_sql("leaf.valid")}
AND (%(valid)s::text IS NULL OR leaf.valid = %(valid)s)
AND (
    %(locator)s::text IS NULL
    OR leaf.locator = %(locator)s
    {_SPLIT_LOCATOR}
    OR (%(locator_prefix)s::text IS NOT NULL AND leaf.locator LIKE %(locator_prefix)s)
)
AND (%(limit_value)s::text IS NULL OR leaf.limit_value = %(limit_value)s)
AND (%(limit_unit)s::text IS NULL OR leaf.limit_unit = %(limit_unit)s)
AND (%(equipment_type)s::text IS NULL OR %(equipment_type)s = ANY(leaf.equipment_type))
AND (%(post)s::text IS NULL OR %(post)s = ANY(leaf.post))
AND (%(work_type)s::text IS NULL OR %(work_type)s = ANY(leaf.work_type))
AND (%(level)s::text IS NULL OR leaf.level = %(level)s)
""".strip()

_EXACT_SQL = f"""
SELECT leaf.leaf_id, 1::float8 AS score
FROM {OPENGAUSS_SCHEMA}.kb_leaf AS leaf
WHERE {LAYER1_PREDICATE}
ORDER BY leaf.locator, leaf.leaf_id
LIMIT %(limit)s
"""


@dataclass(frozen=True)
class StructuredFilter:
    """Layer 1. Empty fields are ignored; valid always participates."""

    locator: str | None = None
    limit_value: str | None = None
    limit_unit: str | None = None
    equipment_type: str | None = None
    post: str | None = None
    work_type: str | None = None
    level: str | None = None
    valid: str | None = None

    @property
    def locator_prefix(self) -> str | None:
        if not self.locator or "（" in self.locator:
            return None
        return self.locator + "（%"

    def as_params(self) -> dict[str, Any]:
        return {
            "locator": self.locator,
            "locator_prefix": self.locator_prefix,
            "limit_value": self.limit_value,
            "limit_unit": self.limit_unit,
            "equipment_type": self.equipment_type,
            "post": self.post,
            "work_type": self.work_type,
            "level": self.level,
            "valid": self.valid,
        }

    def has_exact_constraint(self) -> bool:
        return any(
            (
                self.locator,
                self.limit_value,
                self.limit_unit,
                self.equipment_type,
                self.post,
                self.work_type,
                self.level,
            )
        )


def _find_level(query: str) -> str | None:
    remaining = query
    found: list[str] = []
    for level in sorted(_LEVELS, key=len, reverse=True):
        if level in remaining:
            found.append(level)
            remaining = remaining.replace(level, " ")
    if len(found) == 1:
        return found[0]
    return None


def parse_structured(query: str) -> StructuredFilter:
    """Read clause number, value plus unit, level, and valid status from a question."""

    locator_match = _CLAUSE_RE.search(query)
    locator = locator_match.group(0) if locator_match else None
    remainder = _CLAUSE_RE.sub(" ", query)
    value_match = _VALUE_RE.search(remainder)
    limit_value = None
    limit_unit = None
    if value_match:
        limit_value = value_match.group("value")
        limit_unit = _UNIT_ALIASES.get(value_match.group("unit"), value_match.group("unit"))
    valid = None
    if "废止" in query and "现行" not in query:
        valid = "废止"
    elif "现行" in query:
        valid = "现行"
    elif "待确认" in query:
        valid = "待确认"
    return StructuredFilter(
        locator=locator,
        limit_value=limit_value,
        limit_unit=limit_unit,
        level=_find_level(query),
        valid=valid,
    )


def resolve_filter(
    query: str,
    *,
    use_structured: bool = True,
    locator: str | None = None,
    limit_value: str | None = None,
    limit_unit: str | None = None,
    equipment_type: str | None = None,
    post: str | None = None,
    work_type: str | None = None,
    level: str | None = None,
    valid: str | None = None,
) -> StructuredFilter:
    parsed = parse_structured(query) if use_structured else StructuredFilter()
    values = parsed.as_params()
    values.pop("locator_prefix")
    overrides = {
        "locator": locator,
        "limit_value": limit_value,
        "limit_unit": limit_unit,
        "equipment_type": equipment_type,
        "post": post,
        "work_type": work_type,
        "level": level,
        "valid": valid,
    }
    for key, value in overrides.items():
        if value is not None:
            values[key] = value
    return StructuredFilter(**values)

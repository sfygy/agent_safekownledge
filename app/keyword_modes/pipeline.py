"""Three-layer keyword search, with the ranking step left open.

The picture splits path 2 into a structured filter, a Chinese inverted index,
and a ranker. This pipeline is that shape. ZhTextRank and Bm25Rank are the
two rankers. Neither is called by the live string scorer.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any, Protocol

from app.keyword_modes.tokenize import content_tokens, locator_token, unique_tokens


# Same columns the live keyword hit returns, so a later comparison can read
# either result. This package does not import app.retrieval to stay beside it.
LEAF_COLUMNS = (
    "leaf_id",
    "doc_id",
    "doc_name",
    "title_name",
    "locator",
    "leaf_type",
    "text",
    "keywords",
    "obligation",
    "limit_name",
    "limit_value",
    "limit_unit",
    "limit_condition",
    "level",
    "valid",
)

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

LAYER1_PREDICATE = """
leaf.valid = %(valid)s
AND (
    %(locator)s::text IS NULL
    OR leaf.locator = %(locator)s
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
FROM kb.kb_leaf AS leaf
WHERE {LAYER1_PREDICATE}
ORDER BY leaf.locator, leaf.leaf_id
LIMIT %(limit)s
"""

_LOAD_SQL = """
SELECT {columns}
FROM kb.kb_leaf
WHERE valid = %(valid)s AND leaf_id = ANY(%(ids)s)
""".format(columns=", ".join(LEAF_COLUMNS))


class KeywordModeIndexMissing(RuntimeError):
    """The side index has not been built. The live leaf table is unchanged."""


class RankStrategy(Protocol):
    name: str
    table_names: tuple[str, ...]

    def rank(
        self,
        connection: Any,
        tokens: list[str],
        structured: StructuredFilter,
        limit: int,
        include_text: bool,
    ) -> list[tuple[str, float]]:
        """Return leaf ids already ordered by the strategy score."""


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
    valid: str = "现行"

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
    valid = "废止" if "废止" in query and "现行" not in query else "现行"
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


def ensure_index(connection: Any, table_names: Iterable[str]) -> None:
    missing: list[str] = []
    for name in table_names:
        row = connection.execute(
            "SELECT to_regclass(%(name)s) AS regclass",
            {"name": name},
        ).fetchone()
        if row is None or row["regclass"] is None:
            missing.append(name)
    if missing:
        joined = ", ".join(missing)
        raise KeywordModeIndexMissing(
            "Keyword mode index is missing: "
            f"{joined}. Run scripts/build_keyword_mode_index.py."
        )


def _query_tokens(query: str, structured: StructuredFilter, cut: Callable[[str], Iterable[str]] | None) -> list[str]:
    tokens = unique_tokens(content_tokens(query, cut=cut))
    extra = locator_token(structured.locator)
    if extra and extra not in tokens:
        tokens.append(extra)
    return tokens


def _exact_ids(connection: Any, structured: StructuredFilter, limit: int) -> list[tuple[str, float]]:
    params = structured.as_params()
    params["limit"] = limit
    rows = connection.execute(_EXACT_SQL, params).fetchall()
    return [(str(row["leaf_id"]), float(row["score"])) for row in rows]


def _load_leaves(connection: Any, leaf_ids: list[str], valid: str) -> dict[str, dict[str, Any]]:
    if not leaf_ids:
        return {}
    rows = connection.execute(_LOAD_SQL, {"ids": leaf_ids, "valid": valid}).fetchall()
    return {str(row["leaf_id"]): row for row in rows}


def _public_hit(row: dict[str, Any], *, mode: str, score: float) -> dict[str, Any]:
    hit = {column: row[column] for column in LEAF_COLUMNS}
    hit["path"] = f"keyword_{mode}"
    hit["mode"] = mode
    hit["score"] = float(score)
    return hit


class LayeredKeywordSearch:
    """Filter, rank, then read the full leaf by leaf_id.

    Layer 1 is the structured predicate. The strategy owns layer 2 and layer 3:
    its inverted index and its rank function. The last step reads kb.kb_leaf
    again and keeps the rank order.
    """

    def __init__(self, strategy: RankStrategy) -> None:
        self.strategy = strategy

    def search(
        self,
        query: str,
        limit: int = 5,
        *,
        include_text: bool = True,
        use_structured: bool = True,
        locator: str | None = None,
        limit_value: str | None = None,
        limit_unit: str | None = None,
        equipment_type: str | None = None,
        post: str | None = None,
        work_type: str | None = None,
        level: str | None = None,
        valid: str | None = None,
        cut: Callable[[str], Iterable[str]] | None = None,
        connection_factory: Callable[[], Any] | None = None,
    ) -> list[dict[str, Any]]:
        normalized = query.strip()
        if limit < 1 or len(normalized.replace(" ", "")) < 2:
            return []
        structured = resolve_filter(
            normalized,
            use_structured=use_structured,
            locator=locator,
            limit_value=limit_value,
            limit_unit=limit_unit,
            equipment_type=equipment_type,
            post=post,
            work_type=work_type,
            level=level,
            valid=valid,
        )
        tokens = _query_tokens(normalized, structured, cut)
        if not tokens and not structured.has_exact_constraint():
            return []

        if connection_factory is None:
            from app.keyword_modes.connection import connect_kingbase

            connection_factory = connect_kingbase
        with connection_factory() as connection:
            if tokens:
                ensure_index(connection, self.strategy.table_names)
                ranked = self.strategy.rank(connection, tokens, structured, limit, include_text)
            else:
                ranked = _exact_ids(connection, structured, limit)
            return self._hydrate(connection, ranked, structured.valid)

    def _hydrate(
        self,
        connection: Any,
        ranked: list[tuple[str, float]],
        valid: str,
    ) -> list[dict[str, Any]]:
        ordered: list[str] = []
        scores: dict[str, float] = {}
        for leaf_id, score in ranked:
            if leaf_id in scores:
                continue
            scores[leaf_id] = float(score)
            ordered.append(leaf_id)
        rows = _load_leaves(connection, ordered, valid)
        hits: list[dict[str, Any]] = []
        for leaf_id in ordered:
            row = rows.get(leaf_id)
            if row is None:
                continue
            hits.append(_public_hit(row, mode=self.strategy.name, score=scores[leaf_id]))
        return hits

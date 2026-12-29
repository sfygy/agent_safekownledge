"""Three-layer keyword search, with the ranking step left open.

The picture splits path 2 into a structured filter, a Chinese inverted index,
and a ranker. This pipeline is that shape. Layer 1 lives in ``filters``;
this module owns the index guard, the ranker call, and the leaf read-back.
ZhTextRank and Bm25Rank are the two rankers. Neither is called by the live
string scorer.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any, Protocol

from app.v4_sidecar import enrich
from app.db_schema import OPENGAUSS_SCHEMA, normalize_leaf_row
from app.keyword_modes.index_audit import table_exists
from app.keyword_modes.filters import (
    # Re-exported so callers keep importing the layer-1 pieces from here.
    allowed_sql,
    LAYER1_PREDICATE,
    StructuredFilter,
    _EXACT_SQL,
    parse_structured,
    resolve_filter,
)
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

_LOAD_SQL = f"""
SELECT {{columns}}
FROM {OPENGAUSS_SCHEMA}.kb_leaf
WHERE {allowed_sql()} AND (%(valid)s::text IS NULL OR valid = %(valid)s) AND leaf_id = ANY(%(ids)s)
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


def ensure_index(connection: Any, table_names: Iterable[str]) -> None:
    missing: list[str] = []
    for name in table_names:
        if not table_exists(connection, name):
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


def _load_leaves(connection: Any, leaf_ids: list[str], valid: str | None) -> dict[str, dict[str, Any]]:
    if not leaf_ids:
        return {}
    rows = connection.execute(_LOAD_SQL, {"ids": leaf_ids, "valid": valid}).fetchall()
    return {str(row["leaf_id"]): row for row in rows}


def _public_hit(row: dict[str, Any], *, mode: str, score: float) -> dict[str, Any]:
    row = normalize_leaf_row(row)
    hit = {column: row[column] for column in LEAF_COLUMNS}
    hit["path"] = f"keyword_{mode}"
    hit["mode"] = mode
    hit["score"] = float(score)
    return hit


class LayeredKeywordSearch:
    """Filter, rank, then read the full leaf by leaf_id.

    Layer 1 is the structured predicate. The strategy owns layer 2 and layer 3:
    its inverted index and its rank function. The last step reads kb_leaf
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
        valid: str | None,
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
        enrich(connection, hits)
        return hits

"""Chinese full-text mode: jieba or bigram tokens, then Kingbase ts_rank_cd.

Layer 2 stores presegmented lexemes in a tsvector, so the database inverted
index does not have to segment Chinese itself. Layer 3 calls ts_rank_cd.
Original text is a separate vector and stays out of the query unless included.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from app.db_schema import OPENGAUSS_SCHEMA
from app.keyword_modes.pipeline import LAYER1_PREDICATE, LayeredKeywordSearch, StructuredFilter


def quote_lexeme(token: str) -> str:
    escaped = token.replace("\\", "\\\\").replace("'", "\\'")
    return "'" + escaped + "'"


def render_tsvector(weighted_tokens: Iterable[tuple[str, str]]) -> str:
    """Build a tsvector literal. Positions keep the cover-density order."""

    positions: dict[str, list[str]] = {}
    order: list[str] = []
    position = 1
    for token, weight in weighted_tokens:
        if position > 16383:
            break
        if token not in positions:
            positions[token] = []
            order.append(token)
        positions[token].append(f"{position}{weight}")
        position += 1
    if not order:
        return ""
    return " ".join(quote_lexeme(token) + ":" + ",".join(positions[token]) for token in order)


def render_tsquery(tokens: Iterable[str]) -> str:
    quoted = [quote_lexeme(token) for token in tokens]
    return " | ".join(quoted)


ZH_RANK_SQL = f"""
SELECT
    doc.leaf_id,
    ts_rank_cd(
        doc.document_head || CASE
            WHEN %(include_text)s THEN doc.document_text
            ELSE ' '::tsvector
        END,
        %(tsquery)s::tsquery,
        32
    ) AS score
FROM {OPENGAUSS_SCHEMA}.kb_leaf_zh_doc AS doc
JOIN {OPENGAUSS_SCHEMA}.kb_leaf AS leaf ON leaf.leaf_id = doc.leaf_id
WHERE (
    doc.document_head @@ %(tsquery)s::tsquery
    OR (%(include_text)s AND doc.document_text @@ %(tsquery)s::tsquery)
)
AND {LAYER1_PREDICATE}
ORDER BY score DESC, doc.leaf_id
LIMIT %(limit)s
"""


class ZhTextRank:
    """Layer 3 for the Chinese index. Normalization 32 bounds the score."""

    name = "zh"
    table_names = (f"{OPENGAUSS_SCHEMA}.kb_leaf_zh_doc",)

    def rank(
        self,
        connection: Any,
        tokens: list[str],
        structured: StructuredFilter,
        limit: int,
        include_text: bool,
    ) -> list[tuple[str, float]]:
        if not tokens:
            return []
        params = structured.as_params()
        params.update(
            {
                "include_text": include_text,
                "tsquery": render_tsquery(tokens),
                "limit": limit,
            }
        )
        rows = connection.execute(ZH_RANK_SQL, params).fetchall()
        return [(str(row["leaf_id"]), float(row["score"])) for row in rows]


def search_zh(query: str, limit: int = 5, **kwargs: Any) -> list[dict[str, Any]]:
    """Search with Chinese segmentation and ts_rank_cd. The live scorer is not used."""

    return LayeredKeywordSearch(ZhTextRank()).search(query, limit=limit, **kwargs)

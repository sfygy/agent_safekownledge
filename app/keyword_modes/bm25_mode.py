"""BM25 mode over the same layered filter.

Layer 2 is the posting list built from the Chinese tokens. Layer 3 is Okapi
BM25 in this module, so the score does not depend on a Kingbase BM25 function.
k1 and b are the usual 1.2 and 0.75.
"""

from __future__ import annotations

import math
from typing import Any

from app.db_schema import OPENGAUSS_SCHEMA
from app.keyword_modes.pipeline import LAYER1_PREDICATE, LayeredKeywordSearch, StructuredFilter


BM25_K1 = 1.2
BM25_B = 0.75

BM25_STATS_SQL = f"""
SELECT
    count(*)::int AS n,
    coalesce(avg(
        CASE
            WHEN %(include_text)s THEN s.head_tokens + s.text_tokens
            ELSE s.head_tokens
        END
    ), 0)::float8 AS avgdl
FROM {OPENGAUSS_SCHEMA}.kb_leaf_bm25_stat AS s
JOIN {OPENGAUSS_SCHEMA}.kb_leaf AS leaf ON leaf.leaf_id = s.leaf_id
WHERE {LAYER1_PREDICATE}
"""

BM25_POSTING_SQL = f"""
SELECT
    p.leaf_id,
    p.token,
    sum(p.tf)::int AS tf,
    max(
        CASE
            WHEN %(include_text)s THEN s.head_tokens + s.text_tokens
            ELSE s.head_tokens
        END
    )::int AS doc_tokens
FROM {OPENGAUSS_SCHEMA}.kb_leaf_bm25_posting AS p
JOIN {OPENGAUSS_SCHEMA}.kb_leaf_bm25_stat AS s ON s.leaf_id = p.leaf_id
JOIN {OPENGAUSS_SCHEMA}.kb_leaf AS leaf ON leaf.leaf_id = p.leaf_id
WHERE p.token = ANY(%(tokens)s)
  AND (p.field = 'head' OR (%(include_text)s AND p.field = 'text'))
  AND {LAYER1_PREDICATE}
GROUP BY p.leaf_id, p.token
"""


def score_bm25(
    rows: list[dict[str, Any]],
    *,
    n: int,
    avgdl: float,
    k1: float = BM25_K1,
    b: float = BM25_B,
) -> list[tuple[str, float]]:
    """Score one filtered corpus. N and average length cover the whole filter."""

    if n <= 0 or avgdl <= 0:
        return []
    per_leaf_tf: dict[str, dict[str, int]] = {}
    per_leaf_length: dict[str, int] = {}
    document_frequency: dict[str, set[str]] = {}
    for row in rows:
        leaf_id = str(row["leaf_id"])
        token = str(row["token"])
        tf = int(row["tf"])
        if tf <= 0:
            continue
        per_leaf_tf.setdefault(leaf_id, {})
        per_leaf_tf[leaf_id][token] = per_leaf_tf[leaf_id].get(token, 0) + tf
        per_leaf_length[leaf_id] = max(int(row["doc_tokens"]), 1)
        document_frequency.setdefault(token, set()).add(leaf_id)

    ranked: list[tuple[str, float]] = []
    for leaf_id, term_frequencies in per_leaf_tf.items():
        length = per_leaf_length[leaf_id]
        score = 0.0
        for token, tf in term_frequencies.items():
            df = len(document_frequency[token])
            idf = math.log(((n - df + 0.5) / (df + 0.5)) + 1.0)
            denominator = tf + k1 * (1.0 - b + b * length / avgdl)
            score += idf * (tf * (k1 + 1.0)) / denominator
        if score > 0:
            ranked.append((leaf_id, score))
    ranked.sort(key=lambda item: (-item[1], item[0]))
    return ranked


class Bm25Rank:
    """Layer 3 BM25. Field boosts are already stored in the posting term frequency."""

    name = "bm25"
    table_names = (f"{OPENGAUSS_SCHEMA}.kb_leaf_bm25_posting", f"{OPENGAUSS_SCHEMA}.kb_leaf_bm25_stat")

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
        params["include_text"] = include_text
        stats = connection.execute(BM25_STATS_SQL, params).fetchone()
        if stats is None:
            return []
        n = int(stats["n"])
        avgdl = float(stats["avgdl"] or 0)
        params["tokens"] = tokens
        rows = connection.execute(BM25_POSTING_SQL, params).fetchall()
        return score_bm25(list(rows), n=n, avgdl=avgdl)[:limit]


def search_bm25(query: str, limit: int = 5, **kwargs: Any) -> list[dict[str, Any]]:
    """Search with Chinese tokens and BM25. The live scorer is not used."""

    return LayeredKeywordSearch(Bm25Rank()).search(query, limit=limit, **kwargs)

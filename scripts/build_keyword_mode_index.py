"""Build the side indexes for the Chinese and BM25 keyword modes.

This never rewrites kb_leaf. It creates and refills only the three
decoupled side tables from sql/keyword_modes.sql, from the current
leaves (including 待确认 in safeqa_v4). Run it again after a leaf reload; until then the
modes still read the previous tokens.

The target database is whatever OPENGAUSS_DB names, reported back from the
live connection. Writing to the production databases agents or lng_kb is refused unless
--allow-baseline is passed explicitly.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db_schema import OPENGAUSS_SCHEMA
from app.keyword_modes.connection import connect_kingbase  # noqa: E402
from app.keyword_modes.index_store import (  # noqa: E402
    build_keyword_mode_index,
    index_snapshot,
    leaf_snapshot,
)
from app.keyword_modes.tokenize import active_cutter_name, bigram_tokens  # noqa: E402
from scripts.load_guards import guard_kingbase_load  # noqa: E402

INDEX_TABLES = (
    f"{OPENGAUSS_SCHEMA}.kb_leaf_zh_doc",
    f"{OPENGAUSS_SCHEMA}.kb_leaf_bm25_stat",
    f"{OPENGAUSS_SCHEMA}.kb_leaf_bm25_posting",
)


def build(
    *,
    allow_baseline: bool = False,
    cut: Any = None,
    connection: Any = None,
) -> dict[str, Any]:
    """Rebuild the side index and return what changed.

    ``connection`` lets a caller supply an already open write connection; the
    command line path always opens one with ``readonly=False``.
    """

    target_db = guard_kingbase_load(allow_baseline=allow_baseline)
    own_connection = connection is None
    if own_connection:
        connection = connect_kingbase(readonly=False)
    try:
        live_db = connection.execute("SELECT current_database() AS db").fetchone()
        if live_db["db"] != target_db:
            raise SystemExit("实际数据库与 OPENGAUSS_DB 不一致，拒绝重建索引")
        before_leaves = leaf_snapshot(connection)
        before_index = index_snapshot(connection)
        written = build_keyword_mode_index(connection, cut=cut)
        # psycopg3 rolls back on close, so the rebuild must be committed here
        # or the side tables would vanish with the connection.
        connection.commit()
        after_index = index_snapshot(connection)
        after_leaves = leaf_snapshot(connection)
    finally:
        if own_connection:
            connection.close()
    v4 = OPENGAUSS_SCHEMA == "safeqa_v4"
    expected = after_leaves["kb_leaf_total" if v4 else "kb_leaf_current"]
    matched = after_index["kb_leaf_zh_doc"] == expected and after_index["kb_leaf_bm25_stat"] == expected
    if v4:
        matched = matched and after_index["kb_leaf_bm25_posting_leaves"] == expected
    return {
        "database": str(live_db["db"]),
        "guard_database": target_db,
        "tables": list(INDEX_TABLES),
        "cutter": "bigram" if cut is bigram_tokens else active_cutter_name(),
        **written,
        "index_before": before_index,
        "index_after": after_index,
        "kb_leaf_before": before_leaves,
        "kb_leaf_after": after_leaves,
        "kb_leaf_unchanged": before_leaves == after_leaves,
        "index_matches_current_leaves": matched,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--allow-baseline",
        action="store_true",
        help="允许写入生产库 agents 或 lng_kb（须同时显式设置 OPENGAUSS_DB）",
    )
    parser.add_argument(
        "--cut",
        choices=("auto", "bigram"),
        default="auto",
        help="auto=有 jieba 用 jieba，否则 bigram；bigram=强制内置 bigram 分词",
    )
    args = parser.parse_args(argv)
    cut = bigram_tokens if args.cut == "bigram" else None
    payload = build(allow_baseline=args.allow_baseline, cut=cut)
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

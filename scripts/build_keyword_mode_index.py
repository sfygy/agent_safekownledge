"""Build the side indexes for the Chinese and BM25 keyword modes.

This does not rewrite kb.kb_leaf. Run it again after a leaf reload; until
then the modes still read the previous tokens.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.keyword_modes.connection import connect_kingbase
from app.keyword_modes.index_store import build_keyword_mode_index


def main() -> int:
    with connect_kingbase() as connection:
        written = build_keyword_mode_index(connection)
    print(
        json.dumps(
            {
                "database": "lng_kb",
                "tables": [
                    "kb.kb_leaf_zh_doc",
                    "kb.kb_leaf_bm25_stat",
                    "kb.kb_leaf_bm25_posting",
                ],
                **written,
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

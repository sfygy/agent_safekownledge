"""Run path 2 and path 3 for one question and print the cited leaves."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.retrieval import search_leaves


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query")
    parser.add_argument("--limit", type=int, default=5)
    args = parser.parse_args()
    result = search_leaves(args.query, limit=args.limit)
    printable = {
        path: [
            {
                "leaf_id": hit["leaf_id"],
                "title_name": hit["title_name"],
                "locator": hit["locator"],
                "leaf_type": hit["leaf_type"],
                "score": hit["score"],
                "text": hit["text"],
            }
            for hit in hits
        ]
        for path, hits in result.items()
    }
    print(json.dumps(printable, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

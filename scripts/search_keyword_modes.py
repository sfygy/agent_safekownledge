"""Run one layered keyword mode and print the leaves it reads back by leaf_id."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.keyword_modes.bm25_mode import search_bm25
from app.keyword_modes.pipeline import KeywordModeIndexMissing
from app.keyword_modes.zh_mode import search_zh


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query")
    parser.add_argument("--mode", choices=("zh", "bm25"), required=True)
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--equipment-type")
    parser.add_argument("--post")
    parser.add_argument("--work-type")
    parser.add_argument("--level")
    parser.add_argument("--valid")
    parser.add_argument("--no-text", action="store_true")
    parser.add_argument("--no-structured", action="store_true")
    args = parser.parse_args()
    search = search_zh if args.mode == "zh" else search_bm25
    try:
        hits = search(
            args.query,
            limit=args.limit,
            include_text=not args.no_text,
            use_structured=not args.no_structured,
            equipment_type=args.equipment_type,
            post=args.post,
            work_type=args.work_type,
            level=args.level,
            valid=args.valid,
        )
    except KeywordModeIndexMissing as exc:
        print(str(exc), file=sys.stderr)
        return 2
    printable = [
        {
            "mode": hit["mode"],
            "leaf_id": hit["leaf_id"],
            "title_name": hit["title_name"],
            "locator": hit["locator"],
            "leaf_type": hit["leaf_type"],
            "score": hit["score"],
            "text": hit["text"],
        }
        for hit in hits
    ]
    print(json.dumps(printable, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

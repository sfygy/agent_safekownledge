"""Answer one question from path 2 and path 3 and print the cited leaves."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.conclude import configured_conclude
from app.query import answer_question, unquoted_residue


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query")
    parser.add_argument("--limit", type=int, default=5)
    args = parser.parse_args()
    result = answer_question(args.query, limit=args.limit, conclude=configured_conclude())
    quotes = [item["quote"] for item in result["output"]["citations"]]
    speech = result["speech"]
    conclusion = result["output"].get("conclusion")
    if conclusion and speech.startswith(conclusion):
        speech = speech[len(conclusion) :].lstrip("\n")
    residue = unquoted_residue(speech, quotes)
    if residue:
        print(json.dumps({"error": "ungrounded speech", "residue": residue}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
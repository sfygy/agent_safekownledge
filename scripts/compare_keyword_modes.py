"""Compare Chinese full-text and BM25 with the live string scorer.

The live route stays on app.retrieval.search_keywords plus vector search.
This script calls the two side modes directly and does not register them
on the query or invoke path.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import load_settings
from app.keyword_modes.bm25_mode import search_bm25
from app.keyword_modes.index_store import build_keyword_mode_index
from app.keyword_modes.zh_mode import search_zh
from app.retrieval import connect_kingbase, search_keywords
from scripts.run_retrieval_testset import citation_gate, load_cases, load_titles


OUTPUT_PATH = ROOT / "artifacts" / "phase2" / "keyword_mode_comparison.json"
MODES = (
    ("string", search_keywords),
    ("zh", search_zh),
    ("bm25", search_bm25),
)


def locators_for(search, question: str) -> list[str]:
    hits = search(question, limit=5)
    found: list[str] = []
    for hit in hits:
        locator = hit.get("locator")
        if locator and locator not in found:
            found.append(locator)
    return found


def main() -> int:
    load_settings(ROOT)
    with connect_kingbase() as connection:
        written = build_keyword_mode_index(connection)
    print(json.dumps({"index": written}, ensure_ascii=False), flush=True)

    cases = load_cases()
    titles = load_titles()
    records = []
    for index, case in enumerate(cases, start=1):
        turns = case.get("turns") or [case["question"]]
        mode_rows = {}
        for name, search in MODES:
            locators: list[str] = []
            per_turn = []
            for question in turns:
                turn_locators = locators_for(search, question)
                per_turn.append({"question": question, "locators": turn_locators})
                for locator in turn_locators:
                    if locator not in locators:
                        locators.append(locator)
            if case["expected_status"] == "answered":
                ok, gaps = citation_gate(case, locators, titles)
            else:
                ok, gaps = None, []
            mode_rows[name] = {
                "locators": locators,
                "turns": per_turn,
                "citation_hit": ok,
                "missing": gaps,
            }
        records.append(
            {
                "case_id": case["case_id"],
                "question_type": case["question_type"],
                "phrasing": case["phrasing"],
                "priority": case["priority"],
                "expected_status": case["expected_status"],
                "question": case["question"],
                "modes": mode_rows,
            }
        )
        flags = " ".join(
            f"{name}={'Y' if row['citation_hit'] else 'N' if row['citation_hit'] is False else '-'}"
            for name, row in mode_rows.items()
        )
        print(f"{index:02d}/{len(cases)} {case['case_id']} {flags}", flush=True)

    answered = [row for row in records if row["expected_status"] == "answered"]
    held = [row for row in records if row["expected_status"] != "answered"]

    def pack(rows: list[dict], mode: str) -> dict:
        judged = [row for row in rows if row["modes"][mode]["citation_hit"] is not None]
        hits = [row for row in judged if row["modes"][mode]["citation_hit"]]
        return {
            "answered": len(judged),
            "citation_hit": len(hits),
            "missed": [row["case_id"] for row in judged if not row["modes"][mode]["citation_hit"]],
        }

    summary = {
        mode: {
            **pack(answered, mode),
            "non_answer_cases": len(held),
            "non_answer_still_returned": sum(1 for row in held if row["modes"][mode]["locators"]),
        }
        for mode, _search in MODES
    }
    report = {
        "route_unchanged": "POST /v1/knowledge/query and invoke still use search_keywords plus vector search.",
        "modes": {
            "string": "app.retrieval.search_keywords",
            "zh": "app.keyword_modes.search_zh",
            "bm25": "app.keyword_modes.search_bm25",
        },
        "limit": 5,
        "index": written,
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "summary": summary,
        "cases": records,
    }
    OUTPUT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    print(f"wrote {OUTPUT_PATH}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

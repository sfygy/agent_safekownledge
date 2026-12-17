"""Test path 2 as the three-layer design.

Layer 1 is the structured SQL filter. Layer 2 is the Chinese inverted index.
Layer 3 ranks those candidates and keeps the top 5. BM25 is the ranker under
test; ts_rank_cd is the other ranker in the same design. The live query and
invoke routes stay on the string scorer plus vector search.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db_schema import OPENGAUSS_SCHEMA
from app.config import load_settings
from app.keyword_modes.bm25_mode import search_bm25
from app.keyword_modes.index_store import build_keyword_mode_index
from app.keyword_modes.pipeline import parse_structured
from app.keyword_modes.zh_mode import search_zh
from app.retrieval import connect_kingbase
from scripts.run_retrieval_testset import citation_gate, label_hit, load_cases, load_titles


OUTPUT_PATH = ROOT / "artifacts" / "phase2" / "layered_keyword_test.json"
TOP_K = 5
CANDIDATE_LIMIT = 105
RANKERS = (
    ("bm25", search_bm25),
    ("ts_rank_cd", search_zh),
)


def locators_of(hits: list[dict]) -> list[str]:
    found: list[str] = []
    for hit in hits:
        locator = hit.get("locator")
        if locator and locator not in found:
            found.append(locator)
    return found


def filter_view(question: str) -> dict:
    parsed = parse_structured(question)
    fields = {
        "locator": parsed.locator,
        "limit_value": parsed.limit_value,
        "limit_unit": parsed.limit_unit,
        "level": parsed.level,
        "valid": parsed.valid,
    }
    return {
        "fields": fields,
        "constrained": parsed.has_exact_constraint(),
    }


def search_turn(search, question: str) -> dict:
    hits = search(question, limit=CANDIDATE_LIMIT)
    locators = locators_of(hits)
    return {
        "question": question,
        "layer1": filter_view(question),
        "candidate_count": len(locators),
        "candidates": locators,
        "top": locators[:TOP_K],
    }


def union(rows: list[dict], key: str) -> list[str]:
    found: list[str] = []
    for row in rows:
        for locator in row[key]:
            if locator not in found:
                found.append(locator)
    return found


def pack(rows: list[dict], ranker: str) -> dict:
    hits = [row for row in rows if row["rankers"][ranker]["citation_hit"]]
    missed = [row for row in rows if not row["rankers"][ranker]["citation_hit"]]
    recalled = [
        row["case_id"]
        for row in missed
        if row["rankers"][ranker]["recalled_outside_top"]
    ]
    return {
        "answered": len(rows),
        "citation_hit": len(hits),
        "missed": [row["case_id"] for row in missed],
        "recalled_but_outside_top5": recalled,
    }


def grouped(rows: list[dict], key: str, ranker: str) -> dict:
    groups: dict[str, dict[str, int]] = {}
    for row in rows:
        bucket = groups.setdefault(row[key], {"n": 0, "hit": 0})
        bucket["n"] += 1
        if row["rankers"][ranker]["citation_hit"]:
            bucket["hit"] += 1
    return groups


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
        ranker_rows = {}
        for name, search in RANKERS:
            turn_rows = [search_turn(search, question) for question in turns]
            top = union(turn_rows, "top")
            candidates = union(turn_rows, "candidates")
            if case["expected_status"] == "answered":
                ok, gaps = citation_gate(case, top, titles)
                outside = [
                    label
                    for label in gaps
                    if label_hit(label, candidates, titles)
                ]
            else:
                ok, gaps, outside = None, [], []
            ranker_rows[name] = {
                "top": top,
                "candidate_count": len(candidates),
                "citation_hit": ok,
                "missing": gaps,
                "recalled_outside_top": outside,
                "turns": [
                    {
                        "question": row["question"],
                        "layer1": row["layer1"],
                        "candidate_count": row["candidate_count"],
                        "top": row["top"],
                    }
                    for row in turn_rows
                ],
            }
        records.append(
            {
                "case_id": case["case_id"],
                "question_type": case["question_type"],
                "phrasing": case["phrasing"],
                "priority": case["priority"],
                "expected_status": case["expected_status"],
                "question": case["question"],
                "rankers": ranker_rows,
            }
        )
        flags = " ".join(
            f"{name}={'Y' if row['citation_hit'] else 'N' if row['citation_hit'] is False else '-'}"
            for name, row in ranker_rows.items()
        )
        print(f"{index:02d}/{len(cases)} {case['case_id']} {flags}", flush=True)

    answered = [row for row in records if row["expected_status"] == "answered"]
    held = [row for row in records if row["expected_status"] != "answered"]
    summary = {
        name: {
            **pack(answered, name),
            "by_type": grouped(answered, "question_type", name),
            "by_phrasing": grouped(answered, "phrasing", name),
            "non_answer_cases": len(held),
            "non_answer_still_returned": sum(1 for row in held if row["rankers"][name]["top"]),
        }
        for name, _search in RANKERS
    }
    report = {
        "design": {
            "layer1": "structured SQL filter: clause, value and unit, level, valid",
            "layer2": "Chinese tokens in the inverted index: title, keywords, locator, limit name, text",
            "layer3": "BM25 first, ts_rank_cd as the alternate ranker, top 5",
            "hydrate": f"read {OPENGAUSS_SCHEMA}.kb_leaf by leaf_id after ranking",
        },
        "route_unchanged": "POST /v1/knowledge/query and invoke still use search_keywords plus vector search.",
        "top_k": TOP_K,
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

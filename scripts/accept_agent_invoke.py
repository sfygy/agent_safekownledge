"""Record simulated-brain acceptance for the worker invoke route.

The five cases are a normal answer, a slice with an ontology pack, an
out-of-scope emergency question, a missing case, and a KingbaseES failure.
The failure is injected in this process. It does not stop the database.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.db_schema import OPENGAUSS_SCHEMA
from app.main import app
from app.retrieval import connect_kingbase


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "artifacts" / "phase2" / "agent_acceptance.json"
ENDPOINT = "/v1/agent/safety_experience_kb/invoke"


def _post(client: TestClient, case_id: str, mode: str, question: str, pack: dict | None = None) -> tuple[int, dict]:
    payload = {
        "task_id": f"brain-{case_id}",
        "request_id": f"request-{case_id}",
        "trace_id": f"trace-{case_id}",
        "actor": {"user_id": "brain-sim"},
        "step_input": {
            "mode": mode,
            "question": question,
            "ontology_pack": pack or {"posts": [], "equipment": [], "leaf_ids": []},
        },
    }
    response = client.post(ENDPOINT, json=payload)
    return response.status_code, response.json()


def _quotes_match(citations: list[dict]) -> bool:
    if not citations:
        return False
    ids = [item["leaf_id"] for item in citations]
    with connect_kingbase() as connection:
        rows = connection.execute(
            f"SELECT leaf_id, text FROM {OPENGAUSS_SCHEMA}.kb_leaf WHERE valid = '现行' AND leaf_id = ANY(%s)",
            (ids,),
        ).fetchall()
    stored = {row["leaf_id"]: row["text"] for row in rows}
    return all(stored.get(item["leaf_id"]) == item.get("quote") for item in citations)


def _record(case_id: str, http_status: int, body: dict, **extra: object) -> dict:
    output = body.get("output") if isinstance(body.get("output"), dict) else {}
    citations = output.get("citations") if isinstance(output.get("citations"), list) else []
    first = citations[0] if citations else {}
    return {
        "case": case_id,
        "http_status": http_status,
        "task_id": body.get("task_id"),
        "request_id": body.get("request_id"),
        "trace_id": body.get("trace_id"),
        "status": body.get("status"),
        "answer_status": output.get("answer_status"),
        "suggest_intent": output.get("suggest_intent"),
        "error": output.get("error"),
        "speech": body.get("speech"),
        "citation_count": len(citations),
        "leaf_id": first.get("leaf_id"),
        "locator": first.get("locator"),
        "quote": first.get("quote"),
        "quotes_match_kingbase": _quotes_match(citations) if citations else None,
        "ontology_ran": (output.get("ontology") or {}).get("ran"),
        "called_remote": (output.get("ontology") or {}).get("called_remote"),
        "progress": body.get("progress"),
        "cards": body.get("cards"),
        "remote": body.get("remote"),
        **extra,
    }


def main() -> int:
    client = TestClient(app)
    records = []

    http_status, body = _post(client, "answered", "answer", "泄漏后怎么处置")
    answered = _record("answered", http_status, body)
    records.append(answered)

    pack = {"posts": [{"name": "运行岗"}], "equipment": [], "leaf_ids": ["kb-safety-2026-not-a-real-leaf"]}
    http_status, body = _post(client, "slice", "slice", "密封点确定原则", pack)
    citations = body.get("output", {}).get("citations") or []
    cited_ids = [item.get("leaf_id") for item in citations]
    records.append(_record(
        "slice",
        http_status,
        body,
        supplied_leaf_cited="kb-safety-2026-not-a-real-leaf" in cited_ids,
        speech_contains_post="运行岗" in (body.get("speech") or ""),
    ))

    http_status, body = _post(client, "out-of-scope", "answer", "这边漏了")
    records.append(_record("out_of_scope", http_status, body))

    http_status, body = _post(client, "not-found", "answer", "有没有泄漏事故案例")
    records.append(_record("not_found", http_status, body))

    def broken(*_args: object, **_kwargs: object) -> list[dict]:
        raise RuntimeError("password secret")

    with patch("app.retrieval.search_keywords", side_effect=broken):
        http_status, body = _post(client, "dependency", "answer", "泄漏后怎么处置")
    rendered = json.dumps(body, ensure_ascii=False)
    records.append(_record("dependency_failure", http_status, body, secret_leaked="secret" in rendered))

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps({"endpoint": ENDPOINT, "cases": records}, ensure_ascii=False, indent=2), encoding="utf-8")

    checks = [
        answered["http_status"] == 200,
        answered["status"] == "completed",
        answered["answer_status"] == "answered",
        answered["task_id"] == "brain-answered",
        answered["citation_count"] >= 1,
        answered["quotes_match_kingbase"] is True,
        answered["locator"] == "第二十三条",
        "应当" in (answered["quote"] or ""),
        records[1]["http_status"] == 200,
        records[1]["answer_status"] == "answered",
        records[1]["ontology_ran"] is True,
        records[1]["called_remote"] is False,
        records[1]["supplied_leaf_cited"] is False,
        records[1]["speech_contains_post"] is False,
        records[1]["quotes_match_kingbase"] is True,
        records[2]["http_status"] == 200,
        records[2]["answer_status"] == "out_of_scope",
        records[2]["suggest_intent"] == "emergency",
        records[2]["citation_count"] == 0,
        records[2]["speech"] == "这个问题交给应急处置。",
        records[3]["http_status"] == 200,
        records[3]["answer_status"] == "not_found",
        records[3]["citation_count"] == 0,
        records[3]["speech"] == "库中没有对应案例。",
        records[4]["http_status"] == 503,
        records[4]["status"] == "failed",
        records[4]["error"] == "kingbase_unavailable",
        records[4]["task_id"] == "brain-dependency",
        records[4]["secret_leaked"] is False,
        records[4]["speech"] == "知识库暂时不可用。",
    ]
    print(json.dumps({
        "output": str(OUTPUT.relative_to(ROOT)),
        "passed": all(checks),
        "cases": [
            {key: item[key] for key in ("case", "http_status", "status", "answer_status", "locator", "error")}
            for item in records
        ],
    }, ensure_ascii=False, indent=2))
    return 0 if all(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())

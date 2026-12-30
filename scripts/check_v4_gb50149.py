"""Read-only GB50149 or legacy smoke test. Run with python -m scripts.check_v4_gb50149."""

import argparse
import hashlib
from pathlib import Path
import json
import os
from unittest.mock import patch

import numpy as np
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pymilvus import MilvusClient

from app.a2a.channel_mapper import _answer_blocks
from app.config import load_settings
from app.conclude import conclusion_supported
from app.db_connection import connect_kingbase
from app.db_schema import OPENGAUSS_SCHEMA
from app.knowledge_routes import router
from app.storage_mapping import MILVUS_COLLECTION
from scripts.v4_figures import read_figures
from scripts.v4_vectors import verify_leaf_ids


def reconcile(v4):
    expected = 2 if v4 else 903
    settings = load_settings()
    client = MilvusClient(uri=settings.milvus_uri, token=settings.milvus_token or None)
    print("verified leaf_ids", verify_leaf_ids(client, MILVUS_COLLECTION))
    vectors = client.query(MILVUS_COLLECTION, filter="", limit=5000,
                           output_fields=["leaf_id", "vector"], consistency_level="Strong")
    vectors.sort(key=lambda row: row["leaf_id"])
    with connect_kingbase() as db:
        leaves = db.execute(f"SELECT * FROM {OPENGAUSS_SCHEMA}.kb_leaf ORDER BY leaf_id").fetchall()
        ids = [row["leaf_id"] for row in leaves]
        assert len(ids) == expected and ids == [row["leaf_id"] for row in vectors]
        if v4:
            for table in ("kb_leaf_zh_doc", "kb_leaf_bm25_stat", "kb_leaf_bm25_posting"):
                rows = db.execute(f"SELECT DISTINCT leaf_id FROM safeqa_v4.{table}").fetchall()
                assert {row["leaf_id"] for row in rows} == set(ids)
            for table, count in (("kb_chunk_raw", 4), ("kb_chunk_leaf_map", 4), ("kb_figure_assets", 2)):
                assert db.execute(f"SELECT count(*) AS n FROM safeqa_v4.{table}").fetchone()["n"] == count
    payload = json.dumps(leaves, sort_keys=True, default=str).encode()
    digest = hashlib.sha256()
    for row in vectors:
        digest.update(row["leaf_id"].encode())
        digest.update(np.asarray(row["vector"], dtype="<f4").tobytes())
    print(OPENGAUSS_SCHEMA, len(ids), len(vectors), hashlib.sha256(payload).hexdigest(), digest.hexdigest())


def check_api(v4):
    app = FastAPI()
    app.include_router(router)
    query = "GB 50149-2010 第3.2.5条母线弯制应符合哪些规定？" if v4 else "发生泄漏后如何处置？"
    request = {"query": query, "limit": 1}
    messages = []
    conclusion = "直径为30及其以下的棒形母线最小弯曲半径为150。"

    def capture(prompt):
        messages.extend(prompt)
        return conclusion

    with TestClient(app) as client:
        search = client.post("/v1/knowledge/search", json=request)
        assert search.status_code == 200
        hits = search.json()
        assert hits["keyword"] and hits["vector"]
        with patch("app.conclude.configured_conclude", return_value=capture if v4 else None):
            response = client.post("/v1/knowledge/query", json=request)
    assert response.status_code == 200
    result = response.json()
    output = result["output"]
    assert result["status"] == "completed" and output["answer_status"] == "answered"
    blocks = [block.type for block in _answer_blocks(result)]
    print("HTTP", search.status_code, response.status_code, output["answer_status"], blocks)
    if not v4:
        assert "related_tables" not in output and "related_figures" not in output
        return
    citations = output["citations"]
    assert len(citations) == 1 and citations[0]["locator"] == "3.2.5"
    assert all(hits[path][0]["leaf_id"] == citations[0]["leaf_id"] for path in ("keyword", "vector"))
    tables = output["related_tables"]
    figures = output["related_figures"]
    assert [row["chunk_id"] for row in tables] == ["BZGF-9999#0004"]
    assert [(row["chunk_id"], row["part"], row["parts"]) for row in figures] == [
        ("BZGF-9999#0002", 1, 2), ("BZGF-9999#0003", 2, 2),
    ]
    assert all(isinstance(message["content"], str) for message in messages)
    prompt = messages[-1]["content"]
    for figure in figures:
        for image in figure["images"]:
            assert image["file"] not in prompt and image["sha256"] not in prompt
    assert tables[0]["prompt_included"]
    assert tables[0]["text"] in prompt and output["conclusion"] == conclusion
    assert not conclusion_supported(conclusion, citations)
    assert not conclusion_supported("半径123456", citations, tables=[tables[0]["text"]])
    assert blocks == ["text", "quote"]
    print("3.2.5 -> #0004 + #0002/#0003, text-only conclusion callback verified")


if __name__ == "__main__":
    pair = (OPENGAUSS_SCHEMA, MILVUS_COLLECTION)
    if pair not in {("safeqa_v4", "clause_chunks_v4"), ("safeqa", "clause_chunks_eval")}:
        raise SystemExit("Set the matching v4 or legacy schema and collection")
    os.environ["L2_PLANNER_ENABLED"] = "false"
    v4 = OPENGAUSS_SCHEMA == "safeqa_v4"
    parser = argparse.ArgumentParser()
    parser.add_argument("--figures", type=Path)
    parser.add_argument("--figures-root", type=Path)
    args = parser.parse_args()
    if args.figures_root and not args.figures:
        parser.error("--figures-root requires --figures")
    if args.figures:
        figures = read_figures(args.figures, args.figures_root)
        assert set(figures) == {"BZGF-9999#0002", "BZGF-9999#0003"}
        print("verified disk figures", len(figures))
    reconcile(v4)
    check_api(v4)

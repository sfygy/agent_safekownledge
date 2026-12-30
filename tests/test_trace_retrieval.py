"""Offline tests for LNG-137: run the real graph with local search doubles."""

from types import SimpleNamespace

import pytest

from app import retrieval
from app.query import classify_query, merge_hits, preflight_query, select_citations
from scripts.trace_retrieval import cases, fresh, trace
from tests.test_query import leaf


@pytest.mark.parametrize("text,route", [
    ("哪个政府部门负责定期统计分析生产安全事故？", "knowledge"),
    ("法规规定政府事故统计部门有哪些职责？", "knowledge"),
    ("事故统计上报的条款有哪些？", "knowledge"),
    ("统计本月多少吨", "realtime_query"),
    ("现在压力多少", "realtime_query"),
    ("统计未关闭的工单", "realtime_query"),
    ("按规定统计本月事故", "realtime_query"),
    ("按规定统计发生了几起事故", "realtime_query"),
    ("统计接收站运行数据", "realtime_query"),
    ("请远程关闭阀门", "equipment_control"),
    ("请关闭阀门并查看统计规定", "equipment_control"),
    ("有人受伤，请统计本月事故", "emergency"),
])
def test_scope(text, route):
    assert classify_query(text).scope == ("knowledge_qa" if route == "knowledge" else route)
    assert preflight_query(text).route == route


def test_trace_numeric_consensus(monkeypatch):
    monkeypatch.setenv("LNG_FUSION_MODE", "rrf")
    monkeypatch.setenv("LNG_VECTOR_GATE_MODE", "threshold")
    monkeypatch.setenv("LNG_VECTOR_MIN_SCORE", "0.75")
    leader = leaf(leaf_id="leader", text="装置由储罐和泵组成。")
    other = leaf(leaf_id="other", text="每隔3年检查。")
    weak = leaf(leaf_id="weak", score=0.74)
    edge = leaf(leaf_id="edge", score=0.75)
    monkeypatch.setattr(retrieval, "search_keywords", lambda query, limit: [leader, other])
    monkeypatch.setattr(retrieval, "search_vectors", lambda query, limit: [leader, edge, weak])
    settings = SimpleNamespace(l2_planner_enabled=False, l2_executor_enabled=False)
    row = trace("sample", "装置由哪几个部分组成？", "leader", settings)
    step, = row["steps"]
    assert step["admitted"] == ["leader", "edge"]
    assert step["numbered"] == ["other"]
    assert step["filtered_rrf"][0] == step["competitive"][0] == "leader"
    assert row["rank"] == 1
    blocked = trace("manual", "统计本月用量", None, settings)
    assert not blocked["steps"] and blocked["route"] == "realtime_query"


def test_numeric_preserves_complete_limits_and_rejects_single_path():
    plain = leaf(leaf_id="plain", text="应保持通风。")
    limit = leaf(leaf_id="limit", text="每3年检查。")
    hits = merge_hits([plain, limit], [limit, plain])
    assert [row["leaf_id"] for row in select_citations(hits, "数值参数类", 5)] == ["limit"]
    limit.update(limit_value="3", limit_condition="使用中", limit_unit="年")
    hits = merge_hits([plain, limit], [plain])
    assert [row["leaf_id"] for row in select_citations(hits, "数值参数类", 5)] == ["limit"]


@pytest.mark.parametrize("name,field,count", [
    ("干净问题表v1/clean_single_turn.jsonl", "question", 432),
    ("口语改写100题/colloquial_100.jsonl", "colloquial_question", 100),
])
def test_input_and_selection(name, field, count):
    import json

    path = fresh.ROOT / "docs/architecture/评测/基准" / name
    rows = list(cases(path, []))
    assert len(rows) == count
    first = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
    assert list(cases(path, [first["question_id"]])) == [
        (first["question_id"], first[field], first["gold_leaf_id"])
    ]


def test_miss_metrics_include_zero_and_nearest_rank():
    from scripts.trace_retrieval import metrics

    scores = metrics([1, None, 2, 5], [40, 30, 20, 10])
    assert scores == {"n": 4, "hit@1": 1, "hit@3": 2, "hit@5": 3, "mrr@5": 0.425,
                      "p50_ms": 25, "p95_ms": 40}


def test_miss_stages():
    from scripts.trace_retrieval import locate

    step = dict(keyword=["a", "b", "c"], vector=["d"], merged=["a", "b", "c"],
                filtered_rrf=["b", "c"], competitive=["c"], chosen=[])
    assert locate(step, "missing") == "recall"
    assert locate(step, "d") == "vector_gate"
    assert locate(step, "a") == "selection_filter"
    assert locate(step, "b") == "competitive"
    assert locate(step, "c") == "top_k"

from unittest.mock import MagicMock

import pytest

from app import v4_sidecar
from app.a2a.channel_mapper import _answer_blocks
from app.citations import _citation, compose_speech
from app.configs.v4_ingest import load_rules
from app.conclude import attach_conclusion, conclusion_supported
from app.keyword_modes.filters import LAYER1_PREDICATE, resolve_filter
from scripts import ingest_v4_chunks
from scripts.v4_chunks import Chunk


def hit(**fields):
    return dict(leaf_id="a", doc_name="制度.pdf", level="公司级", text="检查压力表。",
                has_v4_map=True, heading_path=["制度", "消防"], **fields)


def test_missing_locator_warning_and_no_internal_key(caplog, monkeypatch):
    key = "GLZD-294#0003"
    chunk = Chunk(chunk_id=key, doc_id="GLZD-294", source_file="制度.pdf", text="检查压力表。",
                  heading_path=["制度", "消防"], block_type="clause")
    monkeypatch.setattr(ingest_v4_chunks, "OPENGAUSS_SCHEMA", "safeqa_v4")
    monkeypatch.setattr("scripts.load_kb_leaves.OPENGAUSS_SCHEMA", "safeqa_v4")
    connection = MagicMock()
    connection.execute.return_value.fetchall.return_value = [{"table_name": "kb_chunk_leaf_map"}]
    result = ingest_v4_chunks.ingest(connection, [chunk])
    writes = connection.cursor.return_value.__enter__.return_value.executemany.call_args_list
    assert writes[2].args[1][0][4] == key
    assert writes[3].args[1][0][2] == ""
    assert result["missing_locator_warnings"] == 1
    assert all(value in caplog.text for value in (key, "doc_id", "制度.pdf", "clause", "消防", "WARNING"))
    row = hit(locator=key, raw_locator="", page_no=0)
    speech = compose_speech([row], [])
    citation = _citation(row)
    assert citation["locator"] == ""
    assert key not in speech and key not in str(citation)
    for item in (citation, dict(citation, locator=key)):
        block = _answer_blocks({"speech": speech, "output": {"citations": [item]}})[-1]
        assert block.content == row["text"]
        assert block.citation == "出处：《制度.pdf》消防"


def test_display_and_legacy():
    row = hit(locator="第二条#p2", raw_locator="第二条", page_no=8)
    assert compose_speech([row], []).endswith("《制度.pdf》消防 · 第二条 · 第8页。")
    assert "#p2" not in str(_citation(row))
    row["has_v4_map"] = False
    assert _citation(row)["locator"] == "第二条#p2"


def test_parent_chain_and_budget():
    def node(key, parent, doc="d"):
        return dict(chunk_id=key, doc_id=doc, parent_id=parent, text=key)

    roots = [node("one", "mid"), node("two", "mid"), node("three", "wrong")]
    connection = MagicMock()
    connection.execute.return_value.fetchall.return_value = [
        node("mid", "top"), node("top", "mid"), node("wrong", None, "other")
    ]
    rules = load_rules()
    assert v4_sidecar.parent_texts(connection, roots, rules) == ["mid", "top"]
    rules.parent_max_depth = 1
    assert v4_sidecar.parent_texts(connection, roots, rules) == ["mid"]
    rules.parent_total_char_budget = 2
    assert v4_sidecar.parent_texts(connection, roots, rules) == ["mi"]


def test_parent_support(monkeypatch):
    parents = ["第二十四条 温度达到35度必须巡查。", "严禁停用。"]
    monkeypatch.setattr("app.conclude.selected_context", lambda *args, **kwargs: parents)
    citation = _citation(hit(locator="内部", raw_locator="（二）"))
    result = {"status": "completed", "speech": "检查压力表。",
              "output": {"answer_status": "answered", "citations": [citation]}}
    complete = MagicMock(return_value="第二十四条要求35度必须巡查，严禁停用。")
    answer = attach_conclusion(result, "如何巡查", complete)
    assert parents[0] in complete.call_args.args[0][1]["content"]
    assert answer["output"]["conclusion"] == complete.return_value
    assert answer["output"]["citations"] == [citation]
    for invented in ("3度", "36度", "第二十五条", "应当停用"):
        assert not conclusion_supported(invented, [citation], parents)


def test_legacy_detection_cache(monkeypatch):
    monkeypatch.setattr(v4_sidecar, "_presence", {})
    connection = MagicMock()
    connection.execute.return_value.fetchone.return_value = {"available": False}
    for _ in range(2):
        v4_sidecar.enrich(connection, [{"leaf_id": "a"}])
    connection.execute.assert_called_once()
    assert "pg_namespace" in connection.execute.call_args.args[0]


def test_allowed_statuses():
    assert "待确认" in LAYER1_PREDICATE and "废止" not in LAYER1_PREDICATE
    assert resolve_filter("检查压力表").valid is None
    assert resolve_filter("待确认文件").valid == "待确认"
    assert resolve_filter("现行文件").valid == "现行"
    rules = load_rules().model_dump()
    rules["allowed_retrieval_valid_statuses"] = ["废止"]
    with pytest.raises(ValueError):
        type(load_rules()).model_validate(rules)

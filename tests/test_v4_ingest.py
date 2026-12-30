import json
from types import SimpleNamespace

import pytest

from app.configs.v4_ingest import load_rules
from scripts.ingest_v4_chunks import documents, read_chunks
from scripts.v4_chunks import Chunk, route
from scripts.v4_vectors import audit_tokens


def sample():
    def row(key, **values):
        record = dict(chunk_id=key, doc_id="GLZD-1057", source_file="合成制度.pdf",
                      text="合成验证条文", block_type="clause", status="现行", locator=key,
                      heading_path=["合成制度.pdf", "总则"])
        return {**record, **values}

    return [
        row("old", doc_id="GLZD-117", status="已作废"),
        row("obsolete", status="废止"),
        row("root"), row("middle", parent_id="root"),
        row("item", parent_id="middle", locator="第二条", page_no=8,
            heading_path=" 合成制度.pdf > 总则 >> 第二条 ", business_domains="运营"),
        row("item2", locator="第二条"), row("item3", locator="第二条"),
        row("body"), row("example", block_type="example", parent_id="body"),
        row("blocked", citable_as_source=False),
        row("long", text="甲" * 530, block_type="definition"),
        row("near", text="甲" * 503, heading_path=None),
        *[row(f"pending{i}", status=status, citable_as_source=False)
          for i, status in enumerate(["待确认", "待核实", "修订中", "", None])],
        *[row(kind, block_type=kind, status="待确认") for kind in (
            "appendix_informative", "drawing_index", "image_index", "slide_section", "skeleton_section"
        )],
    ]


def test_import(tmp_path):
    path = tmp_path / "sample.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in sample()), encoding="utf8")
    chunks = read_chunks(path)
    rules = load_rules()
    leaves, mappings = route(chunks, rules)
    assert route(chunks, rules) == (leaves, mappings)
    assert len(leaves) == 11
    assert all(len(row) == 23 for row in leaves)
    assert len({row["leaf_id"] for row in leaves}) == 11
    assert [r["locator"] for r in leaves[:3]] == ["第二条", "第二条#p2", "第二条#p3"]
    assert [r["raw_locator"] for r in mappings[4:7]] == ["第二条"] * 3
    assert leaves[0]["title_name"] == "总则 / 第二条"
    assert chunks[4].business_domains == ["运营"]
    assert leaves[3]["locator"] == "body"
    assert leaves[4]["leaf_type"] == "definition"
    assert all(r["valid"] == "待确认" for r in leaves[-5:])
    assert all(c.citable_as_source is False for c in chunks[12:17])
    assert [r["mapping_status"] for r in mappings[:4]] == ["skipped_abolished"]*2 + ["skipped_parent_only"]*2
    assert all(mappings[i]["mapping_status"] == "skipped_non_citable" for i in (8, 9, *range(17, 22)))
    docs = list(documents(chunks, rules))
    assert [d["page_count"] for d in docs] == [0, 8]
    assert docs == list(reversed(list(documents(chunks[::-1], rules))))


@pytest.mark.parametrize("field", ["chunk_id", "doc_id", "source_file", "text", "block_type"])
def test_blank(field):
    with pytest.raises(ValueError):
        Chunk(**{**sample()[0], field: " "})


@pytest.mark.parametrize("parent", ["missing", "old", "item"])
def test_invalid_parent(parent):
    rows = sample()
    rows[2]["parent_id"] = parent
    with pytest.raises(ValueError):
        route([Chunk(**row) for row in rows], load_rules())


def test_token_limits(capsys):
    tokenizer = SimpleNamespace(encode=lambda text, **kwargs: list(text))
    records = [dict(leaf_id=str(n), locator="第二条") for n in (500, 501, 512, 513)]
    audit_tokens(tokenizer, records, ["甲" * int(r["leaf_id"]) for r in records])
    reports = [json.loads(line) for line in capsys.readouterr().err.splitlines()]
    assert [r["tokens"] for r in reports] == [501, 512, 513]
    assert [r["warning"] for r in reports] == ["near_limit", "near_limit", "truncation"]


def test_ingest_writes_full_batch_only_in_v4(monkeypatch):
    from unittest.mock import MagicMock
    from scripts import ingest_v4_chunks as loader

    connection = MagicMock()
    connection.execute.return_value.fetchall.return_value = [{"table_name": "kb_chunk_leaf_map"}]
    chunks = [Chunk(**row) for row in sample()]
    monkeypatch.setattr(loader, "OPENGAUSS_SCHEMA", "safeqa")
    with pytest.raises(ValueError, match="safeqa_v4"):
        loader.ingest(connection, chunks)
    connection.execute.assert_not_called()
    monkeypatch.setattr(loader, "OPENGAUSS_SCHEMA", "safeqa_v4")
    monkeypatch.setattr("scripts.load_kb_leaves.OPENGAUSS_SCHEMA", "safeqa_v4")
    summary = loader.ingest(connection, chunks)
    assert summary["mapping_status"]["mapped"] == 11
    assert "safeqa_v4.kb_chunk_raw" in connection.execute.call_args.args[0]
    writes = connection.cursor.return_value.__enter__.return_value.executemany.call_args_list
    assert [len(call.args[1]) for call in writes] == [2, 22, 11, 22]
    assert [len(call.args[1][0]) for call in writes] == [6, 28, 23, 6]
    assert "%s::jsonb" in writes[2].args[0]


def test_reserved_locators_and_rule_override():
    rows = sample()
    rows[7]["locator"] = "第二条#p2"
    rows[7]["block_type"] = "new_type"
    rules = load_rules()
    rules.ignore_derived_false_for_non_active = False
    leaves, _ = route([Chunk(**r) for r in rows], rules)
    assert len(leaves) == 6
    assert [leaf["locator"] for leaf in leaves[:4]] == ["第二条", "第二条#p3", "第二条#p4", "第二条#p2"]
    assert leaves[3]["leaf_type"] == "clause"


def test_reject_invalid_rules():
    rules = load_rules()
    for patch in ({"embed_token_warn_limit": 512}, {"default_question_types": ["invalid"]}):
        with pytest.raises(ValueError):
            type(rules).model_validate({**rules.model_dump(), **patch})


def test_vector_targets_must_be_paired(monkeypatch):
    from scripts import v4_vectors

    monkeypatch.setattr(v4_vectors, "OPENGAUSS_SCHEMA", "safeqa_v4")
    with pytest.raises(SystemExit, match="together"):
        v4_vectors.read_v4_leaves("clause_chunks_eval")

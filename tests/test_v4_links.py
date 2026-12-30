"""Contracts for the optional 004 extension."""

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from app import v4_sidecar
from app.configs.v4_ingest import load_rules
from app.conclude import attach_conclusion, conclusion_supported
from scripts.ingest_v4_chunks import read_chunks
from scripts.v4_chunks import Chunk
from scripts.v4_figures import figure_rows, read_figures, warn_dangling


BASE = dict(chunk_id="c", doc_id="d", source_file="file", text="正文", block_type="clause")
IMAGE = dict(file="figures/a.jpg", page_no=1, caption="图片", sha256="a" * 64)
FIGURE = dict(chunk_id="f", figure_number="1", title="图题", part=1, parts=2, images=[IMAGE])


@pytest.mark.parametrize("array", [True, False])
@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig"])
def test_normalize_input(tmp_path, array, encoding):
    rows = [BASE, dict(BASE, chunk_id="b", locator=None, page_no="24", ledger_row="9999",
                       citable_as_source="false", related_table_ids=[" t ", "", "b", "t"],
                       related_figure_ids=None)]
    path = tmp_path / "chunks"
    path.write_text(json.dumps(rows, indent=2) if array else "\n".join(map(json.dumps, rows)), encoding)
    first, second = read_chunks(path)
    assert first.related_table_ids == first.related_figure_ids == second.related_figure_ids == []
    assert second.related_table_ids == ["t", "b"]
    assert (second.page_no, second.ledger_row, second.locator) == (24, 9999, "")
    assert second.citable_as_source is False
    assert Chunk(**BASE, citable_as_source="true").citable_as_source is True


@pytest.mark.parametrize("bad", [
    dict(page_no="abc"), dict(page_no=True), dict(ledger_row="3.1"), dict(citable_as_source="yes"),
    dict(related_table_ids="t"), dict(related_figure_ids=[1]), dict(locator=False),
])
def test_bad_chunk(bad):
    with pytest.raises(ValueError):
        Chunk(**BASE, **bad)


def assets(tmp_path, **patch):
    path = tmp_path / "figures.json"
    path.write_text(json.dumps({"f": FIGURE, "g": dict(FIGURE, **{"chunk_id": "g", "part": 2, **patch})}),
                    "utf-8-sig")
    chunks = [Chunk(**dict(BASE, chunk_id=k, block_type="image_index")) for k in ("f", "g")]
    return figure_rows(chunks, read_figures(path))


@pytest.mark.parametrize("bad", [
    dict(part=0), dict(part=3), dict(part=1), dict(parts=3), dict(chunk_id="wrong"),
    dict(images=[]), dict(images=[dict(IMAGE, sha256="bad")]), dict(images=[dict(IMAGE, file="../secret")]),
    dict(images=[dict(IMAGE, file="https://example.org/a")]), dict(images=[dict(IMAGE, page_no=0)]),
])
def test_bad_asset(tmp_path, bad):
    with pytest.raises(ValueError):
        assets(tmp_path, **bad)


def test_dangling(tmp_path, caplog):
    rows = assets(tmp_path)
    assert json.loads(rows[0]["images"]) == [IMAGE]
    warn_dangling([Chunk(**BASE, related_table_ids=["t"], related_figure_ids=["f", "missing"])], rows)
    assert len(caplog.records) == 2
    assert "target=t" in caplog.text and "target=missing" in caplog.text


def test_whole_tables_only():
    roots = [dict(BASE, related_table_ids=["c", "x", "a", "b", "a", "z"])] * 2
    db = MagicMock()
    db.execute.return_value.fetchall.return_value = [
        dict(doc_id="other" if key == "x" else "d", chunk_id=key, text=key * 2) for key in "cbaxz"
    ]
    rules = load_rules()
    rules.table_total_char_budget = 5
    assert [r["chunk_id"] for r in v4_sidecar.related_tables(db, roots, rules)] == ["a", "b"]
    assert db.execute.call_args.args[1][0] == ["x", "a", "b", "z"]
    rules.table_max_count = 1
    assert len(v4_sidecar.related_tables(db, roots, rules)) == 1


@pytest.mark.parametrize("ready", [False, True])
@pytest.mark.parametrize("model", [False, True])
def test_answer_boundary(monkeypatch, ready, model):
    db = MagicMock()
    monkeypatch.setattr("app.retrieval.connect_kingbase", lambda: db)
    cursor = db.__enter__.return_value.execute.return_value
    cursor.fetchone.return_value = {"ready": ready}
    root = dict(BASE, leaf_id="l", parent_id=None, related_table_ids=["t"], related_figure_ids=["f", "f"])
    table = dict(doc_id="d", chunk_id="t", text="半径150")
    figure = dict(FIGURE, doc_id="d")
    cursor.fetchall.side_effect = [[root], [table], [figure, dict(figure, doc_id="other")]]
    citation = dict(leaf_id="l", has_v4_map=True, quote="正文")
    result = dict(status="completed", output=dict(citations=[citation], answer_status="answered"))
    complete = MagicMock(return_value="半径150")
    output = attach_conclusion(result, "问题", complete if model else None)["output"]
    assert ("conclusion" in output) == (ready and model)
    if ready:
        assert output["related_tables"] == [table]
        assert output["related_figures"] == [figure]
    else:
        assert "related_tables" not in output
        assert cursor.fetchall.call_count == 1
    if model:
        prompt = str(complete.call_args)
        assert ("半径150" in prompt) == ready
        assert "figures/" not in prompt and "图题" not in prompt
    assert not conclusion_supported("半径151", [citation], tables=[table["text"]])


def test_004_parity():
    sql = Path(__file__).resolve().parents[1] / "sql"
    migration = (sql / "migrations/004_v4_table_figure_links.sql").read_text("utf8")
    site = (sql / "opengauss_safeqa.sql").read_text("utf8")
    assert migration.replace("kb.", "safeqa.") in site
    assert migration.split("GRANT")[0].strip() in (sql / "kb_leaf.sql").read_text("utf8")
    assert migration.count("text[] NOT NULL DEFAULT ARRAY[]::text[]") == 2
    assert "idx_kb_figure_assets_doc_id" in migration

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
    (tmp_path / "figures").mkdir()
    (tmp_path / IMAGE["file"]).write_bytes(b"image")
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
    rules.max_table_prompt_chars = 5
    tables = v4_sidecar.related_tables(db, roots, rules)
    assert [r["chunk_id"] for r in tables] == ["a", "b", "z"]
    assert [r["prompt_included"] for r in tables] == [True, True, False]
    assert db.execute.call_args.args[1][0] == ["x", "a", "b", "z"]
    rules.table_max_count = 1
    assert len(v4_sidecar.related_tables(db, roots, rules)) == 1


@pytest.mark.parametrize("size", [3000, 3001, 100000])
@pytest.mark.parametrize("ready", [False, True])
@pytest.mark.parametrize("model", [False, True])
def test_answer_boundary(monkeypatch, ready, model, size, caplog):
    db = MagicMock()
    monkeypatch.setattr("app.retrieval.connect_kingbase", lambda: db)
    cursor = db.__enter__.return_value.execute.return_value
    cursor.fetchone.return_value = {"ready": ready}
    root = dict(BASE, leaf_id="l", parent_id=None, related_table_ids=["t"], related_figure_ids=["f", "f"])
    table = dict(doc_id="d", chunk_id="t", text="半径150".ljust(size, "甲"))
    figure = dict(FIGURE, doc_id="d")
    cursor.fetchall.side_effect = [[root], [table], [figure, dict(figure, doc_id="other")]]
    citation = dict(leaf_id="l", has_v4_map=True, quote="正文")
    result = dict(status="completed", output=dict(citations=[citation], answer_status="answered"))
    complete = MagicMock(return_value="半径150")
    output = attach_conclusion(result, "问题", complete if model else None)["output"]
    included = ready and model and size <= 3000
    assert ("conclusion" in output) == included
    assert ("table_prompt_budget_exceeded" in caplog.text) == (ready and model and size > 3000)
    if ready:
        assert output["related_tables"] == [dict(table, prompt_included=included)]
        assert output["related_figures"] == [figure]
    else:
        assert "related_tables" not in output
        assert cursor.fetchall.call_count == 1
    if model:
        prompt = str(complete.call_args)
        assert ("半径150" in prompt) == included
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


@pytest.mark.parametrize("file", ["missing.jpg", "folder", "../outside.jpg", "/tmp/img", r"C:\img.jpg"])
def test_invalid_disk_assets_precede_connection(tmp_path, monkeypatch, file):
    from scripts import ingest_v4_chunks as loader

    (tmp_path / "folder").mkdir()
    chunks = tmp_path / "chunks.json"
    chunks.write_text(json.dumps([BASE]))
    path = tmp_path / "figures.json"
    path.write_text(json.dumps({"f": dict(FIGURE, images=[dict(IMAGE, file=file)])}))
    connect = MagicMock()
    monkeypatch.setattr(loader, "connect_kingbase", connect)
    monkeypatch.setattr("sys.argv", ["load", "--jsonl", str(chunks), "--figures", str(path)])
    with pytest.raises(ValueError):
        loader.main()
    connect.assert_not_called()


def test_image_root_override_and_reload(tmp_path, monkeypatch):
    from scripts import ingest_v4_chunks as loader

    root = tmp_path / "assets"
    (root / "figures").mkdir(parents=True)
    (root / IMAGE["file"]).write_bytes(b"image")
    path = tmp_path / "figures.json"
    path.write_text(json.dumps({"f": FIGURE}))
    with pytest.raises(ValueError):
        read_figures(path)
    figures = read_figures(path, root)
    monkeypatch.setattr(loader, "OPENGAUSS_SCHEMA", "safeqa_v4")
    monkeypatch.setattr("scripts.load_kb_leaves.OPENGAUSS_SCHEMA", "safeqa_v4")
    db = MagicMock()
    db.execute.return_value.fetchall.return_value = [("kb_chunk_leaf_map",), ("kb_figure_assets",)]
    stored = []

    def execute(sql, *args):
        if sql.startswith("TRUNCATE"):
            assert "safeqa_v4.kb_figure_assets" in sql and "CASCADE" not in sql
            stored.clear()
        return db.execute.return_value

    def insert(sql, rows):
        if "kb_figure_assets" in sql:
            stored.extend(rows)

    db.execute.side_effect = execute
    db.cursor.return_value.__enter__.return_value.executemany.side_effect = insert
    image = Chunk(**dict(BASE, chunk_id="f", block_type="image_index"))
    loader.ingest(db, [Chunk(**BASE), image], figures)
    assert len(stored) == 1
    loader.ingest(db, [Chunk(**BASE)])
    assert stored == []

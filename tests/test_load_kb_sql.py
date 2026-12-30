"""SQL splitting used by the direct Kingbase loader."""

from scripts.load_kb_leaves import _data_statements, _split_sql


def test_split_sql_keeps_semicolon_inside_quotes() -> None:
    statements = _split_sql("INSERT INTO t VALUES ('a;b'); SELECT 1;")

    assert statements == ["INSERT INTO t VALUES ('a;b')", "SELECT 1"]


def test_split_sql_keeps_comments() -> None:
    statements = _split_sql("-- comment;\nCREATE TABLE t (id int);\n")

    assert statements == ["-- comment;\nCREATE TABLE t (id int)"]


def test_data_statements_include_one_insert_per_leaf() -> None:
    manifest = {
        "source_pdf": {
            "doc_id": "doc-1",
            "doc_name": "细则",
            "level": "集团级",
            "valid": "现行",
            "sha256": "a" * 64,
            "pages": 1,
        }
    }
    record = {
        "leaf_id": "leaf-1",
        "doc_id": "doc-1",
        "doc_name": "细则",
        "title_name": "第一章",
        "locator": "第一条",
        "leaf_type": "clause",
        "question_types": ["处置"],
        "text": "先关阀；再上报",
        "keywords": ["泄漏"],
        "obligation": "必须",
        "limit_name": None,
        "limit_value": None,
        "limit_unit": None,
        "limit_condition": None,
        "work_type": [],
        "post": [],
        "equipment_type": [],
        "area": [],
        "hazard": [],
        "safety_topic": [],
        "level": "集团级",
        "valid": "现行",
        "ontology_refs": [],
    }

    statements = _data_statements([record], manifest)

    assert statements[0].startswith("TRUNCATE")
    assert len(statements) == 4
    assert "先关阀；再上报" in statements[-1]
    assert ";" not in statements[-1]


def test_explicit_reload_tables():
    from unittest.mock import Mock
    from scripts.load_kb_leaves import reload_sql

    connection = Mock()
    installed = [("kb_chunk_raw",), ("kb_chunk_leaf_map",), ("kb_figure_assets",)]
    for exists in (False, True):
        connection.execute.return_value.fetchall.return_value = installed if exists else []
        sql = reload_sql(connection)
        assert ("kb_chunk_leaf_map" in sql) == exists
        assert "CASCADE" not in sql
        assert sql.count(",") == 2 + 2 * int(exists)
        assert ("kb_figure_assets" in sql) == exists
    connection.execute.return_value.fetchall.return_value = installed[:2]
    transition = reload_sql(connection, include_raw=True)
    assert "kb_chunk_raw" in transition and "kb_chunk_leaf_map" in transition
    assert "kb_figure_assets" not in transition

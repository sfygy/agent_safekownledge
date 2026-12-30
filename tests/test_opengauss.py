"""Offline coverage for the site driver and schema, without a live DSN."""

import json
import os
import runpy
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from app.a2a.store import PostgresTaskStore
from app.db_schema import schema_name, validate_leaf_text
from app.ingest import plan_ingest
from app.ingest_store import insert_batch
from scripts.load_guards import guard_kingbase_load

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("value", ["", "a.b", "A", "0x", "kb;drop", "kb ", "a\n", "中文"])
def test_schema_rejects_invalid_identifiers(monkeypatch, value):
    monkeypatch.setenv("OPENGAUSS_SCHEMA", value)
    with pytest.raises(ValueError):
        schema_name("OPENGAUSS_SCHEMA", "kb")


def test_site_task_store(monkeypatch):
    connection = MagicMock()
    monkeypatch.setenv("A2A_OPENGAUSS_SCHEMA", "safeqa")
    with PostgresTaskStore("fake", connect=lambda _: connection) as store:
        sql = store._sql("FROM {tasks} JOIN {messages} JOIN {artifacts} WHERE id = ?")
        assert sql == "FROM safeqa.a2a_tasks JOIN safeqa.a2a_messages JOIN safeqa.a2a_artifacts WHERE id = %s"
        with pytest.raises(ValueError, match="artifact_id"):
            store._insert_artifact("task", {"artifactId": "", "parts": []})
    statements = [call.args[0].strip().upper() for call in connection.execute.call_args_list]
    assert all(sql.startswith(("SELECT", "SET")) for sql in statements)
    connection.execute.return_value.fetchone.return_value = None
    with pytest.raises(RuntimeError, match="Missing session index"):
        PostgresTaskStore("fake", connect=lambda _: connection)
    monkeypatch.setenv("A2A_OPENGAUSS_SCHEMA", "x;drop")
    with pytest.raises(ValueError):
        PostgresTaskStore("fake", connect=lambda _: pytest.fail("connected before validation"))


def test_site_ddl():
    ddl = (ROOT / "sql/opengauss_safeqa.sql").read_text(encoding="utf-8")
    assert ddl.count("CREATE TABLE IF NOT EXISTS safeqa.") == 13
    assert ddl.count("CREATE INDEX safeqa.") == 13
    assert ddl.count("CREATE OR REPLACE VIEW safeqa.") == 1
    assert "EXCEPTION WHEN insufficient_privilege" in ddl
    assert "pg_get_serial_sequence('safeqa.a2a_messages', 'seq')" in ddl
    assert "safeqa.a2a_messages_seq_seq" not in ddl
    assert "kb_reader" not in ddl and "safeqa_app" not in ddl
    assert ddl.count("REFERENCES safeqa.a2a_tasks") == 2
    assert "CREATE INDEX safeqa.idx_a2a_messages_task_seq ON safeqa.a2a_messages" in ddl
    assert "session_id TEXT\n" in ddl
    assert "WHERE length(session_id) > 0" in ddl
    assert "kb." not in ddl
    assert "obligation varchar(16)," in ddl
    grants = " ".join(ddl.split())
    assert (
        "GRANT SELECT, INSERT, UPDATE, DELETE, TRUNCATE ON TABLE "
        "safeqa.kb_document, safeqa.kb_ingest_batch, safeqa.kb_leaf, "
        "safeqa.kb_leaf_zh_doc, safeqa.kb_leaf_bm25_stat, safeqa.kb_leaf_bm25_posting "
        "TO agents_user;"
    ) in grants


def test_site_database_from_dotenv(tmp_path, monkeypatch):
    from app.env import _load_dotenv

    dotenv = tmp_path / ".env"
    dotenv.write_text("OPENGAUSS_DB=agents\nOPENGAUSS_SCHEMA=safeqa\n", encoding="utf-8")
    for key in ("OPENGAUSS_DB", "OPENGAUSS_SCHEMA"):
        monkeypatch.setenv(key, "")
        monkeypatch.delenv(key)
    monkeypatch.setattr("app.env._load_dotenv", lambda path, keys: _load_dotenv(dotenv, keys=keys))
    settings = runpy.run_path(str(ROOT / "app/db_schema.py"))
    assert settings["site_schema_provisioned"]()


def test_all_baseline_leaves_accept_empty_obligation():
    path = ROOT / "artifacts/phase2/leaves.jsonl"
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert len(records) == 105
    assert sum(row["obligation"] == "" for row in records) == 48
    for record in records:
        validate_leaf_text(record)
    with pytest.raises(ValueError, match="text"):
        validate_leaf_text(dict(records[0], text=""))


def test_null_obligation_round_trip(monkeypatch):
    from app.keyword_modes.pipeline import _public_hit as layered_hit
    from app.retrieval.leaves import _public_hit, fetch_leaves, get_current_leaf

    path = ROOT / "artifacts/phase2/leaves.jsonl"
    with path.open(encoding="utf-8") as stream:
        record = next(row for row in map(json.loads, stream) if row["obligation"] == "")
    leaf_id = record["leaf_id"]
    row = dict(record, obligation=None)
    connection = MagicMock()
    monkeypatch.setattr("app.retrieval.connect_kingbase", lambda: connection)
    cursor = connection.__enter__.return_value.execute.return_value
    monkeypatch.setattr("app.v4_sidecar.has_sidecar", lambda _: False)
    cursor.fetchone.return_value = row
    cursor.fetchall.return_value = [row]
    assert get_current_leaf(leaf_id)["obligation"] == ""
    assert fetch_leaves([leaf_id])[leaf_id]["obligation"] == ""
    assert _public_hit(row, path="keyword", score=1)["obligation"] == ""
    assert layered_hit(row, mode="bm25", score=1)["obligation"] == ""
    plan = plan_ingest([record], {leaf_id: "通过"}, {leaf_id: row})
    assert plan.unchanged == [record]
    assert row["obligation"] is None


def test_ingest_guards(monkeypatch):
    with pytest.raises(ValueError, match="source_file"):
        insert_batch(MagicMock(), {"doc_id": "id"}, 1, " ")
    monkeypatch.setenv("OPENGAUSS_DB", "agents")
    monkeypatch.setenv("OPENGAUSS_PASSWORD", "offline")
    with pytest.raises(SystemExit, match="agents"):
        guard_kingbase_load(allow_baseline=False)


def test_site_imports_and_psycopg2_cursor_contract():
    # Isolate import-time settings and substitute a driver with no Connection.execute.
    program = """
import sys
from types import ModuleType
from unittest.mock import MagicMock
driver = ModuleType("psycopg2")
driver.connect = MagicMock()
driver.Error = driver.IntegrityError = driver.OperationalError = Exception
driver.sql = ModuleType("sql")
extras = ModuleType("psycopg2.extras")
extras.Json = extras.RealDictCursor = object
sys.modules["psycopg2"] = driver
sys.modules["psycopg2.extras"] = extras

from app import db_driver
from app.ingest_store import upsert_sql
from app.keyword_modes.bm25_mode import Bm25Rank
from app.keyword_modes.index_audit import table_exists
from app.keyword_modes.zh_mode import ZhTextRank
from app.retrieval.leaves import _BY_IDS_SQL
from scripts.load_kb_leaves import _UNIQUE_CONSTRAINT_SQL, _split_sql

assert "safeqa.kb_leaf" in upsert_sql() and "safeqa.kb_leaf" in _BY_IDS_SQL
assert all(name.startswith("safeqa.") for name in Bm25Rank.table_names + ZhTextRank.table_names)
assert "nsp.nspname = 'safeqa'" in _UNIQUE_CONSTRAINT_SQL
assert _split_sql("GRANT USAGE ON SCHEMA kb TO reader;") == ["GRANT USAGE ON SCHEMA safeqa TO reader"]
assert _split_sql("CREATE SCHEMA kb;") == ["CREATE SCHEMA safeqa"]
probe = MagicMock()
table_exists(probe, "safeqa.kb_leaf")
assert "pg_namespace" in probe.execute.call_args.args[0]
assert "c.relkind IN ('r', 'p', 'v', 'm')" in probe.execute.call_args.args[0]
assert db_driver.Json is extras.Json
with db_driver.connect("offline", row_factory=db_driver.dict_row, autocommit=True) as conn:
    driver.connect.assert_called_once_with("offline", cursor_factory=extras.RealDictCursor)
    cursor = conn.raw.cursor.return_value
    cursor.execute.return_value = None
    assert conn.execute("SELECT %s", (1,)) is cursor
    cursor.execute.assert_called_once_with("SELECT %s", (1,))
    assert conn.raw.autocommit
conn.raw.close.assert_called_once()
conn.raw.commit.assert_not_called()
driver.connect.reset_mock()
try:
    with db_driver.connect("offline") as conn:
        raise ValueError("rollback")
except ValueError:
    pass
conn.raw.rollback.assert_called_once()
conn.raw.close.assert_called_once()
"""
    env = dict(os.environ, OPENGAUSS_DB="agents", OPENGAUSS_SCHEMA="safeqa", LNG_DB_DRIVER="  Psycopg2  ")
    subprocess.run([sys.executable, "-c", program], cwd=ROOT, env=env, check=True)


@pytest.mark.parametrize("dsn", [None, "", "  "])
def test_opengauss_reuses_write_credentials(monkeypatch, tmp_path, dsn):
    from psycopg.conninfo import conninfo_to_dict
    from app.a2a import router
    from app.config import load_settings

    password = " ^'\\ spaced "
    monkeypatch.setenv("A2A_STORE_BACKEND", "opengauss")
    if dsn is None:
        monkeypatch.delenv("A2A_OPENGAUSS_DSN", raising=False)
    else:
        monkeypatch.setenv("A2A_OPENGAUSS_DSN", dsn)
    expected = dict(host="offline", port="12345", dbname="fixture", user="writer", password=password)
    for key, value in expected.items():
        name = "DB" if key == "dbname" else key.upper()
        monkeypatch.setenv("OPENGAUSS_" + name, value)
    monkeypatch.setenv("OPENGAUSS_READONLY_PASSWORD", "reader-only")
    monkeypatch.setenv("OPENGAUSS_URL", "jdbc:opengauss://offline:12345/fixture")
    monkeypatch.setenv("OPENGAUSS_STATEMENT_TIMEOUT_MS", "765")
    settings = load_settings(tmp_path)
    assert settings.opengauss_statement_timeout_ms == 765
    assert settings.opengauss_url == "jdbc:opengauss://offline:12345/fixture"
    store = MagicMock()
    monkeypatch.setattr(router, "PostgresTaskStore", store)
    router.build_store(settings)
    assert conninfo_to_dict(store.call_args.args[0]) == expected
    assert store.call_args.kwargs["default_schema"] == "safeqa"


def test_shared_connection_ignores_legacy_credentials(monkeypatch):
    from app import db_connection
    from app.keyword_modes.connection import connect_kingbase
    from app.retrieval import connect_kingbase as retrieve

    assert retrieve is connect_kingbase
    monkeypatch.delenv("OPENGAUSS_PASSWORD", raising=False)
    monkeypatch.delenv("OPENGAUSS_READONLY_PASSWORD", raising=False)
    monkeypatch.setenv("KINGBASE" + "_PASSWORD", "ignored")
    with pytest.raises(db_connection.KingbaseConfigError):
        connect_kingbase()


@pytest.mark.parametrize("key,value", [
    ("HOST", " "), ("DB", ""), ("USER", " "), ("READONLY_USER", ""),
    ("PORT", "bad"), ("PORT", "0"), ("PORT", "65536"),
    ("STATEMENT_TIMEOUT_MS", "-1"), ("STATEMENT_TIMEOUT_MS", "bad"),
])
def test_invalid_connection_settings_fail_before_connect(monkeypatch, key, value):
    from app import db_connection as db

    monkeypatch.setenv("OPENGAUSS_PASSWORD", "offline")
    monkeypatch.setenv("OPENGAUSS_READONLY_PASSWORD", "offline" if key == "READONLY_USER" else "")
    monkeypatch.setenv("OPENGAUSS_" + key, value)
    connect = MagicMock()
    monkeypatch.setattr(db.psycopg, "connect", connect)
    with pytest.raises(db.KingbaseConfigError, match=key):
        db.connect_kingbase()
    connect.assert_not_called()
    assert not db.db_credentials_configured()


def test_ready_checks_credentials_without_network(monkeypatch):
    from app import db_connection as db
    from app.main import ready

    connect = MagicMock()
    monkeypatch.setattr(db.psycopg, "connect", connect)
    monkeypatch.setenv("OPENGAUSS_PASSWORD", "")
    monkeypatch.setenv("OPENGAUSS_READONLY_PASSWORD", "")
    response = ready()
    assert "kingbase_configured" not in response
    assert response["opengauss_configured"] is False
    monkeypatch.setenv("OPENGAUSS_READONLY_PASSWORD", "offline")
    assert ready()["opengauss_configured"] is True
    monkeypatch.setenv("OPENGAUSS_HOST", " ")
    assert ready()["opengauss_configured"] is False
    connect.assert_not_called()


@pytest.mark.parametrize("schema", ["kb", "safeqa", "custom"])
def test_reader_grants_only_knowledge_objects(monkeypatch, schema):
    from app import db_schema
    from scripts import grant_kb_reader

    monkeypatch.setattr(db_schema, "OPENGAUSS_SCHEMA", schema)
    connection = MagicMock()
    connection.execute.return_value.fetchall.return_value = [(name,) for name in db_schema.SIDECARS]
    grant_kb_reader._ensure_role(connection, "offline")
    statements = [str(call.args[0]) for call in connection.execute.call_args_list]
    expected = {
        "kb_leaf", "kb_document", "kb_ingest_batch", "v_kb_leaf_overview",
        "kb_leaf_zh_doc", "kb_leaf_bm25_stat", "kb_leaf_bm25_posting",
        "kb_chunk_raw", "kb_chunk_leaf_map", "kb_figure_assets",
    }
    assert {sql for sql in statements if sql.startswith("GRANT SELECT")} == {
        f"GRANT SELECT ON TABLE {schema}.{table} TO kb_reader" for table in expected
    }
    assert not any("a2a_" in sql for sql in statements)


@pytest.mark.parametrize("allow_baseline", [False, True])
def test_backup_rejects_import(monkeypatch, allow_baseline):
    from scripts.load_guards import guard_kingbase_load

    monkeypatch.setenv("OPENGAUSS_DB", "agents_a_backup")
    monkeypatch.setenv("OPENGAUSS_PASSWORD", "offline")
    with pytest.raises(SystemExit, match="agents_a_backup"):
        guard_kingbase_load(allow_baseline=allow_baseline)


@pytest.mark.parametrize("database", [" agents_a_backup ", "AGENTS_A_BACKUP", "lng_kb"])
def test_protected_database_blocks_ingest_and_grants(monkeypatch, database):
    from app.ingest import ingest_reviewed
    from scripts import grant_kb_reader

    monkeypatch.setenv("OPENGAUSS_DB", database)
    with pytest.raises(ValueError, match="Protected database"):
        ingest_reviewed()
    with pytest.raises(SystemExit, match="Protected database"):
        grant_kb_reader.main()


def test_site_database_allows_knowledge_write(monkeypatch):
    from app.site_databases import guard_knowledge_write

    monkeypatch.setenv("OPENGAUSS_DB", "agents")
    guard_knowledge_write()


def test_single_document_cannot_replace_site_bundle(monkeypatch):
    from scripts import load_kb_leaves as loader

    monkeypatch.setenv("OPENGAUSS_DB", "agents")
    monkeypatch.setenv("OPENGAUSS_PASSWORD", "offline")
    monkeypatch.setattr(loader, "OPENGAUSS_SCHEMA", "safeqa")
    monkeypatch.setattr(sys, "argv", ["load", "--allow-baseline"])
    monkeypatch.setattr(loader, "_ensure_database", lambda: pytest.fail("connected"))
    with pytest.raises(SystemExit, match="load_eval_documents.py.*903"):
        loader.main()


def test_load_count_reads_only_after_commit():
    from scripts.load_kb_leaves import commit_and_count_leaves

    connection = MagicMock()
    connection.execute.return_value.fetchone.return_value = (903,)
    assert commit_and_count_leaves(connection) == 903
    assert [call[0] for call in connection.method_calls] == ["commit", "execute"]
    assert "SELECT count(*) FROM safeqa.kb_leaf" in connection.execute.call_args.args[0]


@pytest.mark.parametrize("raw", ["9" * 5000, "2147483648"], ids=["too-long", "overflow"])
def test_statement_timeout_rejects_overflow(monkeypatch, raw):
    from app.config import KingbaseConfigError, _opengauss_statement_timeout_ms

    monkeypatch.setenv("OPENGAUSS_STATEMENT_TIMEOUT_MS", raw)
    with pytest.raises(KingbaseConfigError, match=r"OPENGAUSS_STATEMENT_TIMEOUT_MS 必须是 0\.\.2147483647 的整数"):
        _opengauss_statement_timeout_ms()


def test_statement_timeout_accepts_padded_boundaries(monkeypatch):
    from app.config import _opengauss_statement_timeout_ms

    for value in (0, 2147483647):
        monkeypatch.setenv("OPENGAUSS_STATEMENT_TIMEOUT_MS", "0" * 5000 + str(value))
        assert _opengauss_statement_timeout_ms() == value

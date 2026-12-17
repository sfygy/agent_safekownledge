"""R-01: locator uniqueness is per document, and the loaders verify it.

These checks never open a database connection.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

from scripts import load_eval_documents as loader
from scripts.load_eval_documents import _CONFLICT_SQL, _existing_conflict
from scripts.load_kb_leaves import ensure_doc_locator_unique

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_SQL = (ROOT / "sql" / "kb_leaf.sql").read_text(encoding="utf-8")
MIGRATION_SQL = (ROOT / "sql" / "migrations" / "001_unique_doc_id_locator.sql").read_text(encoding="utf-8")


class _Result:
    def __init__(self, rows: list[tuple]) -> None:
        self._rows = rows

    def fetchall(self) -> list[tuple]:
        return self._rows

    def fetchone(self):
        return self._rows[0] if self._rows else None


class _FakeConnection:
    """Returns the scripted constraint snapshots in order."""

    def __init__(self, *snapshots: list[tuple]) -> None:
        self.snapshots = list(snapshots)
        self.executed: list[tuple[str, object]] = []

    def execute(self, sql: str, params: object = None) -> _Result:
        self.executed.append((sql, params))
        if sql.strip().startswith("SELECT con.conname"):
            return _Result(self.snapshots.pop(0) if self.snapshots else [])
        return _Result([])


def _record(leaf_id: str, locator: str) -> dict:
    return {"leaf_id": leaf_id, "locator": locator}


def test_schema_declares_composite_unique_only() -> None:
    assert "UNIQUE (doc_id, locator)" in SCHEMA_SQL
    assert re.search(r"UNIQUE\s*\(\s*locator\s*\)", SCHEMA_SQL) is None


def test_migration_replaces_single_column_unique() -> None:
    assert "DROP CONSTRAINT" in MIGRATION_SQL
    assert "ARRAY['locator']" in MIGRATION_SQL
    assert "ADD CONSTRAINT uq_kb_leaf_doc_id_locator UNIQUE (doc_id, locator)" in MIGRATION_SQL


def test_legacy_single_column_unique_is_refused() -> None:
    connection = _FakeConnection([("kb_leaf_locator_key", ["locator"])])
    with pytest.raises(SystemExit) as ctx:
        ensure_doc_locator_unique(connection, migration_sql=MIGRATION_SQL, apply_migration=False)
    assert "UNIQUE (locator)" in str(ctx.value)
    assert all("DO $$" not in sql for sql, _ in connection.executed)


def test_legacy_single_column_unique_is_migrated_only_on_request() -> None:
    connection = _FakeConnection(
        [("kb_leaf_locator_key", ["locator"])],
        [("uq_kb_leaf_doc_id_locator", ["doc_id", "locator"])],
    )
    state = ensure_doc_locator_unique(connection, migration_sql=MIGRATION_SQL, apply_migration=True)
    assert state["migrated"] is True
    assert state["unique_constraints"] == [["doc_id", "locator"]]
    from app.db_schema import render_kb_ddl

    assert connection.executed[1][0] == render_kb_ddl(MIGRATION_SQL)


def test_composite_unique_is_accepted_without_migration() -> None:
    connection = _FakeConnection([("uq_kb_leaf_doc_id_locator", ["doc_id", "locator"])])
    state = ensure_doc_locator_unique(connection, migration_sql=MIGRATION_SQL, apply_migration=False)
    assert state["migrated"] is False
    assert len(connection.executed) == 1


def test_missing_composite_unique_is_refused() -> None:
    connection = _FakeConnection([])
    with pytest.raises(SystemExit) as ctx:
        ensure_doc_locator_unique(connection, migration_sql=MIGRATION_SQL, apply_migration=True)
    assert "UNIQUE (doc_id, locator)" in str(ctx.value)


def test_conflict_query_scopes_locator_to_the_document() -> None:
    assert "doc_id = %s AND locator = ANY(%s)" in _CONFLICT_SQL
    connection = _FakeConnection()
    records = [_record("leaf-1", "第一条")]
    assert _existing_conflict(connection, "doc-a", records) is None
    sql, params = connection.executed[0]
    assert sql == _CONFLICT_SQL
    assert params == (["leaf-1"], "doc-a", ["第一条"])


def test_conflict_query_reports_the_existing_leaf() -> None:
    connection = _FakeConnection()
    connection.execute = lambda sql, params=None: _Result([("leaf-9",)])  # type: ignore[method-assign]
    assert _existing_conflict(connection, "doc-a", [_record("leaf-1", "第一条")]) == "leaf-9"


def test_bundle_production_guard_and_order(tmp_path, monkeypatch):
    for name in ("b", "a"):
        directory = tmp_path / name
        directory.mkdir()
        (directory / "leaves.jsonl").touch()
        manifest = {"source_pdf": {"doc_id": name}}
        (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setenv("OPENGAUSS_DB", "agents")
    monkeypatch.setenv("OPENGAUSS_PASSWORD", "unused")
    monkeypatch.setattr(loader, "OPENGAUSS_SCHEMA", "safeqa")
    monkeypatch.setattr(loader, "_ensure_database", lambda: pytest.fail("禁止连接数据库"))
    seen = []

    def read_records(path):
        seen.append(path.parent.name)
        return [{"doc_id": path.parent.name, "leaf_id": path.parent.name}]

    monkeypatch.setattr(loader, "_read_jsonl", read_records)
    monkeypatch.setattr(sys, "argv", ["load", "--bundle-dir", str(tmp_path)])
    with pytest.raises(SystemExit, match="禁止指向生产库"):
        loader.main()
    assert seen == []
    sys.argv.append("--allow-baseline")
    with pytest.raises(SystemExit, match="903"):
        loader.main()
    assert seen == ["a", "b"]


def test_bundle_rejects_missing_and_mixed_inputs(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["load", "--bundle-dir", str(tmp_path)])
    with pytest.raises(SystemExit, match="没有文档"):
        loader.main()
    (tmp_path / "partial").mkdir()
    with pytest.raises(SystemExit, match="缺少"):
        loader.main()
    sys.argv.extend(["--jsonl", "other.jsonl"])
    with pytest.raises(SystemExit, match="混用"):
        loader.main()

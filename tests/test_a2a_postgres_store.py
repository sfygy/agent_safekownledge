"""PostgreSQL task store contract without a live database, plus backend selection."""

from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.a2a.machine import MachineError, TaskState
from app.a2a.router import build_store, mount_a2a
from app.a2a.store import PostgresTaskStore, SqliteTaskStore, _POSTGRES_SCHEMA
from app.config import Settings, load_settings, resolve_a2a_store_backend


def _ids(*values: str):
    pool = list(values)
    extra = 0

    def next_id() -> str:
        nonlocal extra
        if pool:
            return pool.pop(0)
        extra += 1
        return f"extra-{extra}"

    return next_id


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "app_name": "lng-safety-kb",
        "app_env": "local",
        "llm_base_url": "",
        "llm_model": "",
        "llm_api_key": "",
        "bge_model_path": ".",
        "opengauss_url": "",
        "milvus_uri": "",
        "milvus_token": "",
        "a2a_public_url": "http://127.0.0.1:8000",
        "a2a_sqlite_path": "data/a2a_tasks.sqlite",
        "a2a_bearer_token": "",
        "a2a_send_wait_seconds": 90,
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def _worker(status: str, speech: str = "按原文回答。") -> dict:
    return {
        "schema": "lng.station.worker.output/v1",
        "status": status,
        "output": {"answer_status": "answered"} if status == "completed" else {},
        "progress": {"link": "", "milestone": "", "percent": 0},
        "speech": speech,
        "options": [],
        "delegate_to": None,
    }


def _task_path() -> dict:
    return {
        "schema": "lng.local.task_path/v0",
        "kind": "task_path",
        "route": "knowledge",
        "steps": [{"id": "understand", "name": "任务理解", "state": "completed"}],
    }


def _task_progress(percent: int) -> dict:
    return {
        "schema": "lng.local.task_progress/v0",
        "kind": "task_progress",
        "progress": {"link": "retrieve", "milestone": "检索", "percent": percent},
    }


def _channel(
    message_id: str,
    text: str,
    business_task_id: str | None = "biz-1",
    *,
    session_id: str = "session-1",
) -> dict:
    return {
        "messageId": message_id,
        "role": "ROLE_USER",
        "parts": [{
            "data": {
                "schema": "lng.station.channel.input/v1",
                "session_id": session_id,
                "task_id": business_task_id,
                "user_id": "user-1",
                "text": text,
            },
        }],
    }


class _Empty:
    def fetchone(self):
        return None

    def fetchall(self):
        return []


class OfflinePostgresConnection:
    """Run PostgresTaskStore SQL on SQLite after translating DDL and placeholders.

    This is not ``SqliteTaskStore``. It accepts the PostgreSQL statements,
    including ``FOR UPDATE`` and ``%s``, so the store class is what the test calls.
    """

    def __init__(self, path: Path) -> None:
        self.statements: list[str] = []
        self.skip_message_lookup_once = False
        self.boom_updates = False
        self._conn = sqlite3.connect(
            path,
            timeout=5.0,
            check_same_thread=False,
            isolation_level=None,
        )
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys=ON")

    def execute(self, sql: str, params: tuple | list | None = None):
        if params is None:
            params = ()
        self.statements.append(sql)
        stripped = " ".join(sql.split())
        upper = stripped.upper()
        if upper.startswith("SET ") or "PG_ADVISORY_" in upper:
            return _Empty()
        if upper.startswith("CREATE TABLE"):
            self._create_mapped(stripped)
            return _Empty()
        if self.boom_updates and upper.startswith("UPDATE"):
            self.boom_updates = False
            raise RuntimeError("boom")
        if self.skip_message_lookup_once and "WHERE message_id =" in stripped:
            self.skip_message_lookup_once = False
            return _Empty()
        translated = stripped.replace(" FOR UPDATE", "").replace("%s", "?")
        try:
            return self._conn.execute(translated, tuple(params))
        except sqlite3.IntegrityError as exc:
            import psycopg

            raise psycopg.errors.UniqueViolation(str(exc)) from exc

    def close(self) -> None:
        self._conn.close()

    def _create_mapped(self, sql: str) -> None:
        if sql.startswith("CREATE TABLE IF NOT EXISTS session_turns ("):
            script = sql
        elif "a2a_artifacts" in sql:
            script = """
                CREATE TABLE IF NOT EXISTS a2a_artifacts (
                    task_id TEXT NOT NULL REFERENCES a2a_tasks(id),
                    seq INTEGER NOT NULL,
                    artifact_id TEXT NOT NULL,
                    artifact_json TEXT NOT NULL,
                    PRIMARY KEY (task_id, seq)
                )
                """
        elif "a2a_messages" in sql:
            script = """
                CREATE TABLE IF NOT EXISTS a2a_messages (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    message_id TEXT NOT NULL UNIQUE,
                    task_id TEXT NOT NULL REFERENCES a2a_tasks(id),
                    role TEXT NOT NULL,
                    message_json TEXT NOT NULL
                )
                """
        elif "a2a_tasks" in sql:
            script = """
                CREATE TABLE IF NOT EXISTS a2a_tasks (
                    id TEXT PRIMARY KEY,
                    context_id TEXT NOT NULL,
                    state TEXT NOT NULL,
                    status_message_json TEXT,
                    agent_id TEXT,
                    trace_id TEXT,
                    cancel_requested INTEGER NOT NULL DEFAULT 0,
                    error_code TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    session_id TEXT
                )
                """
        else:
            raise AssertionError("unexpected PostgreSQL table")
        self._conn.execute(script)


def _open(path: Path, ids=None) -> PostgresTaskStore:
    return PostgresTaskStore(
        "postgresql://offline/a2a",
        ids=ids,
        connect=lambda _dsn: OfflinePostgresConnection(path),
    )


class PostgresSchemaTest(unittest.TestCase):
    def test_schema_is_idempotent_and_orders_messages_by_identity(self) -> None:
        joined = "\n".join(_POSTGRES_SCHEMA)
        self.assertIn("CREATE TABLE IF NOT EXISTS a2a_tasks", joined)
        self.assertIn("CREATE TABLE IF NOT EXISTS a2a_messages", joined)
        self.assertIn("seq BIGINT GENERATED ALWAYS AS IDENTITY", joined)
        self.assertIn("CREATE INDEX IF NOT EXISTS idx_a2a_messages_task_seq", joined)
        self.assertRegex(joined, r"session_id TEXT\s*\)")
        self.assertIn("CREATE TABLE IF NOT EXISTS a2a_artifacts", joined)
        self.assertIn("PRIMARY KEY (task_id, seq)", joined)
        self.assertNotIn("psycopg_pool", joined)


class PostgresTaskStoreContractTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "offline.sqlite"
        self.addCleanup(self._tmp.cleanup)

    def test_explicit_owner_wins_over_unbound_channel_history(self) -> None:
        with _open(self.path) as store:
            old = store.begin("old", message=_channel("old", "question", session_id="S"))
            store._exec("UPDATE {tasks} SET session_id = NULL WHERE id = ?", (old.task.id,))
            self.assertEqual(store.get(old.task.id).session_id, "")
            owner = store.begin("new", session_id="S")
        with _open(self.path) as store:
            self.assertEqual(store.get(old.task.id).session_id, "")
            self.assertEqual(store._task_id_by_session("S"), owner.task.id)

    def test_concurrent_session_insert_resolves_busy_task(self) -> None:
        with _open(self.path) as store:
            winner = store.begin("a", session_id="S").task.id
            # Simulate a concurrent commit between the lookup and INSERT.
            with patch.object(store, "_task_id_by_session", side_effect=[None, winner, winner]):
                with self.assertRaises(MachineError) as error:
                    store.begin("b", session_id="S")
            self.assertEqual(error.exception.code, "busy")
            self.assertEqual(store.get_by_message("a").message_ids, ("a",))

    def test_reopen_sees_the_task_and_locks_writes_only(self) -> None:
        with _open(self.path, _ids("task-1", "ctx-1")) as store:
            created = store.begin("msg-1", agent_id="safety-experience", trace_id="trace-1")
            self.assertEqual(created.effect, "created")
            store._conn.statements.clear()
            store.get("task-1")
            self.assertFalse(any("FOR UPDATE" in sql for sql in store._conn.statements))
            store._conn.statements.clear()
            started = store.start("task-1")
            self.assertEqual(started.effect, "started")
            self.assertTrue(any("FOR UPDATE" in sql for sql in store._conn.statements))

        with _open(self.path) as again:
            found = again.get_by_message("msg-1")
        self.assertEqual(found.id, "task-1")
        self.assertEqual(found.context_id, "ctx-1")
        self.assertEqual(found.state, TaskState.WORKING)
        self.assertEqual(found.agent_id, "safety-experience")
        self.assertEqual(found.trace_id, "trace-1")

    def test_duplicate_message_replays_and_conflict_stays_on_the_first_body(self) -> None:
        message = _channel("msg-1", "安全阀校验周期是多久？")
        with _open(self.path, _ids("task-1", "ctx-1")) as store:
            store.begin("msg-1", message=message)
            replayed = store.begin("msg-1", message=message)
            self.assertEqual(replayed.effect, "replayed")
            store._conn.skip_message_lookup_once = True
            raced = store.begin("msg-1", message=message)
            self.assertEqual(raced.effect, "replayed")
            store._conn.skip_message_lookup_once = True
            with self.assertRaises(MachineError) as caught:
                store.begin("msg-1", message=_channel("msg-1", "另一句"))
            self.assertEqual(caught.exception.code, "message_conflict")
            history = store.read_history("task-1")
        self.assertEqual(history["messages"][0]["text"], "安全阀校验周期是多久？")
        connection = sqlite3.connect(self.path)
        try:
            saved = connection.execute(
                "SELECT message_json FROM a2a_messages WHERE message_id = ?",
                ("msg-1",),
            ).fetchone()[0]
        finally:
            connection.close()
        self.assertIn("安全阀", saved)
        self.assertNotIn("\\u", saved)

    def test_context_conflict_business_id_and_artifact_order(self) -> None:
        with _open(
            self.path,
            _ids("task-1", "ctx-1", "art-1", "art-2", "art-3", "status-1"),
        ) as store:
            created = store.begin("msg-1", message=_channel("msg-1", "那台泵的校验周期？"))
            self.assertEqual(created.task.business_task_id, "biz-1")
            self.assertTrue(created.task.is_channel)
            with self.assertRaises(MachineError) as mismatch:
                store.begin("msg-other", task_id="task-1", message=_channel("msg-other", "换业务", "biz-2"))
            self.assertEqual(mismatch.exception.code, "business_task_mismatch")
            store.start("task-1")
            store.append_working("task-1", _task_path(), status_text="任务理解")
            store.append_working("task-1", _task_progress(40), status_text="检索")
            store.finish("task-1", TaskState.INPUT_REQUIRED, _worker("need_clarify", "请补充设备。"))
            with self.assertRaises(MachineError) as context:
                store.begin(
                    "msg-2",
                    task_id="task-1",
                    context_id="other-ctx",
                    message=_channel("msg-2", "LNG储罐"),
                )
            self.assertEqual(context.exception.code, "context_mismatch")
            continued = store.begin("msg-2", task_id="task-1", message=_channel("msg-2", "LNG储罐"))
            self.assertEqual(continued.effect, "continued")
            history = store.read_history("task-1")
        self.assertEqual(
            [item["text"] for item in history["messages"]],
            ["那台泵的校验周期？", "LNG储罐"],
        )
        self.assertEqual(
            [item["schema"] for item in history["artifacts"]],
            ["lng.local.task_path/v0", "lng.local.task_progress/v0", "lng.station.worker.output/v1"],
        )
        connection = sqlite3.connect(self.path)
        try:
            seqs = connection.execute(
                "SELECT seq FROM a2a_artifacts WHERE task_id = ? ORDER BY seq",
                ("task-1",),
            ).fetchall()
        finally:
            connection.close()
        self.assertEqual([row[0] for row in seqs], [1, 2, 3])

    def test_rejected_write_rolls_back_and_cancel_keeps_one_artifact(self) -> None:
        with _open(self.path, _ids("task-1", "ctx-1", "art-1", "status-1")) as store:
            store.begin("msg-1")
            store.start("task-1")
            store._conn.boom_updates = True
            with self.assertRaises(RuntimeError):
                store.append_working("task-1", _task_progress(15))
            untouched = store.get("task-1")
            self.assertEqual(untouched.state, TaskState.WORKING)
            self.assertEqual(untouched.artifacts, ())
            store.append_working("task-1", _task_progress(15))
            canceled = store.cancel("task-1")
            ignored = store.append_working("task-1", _task_progress(80))
        self.assertEqual(canceled.effect, "canceled")
        self.assertEqual(canceled.task.status_message["parts"], [{"text": "任务已取消"}])
        self.assertEqual(ignored.effect, "ignored")
        self.assertEqual(len(ignored.task.artifacts), 1)

    def test_restart_keeps_input_required_and_channel_only_skips_plain_tasks(self) -> None:
        with _open(self.path) as store:
            task_a = store.begin("msg-a", message=_channel("msg-a", "请补充")).task.id
            store.start(task_a)
            task_b = store.begin("msg-b").task.id
            store.start(task_b)
            task_c = store.begin(
                "msg-c",
                message=_channel("msg-c", "等到补充", session_id="session-2"),
            ).task.id
            store.start(task_c)
            store.finish(task_c, TaskState.INPUT_REQUIRED, _worker("need_clarify", "请补充设备。"))
            changed = {task.id: task for task in store.recover_interrupted(channel_only=True)}
            self.assertEqual(set(changed), {task_a})
            self.assertEqual(changed[task_a].state, TaskState.FAILED)
            self.assertEqual(store.get(task_b).state, TaskState.WORKING)
            self.assertEqual(store.get(task_c).state, TaskState.INPUT_REQUIRED)
            self.assertEqual(
                changed[task_a].artifacts[-1]["parts"][0]["data"]["output"]["error"],
                "interrupted_by_restart",
            )
        with _open(self.path) as again:
            self.assertEqual(again.get(task_c).state, TaskState.INPUT_REQUIRED)
            self.assertEqual(again.get(task_b).state, TaskState.WORKING)
            failed = {task.id: task for task in again.recover_interrupted()}
            self.assertEqual(failed[task_b].state, TaskState.FAILED)
            self.assertEqual(again.get(task_c).state, TaskState.INPUT_REQUIRED)

    def test_secrets_are_not_stored(self) -> None:
        with _open(self.path, _ids("task-1", "ctx-1")) as store:
            with self.assertRaises(ValueError):
                store.begin("msg-secret", message={"Authorization": "secret"})
            created = store.begin("msg-1")
            store.start(created.task.id)
            with self.assertRaises(ValueError):
                store.finish(
                    created.task.id,
                    TaskState.COMPLETED,
                    {"status": "completed", "output": {"bearer": "secret"}},
                )
        blob = self.path.read_bytes().decode("utf-8", errors="ignore")
        self.assertNotIn("secret", blob)

    def test_second_open_repeats_create_without_error(self) -> None:
        with _open(self.path, _ids("task-1", "ctx-1")) as store:
            store.begin("msg-1")
        with _open(self.path) as again:
            self.assertEqual(again.get_by_message("msg-1").id, "task-1")
            created = [sql for sql in again._conn.statements if "CREATE TABLE" in sql]
        self.assertGreaterEqual(len(created), 3)


class StoreSelectionTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def test_backend_switch(self) -> None:
        self.assertEqual(resolve_a2a_store_backend(_settings()), "opengauss")
        self.assertEqual(
            resolve_a2a_store_backend(_settings(a2a_store_backend="", a2a_opengauss_dsn="  ")),
            "opengauss",
        )
        self.assertEqual(
            resolve_a2a_store_backend(
                _settings(a2a_store_backend="sqlite", a2a_opengauss_dsn="postgresql://offline/db")
            ),
            "sqlite",
        )
        self.assertEqual(
            resolve_a2a_store_backend(
                _settings(a2a_store_backend="OpenGauss", a2a_opengauss_dsn="postgresql://offline/db")
            ),
            "opengauss",
        )
        self.assertEqual(
            resolve_a2a_store_backend(_settings(a2a_opengauss_dsn="postgresql://offline/db")),
            "opengauss",
        )
        self.assertEqual(resolve_a2a_store_backend(_settings(a2a_store_backend="opengauss")), "opengauss")
        with self.assertRaises(ValueError):
            resolve_a2a_store_backend(_settings(a2a_store_backend="mysql"))

    def test_legacy_settings_cannot_redirect_tasks(self) -> None:
        with self.assertRaisesRegex(ValueError, "opengauss"):
            resolve_a2a_store_backend(_settings(a2a_store_backend="postgres"))
        for key in ("A2A_POSTGRES_DSN", "A2A_POSTGRES_SCHEMA"):
            with patch.dict(os.environ, {key: "legacy-value"}):
                with self.assertRaisesRegex(ValueError, "A2A_OPENGAUSS") as error:
                    build_store(_settings(a2a_store_backend=""))
                self.assertNotIn("legacy-value", str(error.exception))

    def test_load_settings_reads_backend_names(self) -> None:
        names = ("A2A_STORE_BACKEND", "A2A_OPENGAUSS_DSN")
        previous = {name: os.environ.get(name) for name in names}
        os.environ["A2A_STORE_BACKEND"] = "sqlite"
        os.environ["A2A_OPENGAUSS_DSN"] = "postgresql://offline/db"
        try:
            settings = load_settings(Path(self._tmp.name))
        finally:
            for name, value in previous.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value
        self.assertEqual(settings.a2a_store_backend, "sqlite")
        self.assertEqual(settings.a2a_opengauss_dsn, "postgresql://offline/db")
        self.assertEqual(resolve_a2a_store_backend(settings), "sqlite")

    def test_build_store_uses_sqlite_file_or_opengauss_dsn(self) -> None:
        path = Path(self._tmp.name) / "tasks.sqlite"
        sqlite_store = build_store(
            _settings(
                a2a_store_backend="sqlite",
                a2a_opengauss_dsn="postgresql://offline/db",
                a2a_sqlite_path=str(path),
            )
        )
        self.assertIsInstance(sqlite_store, SqliteTaskStore)
        sqlite_store.close()

        opened: list[str] = []

        class Capture:
            def __init__(self, dsn: str, ids=None, *, connect=None) -> None:
                opened.append(dsn)

            def recover_interrupted(self, *, channel_only: bool = False):
                return ()

            def close(self) -> None:
                opened.append("closed")

        with patch("app.a2a.router.PostgresTaskStore", Capture):
            store = build_store(_settings(a2a_opengauss_dsn="postgresql://offline/db"))
        self.assertIsInstance(store, Capture)
        self.assertEqual(opened, ["postgresql://offline/db"])

    def test_owned_store_closes_on_shutdown_and_injected_store_does_not(self) -> None:
        path = Path(self._tmp.name) / "owned.sqlite"
        application = FastAPI()
        mount_a2a(
            application,
            _settings(a2a_store_backend="sqlite", a2a_sqlite_path=str(path)),
            executor=lambda _data: None,
        )
        owned = application.state.a2a_owned_store
        self.assertIsInstance(owned, SqliteTaskStore)
        with TestClient(application):
            self.assertFalse(owned._closed)
        self.assertTrue(owned._closed)

        injected_path = Path(self._tmp.name) / "injected.sqlite"
        injected = SqliteTaskStore(injected_path, ids=_ids("task-1", "ctx-1"))
        other = FastAPI()
        mount_a2a(
            other,
            _settings(a2a_sqlite_path=str(injected_path)),
            store=injected,
            executor=lambda _data: None,
        )
        self.assertIsNone(getattr(other.state, "a2a_owned_store", None))
        with TestClient(other):
            pass
        created = injected.begin("msg-1")
        self.assertEqual(created.task.id, "task-1")
        injected.close()


if __name__ == "__main__":
    unittest.main()

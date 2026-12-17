"""P0 security, schema, timeout, retry, and credential hardening tests (LNG-028)."""

from __future__ import annotations

import os
import re
import sqlite3
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.main as app_main
from app.a2a.models import ChannelInput
from app.a2a.router import mount_a2a
from app.a2a.service import TaskService, fake_executor
from app.a2a.store import SqliteTaskStore
from app.config import MAX_QUESTION_LENGTH, Settings
from app.keyword_modes import connection as keyword_conn
from app.l2.executor import PlanExecutor, RetryableExecutionError
from app.l2.validator import build_rule_fallback_plan
from app.leaf_schema import LEAF_FIELDS
from app.query import answer_question
from app.question_pipeline import understand_question
from app.retrieval import KingbaseConfigError, connect_kingbase, search_vectors
from scripts.load_kb_leaves import _split_sql
from tests.a2a_fixtures import channel_message

ROOT = Path(__file__).resolve().parents[1]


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
        "admin_bearer_token": "",
        "a2a_sse_timeout_seconds": 120.0,
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def _a2a_payload(message_id: str = "msg-p0", question: str = "什么是逸散性泄漏？") -> dict[str, object]:
    return {"message": channel_message(message_id, question)}


def _a2a_headers(token: str | None = None) -> dict[str, str]:
    headers = {"A2A-Version": "1.0"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


class R01UniqueDocIdLocatorTest(unittest.TestCase):
    def test_kb_leaf_sql_uses_composite_unique_and_keeps_23_columns(self) -> None:
        schema_sql = (ROOT / "sql" / "kb_leaf.sql").read_text(encoding="utf-8")
        self.assertNotRegex(schema_sql, r"locator\s+text\s+NOT\s+NULL\s+UNIQUE")
        self.assertRegex(schema_sql, r"UNIQUE\s*\(\s*doc_id\s*,\s*locator\s*\)")

        create_match = re.search(
            r"CREATE TABLE IF NOT EXISTS kb\.kb_leaf\s*\((.*?)\);",
            schema_sql,
            flags=re.S,
        )
        self.assertIsNotNone(create_match)
        body = create_match.group(1)
        for field_name in LEAF_FIELDS:
            self.assertRegex(body, rf"\b{re.escape(field_name)}\b")
        self.assertGreaterEqual(len(_split_sql(schema_sql)), 5)

    def test_composite_unique_allows_same_locator_across_different_docs(self) -> None:
        with sqlite3.connect(":memory:") as conn:
            conn.execute(
                """
                CREATE TABLE kb_leaf (
                    leaf_id TEXT PRIMARY KEY,
                    doc_id TEXT NOT NULL,
                    locator TEXT NOT NULL,
                    UNIQUE (doc_id, locator)
                )
                """
            )
            conn.execute("INSERT INTO kb_leaf VALUES ('leaf-1', 'doc-a', '第一条')")
            conn.execute("INSERT INTO kb_leaf VALUES ('leaf-2', 'doc-b', '第一条')")
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("INSERT INTO kb_leaf VALUES ('leaf-3', 'doc-a', '第一条')")

    def test_migration_001_is_idempotent_and_replaces_locator_unique(self) -> None:
        migration = (
            ROOT / "sql" / "migrations" / "001_unique_doc_id_locator.sql"
        ).read_text(encoding="utf-8")
        self.assertIn("DO $$", migration)
        self.assertIn("ARRAY['locator']", migration)
        self.assertIn("DROP CONSTRAINT", migration)
        self.assertIn("IF NOT EXISTS", migration)
        self.assertIn("ARRAY['doc_id', 'locator']", migration)
        self.assertIn("UNIQUE (doc_id, locator)", migration)


class A01AuthHardeningTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = SqliteTaskStore(Path(self._tmp.name) / "tasks.sqlite")
        self.addCleanup(self.store.close)

    def _a2a_client(self, **overrides: object) -> TestClient:
        application = FastAPI()
        mount_a2a(
            application,
            _settings(**overrides),
            store=self.store,
            executor=fake_executor,
        )
        return TestClient(application)

    def test_a2a_fails_closed_outside_local_when_token_is_empty(self) -> None:
        client = self._a2a_client(app_env="production", a2a_bearer_token="")

        # Public discovery remains available.
        self.assertEqual(client.get("/.well-known/agent-card.json").status_code, 200)

        for method, path, kwargs in (
            ("POST", "/message:send", {"json": _a2a_payload("m-1"), "headers": _a2a_headers()}),
            ("POST", "/message:stream", {"json": _a2a_payload("m-2"), "headers": _a2a_headers("any-token")}),
            ("GET", "/tasks/t-1", {"headers": _a2a_headers()}),
            ("POST", "/tasks/t-1:cancel", {"headers": _a2a_headers()}),
        ):
            with self.subTest(method=method, path=path):
                response = client.request(method, path, **kwargs)
                self.assertEqual(response.status_code, 503)
                self.assertEqual(
                    response.json()["error"]["details"][0]["reason"],
                    "AUTH_NOT_CONFIGURED",
                )

    def test_a2a_accepts_valid_token_outside_local(self) -> None:
        client = self._a2a_client(app_env="production", a2a_bearer_token="prod-a2a-token")

        denied = client.post("/message:send", json=_a2a_payload("m-bad"), headers=_a2a_headers("wrong"))
        self.assertEqual(denied.status_code, 401)
        self.assertEqual(denied.json()["error"]["details"][0]["reason"], "UNAUTHENTICATED")

        ok = client.post("/message:send", json=_a2a_payload("m-ok"), headers=_a2a_headers("prod-a2a-token"))
        self.assertEqual(ok.status_code, 200)

    def test_admin_and_ingest_endpoints_enforce_fail_closed_and_token_fallback(self) -> None:
        client = TestClient(app_main.app)
        ingest_payload = {"status": "completed", "approved": 0, "skipped": 0, "inserted": 0, "updated": 0, "unchanged": 0, "milvus_upserted": 0, "generated_leaf_ids": 0, "leaf_count": 0}
        sample_payload = {"collection": "clause_chunks", "samples": []}
        search_payload = {"collection": "clause_chunks", "query": "泄漏", "hits": []}

        # Non-local with no tokens -> 503 fail-closed on all admin/ingest routes.
        non_local_empty = replace(
            app_main.settings,
            app_env="production",
            admin_bearer_token="",
            a2a_bearer_token="",
        )
        with patch.object(app_main, "settings", non_local_empty):
            self.assertEqual(client.post("/v1/kb/ingest", json={}).status_code, 503)
            self.assertEqual(client.get("/v1/admin/milvus/collections").status_code, 503)
            self.assertEqual(client.get("/v1/admin/milvus/collections/clause_chunks/sample").status_code, 503)
            self.assertEqual(client.post("/v1/admin/milvus/search", json={"query": "泄漏处置"}).status_code, 503)

        # Fallback to A2A_BEARER_TOKEN when ADMIN_BEARER_TOKEN is empty.
        fallback_settings = replace(
            app_main.settings,
            app_env="local",
            admin_bearer_token="",
            a2a_bearer_token="shared-token",
        )
        with (
            patch.object(app_main, "settings", fallback_settings),
            patch("app.ingest.ingest_reviewed", return_value=ingest_payload),
            patch("app.milvus_admin.list_collections", return_value={"collections": []}),
            patch("app.milvus_admin.sample_collection", return_value=sample_payload),
            patch("app.milvus_admin.search_collection", return_value=search_payload),
        ):
            self.assertEqual(client.post("/v1/kb/ingest", json={}).status_code, 401)
            self.assertEqual(client.get("/v1/admin/milvus/collections").status_code, 401)
            auth_header = {"Authorization": "Bearer shared-token"}
            self.assertEqual(client.post("/v1/kb/ingest", json={}, headers=auth_header).status_code, 200)
            self.assertEqual(client.get("/v1/admin/milvus/collections", headers=auth_header).status_code, 200)
            self.assertEqual(
                client.get("/v1/admin/milvus/collections/clause_chunks/sample", headers=auth_header).status_code,
                200,
            )
            self.assertEqual(
                client.post("/v1/admin/milvus/search", json={"query": "泄漏处置"}, headers=auth_header).status_code,
                200,
            )

        # Dedicated ADMIN_BEARER_TOKEN takes precedence over A2A_BEARER_TOKEN.
        dedicated_settings = replace(
            app_main.settings,
            app_env="production",
            admin_bearer_token="admin-only-token",
            a2a_bearer_token="a2a-only-token",
        )
        with (
            patch.object(app_main, "settings", dedicated_settings),
            patch("app.milvus_admin.list_collections", return_value={"collections": []}),
        ):
            self.assertEqual(
                client.get(
                    "/v1/admin/milvus/collections",
                    headers={"Authorization": "Bearer a2a-only-token"},
                ).status_code,
                401,
            )
            self.assertEqual(
                client.get(
                    "/v1/admin/milvus/collections",
                    headers={"Authorization": "Bearer admin-only-token"},
                ).status_code,
                200,
            )


class A05XssAndLengthValidationTest(unittest.TestCase):
    def test_workbench_and_brain_html_have_no_unsafe_dom_sinks(self) -> None:
        forbidden = ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function(")
        for filename in ("a2a.html", "brain.html"):
            content = (ROOT / "web" / filename).read_text(encoding="utf-8")
            for sink in forbidden:
                self.assertNotIn(sink, content, f"{filename} must not use {sink}")

    def test_console_config_meta_escapes_html_injection(self) -> None:
        malicious_url = 'https://station.local/"><script>alert(1)</script>'
        rendered = app_main.a2a_console_html(malicious_url)
        self.assertNotIn("<script>alert(1)</script>", rendered)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", rendered)

    def test_question_length_limit_enforced_across_http_and_a2a(self) -> None:
        valid_q = "泄" * MAX_QUESTION_LENGTH
        too_long_q = "泄" * (MAX_QUESTION_LENGTH + 1)

        # Model boundary accepts exact max length.
        parsed = ChannelInput.model_validate(
            {
                "schema": "lng.station.channel.input/v1",
                "session_id": "s-1",
                "task_id": None,
                "user_id": "u-1",
                "text": valid_q,
                "file": [],
            }
        )
        self.assertEqual(len(parsed.text or ""), MAX_QUESTION_LENGTH)

        local_open = replace(app_main.settings, app_env="local", admin_bearer_token="", a2a_bearer_token="")
        with patch.object(app_main, "settings", local_open):
            client = TestClient(app_main.app)
            self.assertEqual(client.post("/v1/knowledge/query", json={"query": too_long_q}).status_code, 422)
            self.assertEqual(client.post("/v1/knowledge/search", json={"query": too_long_q}).status_code, 422)
            self.assertEqual(client.post("/v1/admin/milvus/search", json={"query": too_long_q}).status_code, 422)
            invoke_body = {
                "task_id": "t-1",
                "request_id": "r-1",
                "trace_id": "tr-1",
                "actor": {"user_id": "u-1"},
                "step_input": {"mode": "answer", "question": too_long_q},
            }
            self.assertEqual(
                client.post("/v1/agent/safety_experience_kb/invoke", json=invoke_body).status_code,
                422,
            )

        with tempfile.TemporaryDirectory() as tmp:
            store = SqliteTaskStore(Path(tmp) / "tasks.sqlite")
            try:
                application = FastAPI()
                mount_a2a(application, _settings(), store=store, executor=fake_executor)
                a2a_client = TestClient(application)
                for route in ("/message:send", "/message:stream"):
                    resp = a2a_client.post(
                        route,
                        json=_a2a_payload(f"long-{route}", question=too_long_q),
                        headers=_a2a_headers(),
                    )
                    self.assertEqual(resp.status_code, 400)
                    self.assertEqual(resp.json()["error"]["details"][0]["reason"], "INVALID_ARGUMENT")

                # Unicode superscript digit in historyLength must return 400, not 500.
                bad_hist = a2a_client.get("/tasks/any-id?historyLength=²", headers=_a2a_headers())
                self.assertEqual(bad_hist.status_code, 400)
                self.assertEqual(bad_hist.json()["error"]["details"][0]["reason"], "INVALID_ARGUMENT")
            finally:
                store.close()


class R07A02L02TimeoutsAndRetryTest(unittest.TestCase):
    def test_kingbase_connect_sets_statement_timeout_and_preserves_pgoptions(self) -> None:
        captured: dict[str, object] = {}

        def fake_connect(**kwargs: object) -> object:
            captured.update(kwargs)
            return SimpleNamespace()

        with (
            patch.dict(
                os.environ,
                {
                    "OPENGAUSS_READONLY_PASSWORD": "ro-dummy-pass",
                    "OPENGAUSS_PASSWORD": "",
                    "OPENGAUSS_STATEMENT_TIMEOUT_MS": "3200",
                    "PGOPTIONS": "-c default_transaction_read_only=on",
                },
                clear=False,
            ),
            patch("app.retrieval.psycopg.connect", side_effect=fake_connect),
        ):
            connect_kingbase()

        self.assertEqual(captured["user"], "kb_reader")
        self.assertIn("-c default_transaction_read_only=on", str(captured["options"]))
        self.assertIn("-c statement_timeout=3200", str(captured["options"]))

    def test_milvus_search_vectors_passes_explicit_timeout(self) -> None:
        seen_kwargs: dict[str, object] = {}

        class FakeEmbedder:
            def encode(self, texts: list[str]) -> list[list[float]]:
                return [[0.1] * 4 for _ in texts]

        class FakeMilvus:
            def search(self, **kwargs: object) -> list[list[dict[str, object]]]:
                seen_kwargs.update(kwargs)
                return [[]]

        with (
            patch.dict(os.environ, {"MILVUS_SEARCH_TIMEOUT_SECONDS": "7.5"}, clear=False),
            patch("app.retrieval._embedder", return_value=FakeEmbedder()),
            patch("app.retrieval._milvus", return_value=FakeMilvus()),
        ):
            result = search_vectors("逸散性泄漏", limit=3)

        self.assertEqual(result, [])
        self.assertEqual(seen_kwargs.get("timeout"), 7.5)

    def test_l2_executor_parallel_step_timeout_raises_retryable_without_hanging(self) -> None:
        question = "LNG是什么"
        plan = build_rule_fallback_plan(understand_question(question), goal=question)
        release = threading.Event()

        def slow_keyword(_q: str, limit: int = 5) -> list[dict[str, object]]:
            release.wait(timeout=5)
            return []

        def fast_vector(_q: str, limit: int = 5) -> list[dict[str, object]]:
            return []

        executor = PlanExecutor(
            keyword_search=slow_keyword,
            vector_search=fast_vector,
            step_timeout_seconds=0.05,
        )
        started = time.monotonic()
        try:
            with self.assertRaises(RetryableExecutionError):
                executor.run(plan, query=question)
            elapsed = time.monotonic() - started
            self.assertLess(elapsed, 1.5)
        finally:
            release.set()

    def test_l2_executor_transient_keyword_error_triggers_real_retry_in_answer_question(self) -> None:
        question = "LNG是什么"
        calls = {"keyword": 0}
        leaf = {
            "leaf_id": "kb-safety-2026-000000000099",
            "doc_name": "示例细则",
            "title_name": "术语",
            "locator": "第一条",
            "leaf_type": "definition",
            "text": "LNG是液化天然气。",
            "level": "集团级",
            "obligation": "none",
            "limit_name": None,
            "limit_value": None,
            "limit_unit": None,
            "limit_condition": None,
            "path": "keyword",
            "score": 20,
        }

        def flaky_keyword(_q: str, limit: int = 5) -> list[dict[str, object]]:
            calls["keyword"] += 1
            if calls["keyword"] == 1:
                raise TimeoutError("kingbase statement timeout")
            return [leaf]

        l2_settings = SimpleNamespace(
            l2_planner_enabled=True,
            l2_executor_enabled=True,
            planner_provider="mock",
            planner_model="planner-test",
            planner_timeout_seconds=5,
            planner_attempts=2,
            l2_max_steps_per_demand=8,
            l2_max_steps_per_task=16,
            l2_replan_budget=1,
            l2_retrieve_parallelism=2,
            l2_step_timeout_seconds=5.0,
            l2_redaction_strategy="allowlisted_fields",
        )

        class PlannerDouble:
            def __init__(self) -> None:
                self.calls = 0

            def plan(self, query, question_plan, _preflight, *, ontology_pack=None):
                self.calls += 1
                return SimpleNamespace(
                    plan=build_rule_fallback_plan(question_plan, goal=query),
                    attempts_used=1,
                )

        planner = PlannerDouble()
        with patch("app.query._invoke_graph") as l1_graph:
            result = answer_question(
                question,
                keyword_search=flaky_keyword,
                vector_search=lambda _q, limit=5: [],
                l2_planner=planner,
                l2_settings=l2_settings,
            )

        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["output"]["answer_status"], "answered")
        self.assertEqual(calls["keyword"], 2)
        self.assertEqual(planner.calls, 2)
        l1_graph.assert_not_called()

    def test_a2a_sse_deadline_ends_stream_cleanly_without_hanging(self) -> None:
        release = threading.Event()

        def slow_executor(data: dict) -> object:
            release.wait(timeout=5)
            return fake_executor(data)

        with tempfile.TemporaryDirectory() as tmp:
            store = SqliteTaskStore(Path(tmp) / "tasks.sqlite")
            try:
                application = FastAPI()
                service = mount_a2a(
                    application,
                    _settings(a2a_sse_timeout_seconds=0.05),
                    store=store,
                    executor=slow_executor,
                )
                client = TestClient(application)
                started = time.monotonic()
                response = client.post(
                    "/message:stream",
                    json=_a2a_payload("msg-sse-timeout"),
                    headers=_a2a_headers(),
                )
                elapsed = time.monotonic() - started
                self.assertEqual(response.status_code, 200)
                self.assertLess(elapsed, 1.5)
                self.assertIn("TASK_STATE_WORKING", response.text)
                self.assertNotIn("TASK_STATE_COMPLETED", response.text)

                release.set()
                task_id = store.get_by_message("msg-sse-timeout").id
                settled = service.wait_for(task_id)
                self.assertEqual(settled.state.value, "TASK_STATE_INPUT_REQUIRED")
            finally:
                release.set()
                store.close()


class R14NoDockerExecFallbackTest(unittest.TestCase):
    def test_source_files_have_no_docker_exec_password_fallback(self) -> None:
        # app/retrieval.py is now the app/retrieval/ package; every file in it
        # is scanned, so the check covers more source than the single module did.
        sources = sorted((ROOT / "app" / "retrieval").rglob("*.py"))
        sources.append(ROOT / "app" / "keyword_modes" / "connection.py")
        self.assertGreaterEqual(len(sources), 2)
        for path in sources:
            source = path.read_text(encoding="utf-8")
            self.assertNotIn("docker", source)
            self.assertNotIn("subprocess", source)

    def test_missing_password_raises_clear_error_without_docker_exec(self) -> None:
        with patch.dict(
            os.environ,
            {"OPENGAUSS_PASSWORD": "", "OPENGAUSS_READONLY_PASSWORD": ""},
            clear=False,
        ):
            with self.assertRaises(KingbaseConfigError) as ctx:
                connect_kingbase()
            self.assertIn("OPENGAUSS_PASSWORD", str(ctx.exception))

            with self.assertRaises(KingbaseConfigError):
                connect_kingbase(readonly=False)

            with self.assertRaises(RuntimeError):
                keyword_conn.connect_kingbase()

    def test_readonly_falls_back_to_kingbase_password_when_readonly_password_unset(self) -> None:
        captured: dict[str, object] = {}

        def fake_connect(**kwargs: object) -> object:
            captured.update(kwargs)
            return SimpleNamespace()

        with (
            patch.dict(
                os.environ,
                {
                    "OPENGAUSS_READONLY_PASSWORD": "",
                    "OPENGAUSS_PASSWORD": "writer-dummy-pass",
                    "OPENGAUSS_USER": "system",
                },
                clear=False,
            ),
            patch("app.retrieval.psycopg.connect", side_effect=fake_connect),
        ):
            connect_kingbase(readonly=True)

        self.assertEqual(captured["user"], "system")
        self.assertEqual(captured["password"], "writer-dummy-pass")


if __name__ == "__main__":
    unittest.main()

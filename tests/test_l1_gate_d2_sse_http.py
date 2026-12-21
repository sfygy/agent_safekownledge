"""Gate D2 wire contract and optional HTTP tests with the real knowledge executor."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.a2a.client import A2AClient, channel_message
from app.a2a.router import mount_a2a
from app.a2a.service import knowledge_executor
from app.a2a.store import SqliteTaskStore
from app.config import load_settings
from scripts.run_gate_d2_sse_verify import QUESTION, verify_sse_body
from tests.a2a_fixtures import text_output


class GateD2ContractTest(unittest.TestCase):
    def _frames(self) -> list[dict]:
        identity = {"taskId": "a2a-d2", "contextId": "ctx-d2"}
        frames = [{
            "task": {
                "id": identity["taskId"],
                "contextId": identity["contextId"],
                "status": {"state": "TASK_STATE_WORKING"},
                "artifacts": [],
            }
        }]
        for index, text in enumerate(("检索开始", "检索完成")):
            frames.append({"statusUpdate": {
                **identity,
                "status": {
                    "state": "TASK_STATE_WORKING",
                    "message": {
                        **identity,
                        "role": "ROLE_AGENT",
                        "messageId": f"progress-{index}",
                        "parts": [{
                            "mediaType": "application/json",
                            "data": {
                                "schema": "lng.station.channel.output/v1",
                                "task_id": None,
                                "text": text,
                                "blocks": [{"type": "inner", "content": text}],
                            },
                        }],
                    },
                },
            }})
        frames.append({"artifactUpdate": {
            **identity,
            "artifact": {
                "artifactId": "answer",
                "parts": [{"mediaType": "application/json", "data": text_output("本地测试答复。")}],
            },
        }})
        frames.append({"statusUpdate": {**identity, "status": {"state": "TASK_STATE_INPUT_REQUIRED"}}})
        return frames

    def _verify(self, frames: list[dict]) -> dict:
        body = "".join("data: " + json.dumps(frame, ensure_ascii=False) + "\r\n\r\n" for frame in frames)
        return verify_sse_body(body)

    def test_text_progress_and_full_artifact_pass_gate(self) -> None:
        report = self._verify(self._frames())
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["progress_messages"], 2)
        self.assertEqual(report["task"]["artifacts"][0]["artifactId"], "answer")

    def test_legacy_progress_artifact_does_not_pass_gate(self) -> None:
        frames = self._frames()
        frames[1] = {"artifactUpdate": {
            "taskId": "a2a-d2",
            "contextId": "ctx-d2",
            "artifact": {
                "artifactId": "legacy-progress",
                "parts": [{"mediaType": "application/json", "data": {"schema": "lng.local.task_progress/v0"}}],
            },
        }}
        self.assertFalse(self._verify(frames)["ok"])

    def test_empty_stream_is_reported_as_failure(self) -> None:
        report = verify_sse_body("")
        self.assertFalse(report["ok"])
        self.assertEqual(report["frame_count"], 0)


def _real_retrieval_available() -> str | None:
    try:
        from app.retrieval import connect_kingbase, search_leaves

        with connect_kingbase() as connection:
            connection.execute("SELECT 1")
        hits = search_leaves("逸散性泄漏", limit=1)
        if not hits.get("keyword") and not hits.get("vector"):
            return "知识库探针无命中"
        return None
    except Exception as exc:
        return str(exc)


class GateD2SSEHTTPTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        reason = _real_retrieval_available()
        if reason:
            raise unittest.SkipTest(f"Gate D2 需要真实 Kingbase/Milvus：{reason}")

    def _check_task_stream(self, client: A2AClient) -> None:
        message = channel_message(f"gate-d2-{uuid4()}", QUESTION, user_id="gate-d2")
        with client.open_stream(message) as response:
            self.assertEqual(response.status_code, 200)
            self.assertIn("text/event-stream", response.headers["content-type"])
            body = response.read().decode("utf-8")
        report = verify_sse_body(body)
        self.assertTrue(report["ok"], report["errors"])
        stored = client.get_task(report["task_id"], history_length=0).raise_for_status().json()
        self.assertEqual(stored, report["task"])

    def test_message_stream_real_kb_progress_and_result(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            store = SqliteTaskStore(Path(temporary) / "gate_d2.sqlite")
            try:
                application = FastAPI()
                settings = load_settings()
                mount_a2a(application, settings, store=store, executor=knowledge_executor)
                with TestClient(application) as http:
                    self._check_task_stream(A2AClient(http=http, token=settings.a2a_bearer_token))
            finally:
                store.close()

    def test_live_base_url_when_configured(self) -> None:
        base = os.getenv("GATE_D2_BASE_URL", "").strip()
        if not base:
            self.skipTest("未设置 GATE_D2_BASE_URL，跳过对外 HTTP 探针")
        with httpx.Client(base_url=base, timeout=180, trust_env=False) as http:
            self._check_task_stream(A2AClient(http=http, token=os.getenv("A2A_BEARER_TOKEN", "")))


if __name__ == "__main__":
    unittest.main()

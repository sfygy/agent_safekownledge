"""Run the brain smoke script against the real A2A router over HTTP.

The executor is local and does not touch KingbaseES. The script itself still
speaks only HTTP, which is the boundary this test locks.
"""

from __future__ import annotations

import io
import json
import socket
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx
import uvicorn
from fastapi import FastAPI

from app.a2a.adapter import adapt_worker
from app.a2a.router import mount_a2a
from app.a2a.store import SqliteTaskStore
from app.config import Settings
from app.l2.models import PlanConstraints, PlanSource, PlanStep, StepType, TaskPlan
from app.question_pipeline import clarify_result, understand_question
from app.query import out_of_scope_result
from scripts import run_brain_a2a, run_gate_d2_sse_verify, verify_brain_a2a


TOKEN = "phase1-bearer-token"


def _settings(port: int, database: Path) -> Settings:
    return Settings(
        app_name="lng-safety-kb",
        app_env="local",
        llm_base_url="",
        llm_model="",
        llm_api_key="",
        bge_model_path=".",
        opengauss_url="",
        milvus_uri="",
        milvus_token="",
        a2a_public_url=f"http://127.0.0.1:{port}",
        a2a_store_backend="sqlite",
        a2a_sqlite_path=str(database),
        a2a_bearer_token=TOKEN,
        a2a_send_wait_seconds=5,
    )


def _plan(question: str) -> TaskPlan:
    return TaskPlan(
        plan_id="plan-smoke",
        plan_source=PlanSource.LLM,
        goal="回答知识问题",
        steps=[
            PlanStep(
                step_id="kw",
                step_type=StepType.KNOWLEDGE,
                action="search_keywords",
                path="relation",
                query=question,
            )
        ],
        constraints=PlanConstraints(),
    )


def _executor(data: dict[str, Any]) -> Any:
    question = data["step_input"]["question"]

    def answer(question: str, ontology_pack: Any = None, object_ids: Any = None, l1: Any = None, **_kwargs: Any) -> dict[str, Any]:
        plan = understand_question(question, object_ids)
        if l1 is not None:
            if plan.route == "knowledge":
                l1.bind_l2_plan(_plan(question))
            l1.bind_plan(plan)
            if plan.route == "knowledge":
                l1.on_step_start("retrieve", "关键词与向量检索")
                l1.on_step_end("retrieve", "关键词与向量检索已完成")
            elif plan.route == "clarify":
                l1.on_step_start("clarify", "识别缺失信息")
                l1.on_step_end("clarify", "识别缺失信息")
            elif plan.route in {"emergency", "realtime_query"}:
                l1.on_step_start("scope", "范围判断")
                l1.on_step_end("scope", "范围判断")
        if plan.route == "clarify":
            return clarify_result(question)
        if plan.route in {"emergency", "realtime_query"}:
            return out_of_scope_result(question)
        return {
            "status": "completed",
            "speech": "突发性泄漏是一种\u2028突然发生的泄漏。\n出处：《测试规程》1.1。",
            "output": {
                "answer_status": "answered",
                "question_type": "概念原理类",
                "paths_used": ["keyword"],
                "conclusion": "突发性泄漏具有突发性。",
                "citations": [
                    {
                        "leaf_id": "leaf-1",
                        "quote": "突发性泄漏是一种突然发生的泄漏。",
                        "doc_name": "测试规程",
                        "locator": "1.1",
                    }
                ],
                "conflicts": [],
                "suggest_intent": None,
            },
            "cards": [],
        }

    return adapt_worker(data, answer=answer)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class BrainA2ASmokeTest(unittest.TestCase):
    server: uvicorn.Server
    thread: threading.Thread
    base_url: str
    database: tempfile.TemporaryDirectory[str]

    @classmethod
    def setUpClass(cls) -> None:
        cls.database = tempfile.TemporaryDirectory()
        port = _free_port()
        cls.base_url = f"http://127.0.0.1:{port}"
        app = FastAPI()
        cls.service = mount_a2a(
            app,
            _settings(port, Path(cls.database.name) / "tasks.sqlite"),
            executor=_executor,
        )
        config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)
        cls.server = uvicorn.Server(config)
        cls.thread = threading.Thread(target=cls.server.run, daemon=True)
        cls.thread.start()
        deadline = time.monotonic() + 10
        last: Exception | None = None
        while time.monotonic() < deadline:
            try:
                response = httpx.get(f"{cls.base_url}/.well-known/agent-card.json", timeout=0.5, trust_env=False)
            except httpx.HTTPError as exc:
                last = exc
            else:
                if response.status_code == 200:
                    return
            threading.Event().wait(0.05)
        raise RuntimeError(f"联调测试服务没有启动：{last}")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.should_exit = True
        cls.thread.join(timeout=5)
        cls.service.store.close()
        cls.database.cleanup()

    def test_script_does_not_call_internal_client(self) -> None:
        source = Path(run_brain_a2a.__file__).read_text(encoding="utf-8")
        self.assertNotIn("import app", source)
        self.assertNotIn("from app", source)

    def test_channel_message_matches_brain_contract(self) -> None:
        message = run_brain_a2a.build_channel_message("brain-qa-001", "什么是突发性泄漏？", user_id="operator-001")
        self.assertEqual(message, {
            "messageId": "brain-qa-001",
            "role": "ROLE_USER",
            "parts": [{
                "mediaType": "application/json",
                "data": {
                    "schema": "lng.station.channel.input/v1",
                    "session_id": "brain-qa-001",
                    "task_id": None,
                    "user_id": "operator-001",
                    "text": "什么是突发性泄漏？",
                    "file": [],
                },
            }],
        })

    def _run_independent(self, *extra: str) -> tuple[int, dict[str, Any], str]:
        with redirect_stdout(io.StringIO()) as output:
            code = run_brain_a2a.main(["--base-url", self.base_url, "--token", TOKEN, "--timeout", "10", *extra])
        text = output.getvalue()
        return code, json.loads(text), text

    def test_live_independent_http_smoke_passes(self) -> None:
        code, payload, text = self._run_independent("--expect-status", "completed")
        self.assertEqual(code, 0, text)
        self.assertTrue(payload["ok"])
        checks = payload["checks"]
        self.assertEqual(checks["T02"]["rejected"], 401)
        self.assertEqual(checks["E01"]["invalid_channel_input"], 400)
        self.assertEqual(checks["E04"]["business_task_id"], "business-smoke")
        self.assertEqual(checks["E04"]["state"], "TASK_STATE_INPUT_REQUIRED")
        self.assertEqual(checks["E04"]["artifacts"], 1)
        self.assertEqual(checks["T04"]["artifacts"], 1)
        self.assertGreater(checks["T05"]["progress_messages"], 0)
        self.assertNotEqual(checks["T04"]["task_id"], checks["T05"]["task_id"])
        self.assertEqual(checks["T06"]["task_id"], checks["T05"]["task_id"])
        self.assertEqual(checks["T07"]["task_id"], checks["T04"]["task_id"])
        self.assertEqual(checks["T09"]["state"], "TASK_STATE_INPUT_REQUIRED")
        self.assertEqual(checks["T09"]["artifacts"], 1)
        self.assertEqual(checks["B01"]["continued_state"], "TASK_STATE_INPUT_REQUIRED")
        self.assertEqual(checks["B02"]["observed_state"], "TASK_STATE_INPUT_REQUIRED")
        self.assertIn("超出", checks["B02"]["reason"])
        self.assertEqual(checks["B03"]["completed_cancel"], 200)
        self.assertTrue(any("节点 6/7" in item for item in payload["limits"]))
        self.assertNotIn(TOKEN, text)
        self.assertNotIn("plan_source", text)

    def test_live_independent_smoke_accepts_plain_text_clarification(self) -> None:
        code, payload, text = self._run_independent("--question", "那台泵检修要注意什么？", "--expect-status", "need_clarify")
        self.assertEqual(code, 0, text)
        self.assertEqual(payload["checks"]["E04"]["business_task_id"], "business-smoke")
        self.assertEqual(payload["checks"]["E04"]["state"], "TASK_STATE_INPUT_REQUIRED")
        self.assertEqual(payload["checks"]["E04"]["artifacts"], 0)
        self.assertEqual(payload["checks"]["T04"]["state"], "TASK_STATE_INPUT_REQUIRED")
        self.assertEqual(payload["checks"]["T04"]["artifacts"], 0)
        self.assertEqual(payload["checks"]["T06"]["state"], "TASK_STATE_INPUT_REQUIRED")

    def test_live_brain_payload_with_uuid_task_id_streams_text_and_blocks(self) -> None:
        business_task_id = "c8d2f1bb-2e33-4f01-8b22-77d1e3f5a303"
        body = {
            "message": {
                "messageId": f"{business_task_id}:qa_agent:0",
                "role": "ROLE_USER",
                "parts": [
                    {
                        "data": {
                            "schema": "lng.station.channel.input/v1",
                            "session_id": "sess-brain-live",
                            "task_id": business_task_id,
                            "user_id": "op-1102",
                            "text": "什么是突发性泄漏？",
                            "file": [],
                        },
                        "mediaType": "application/json",
                    }
                ],
            }
        }
        headers = {
            "A2A-Version": "1.0",
            "Authorization": f"Bearer {TOKEN}",
            "Accept": "text/event-stream",
        }
        with httpx.Client(base_url=self.base_url, timeout=10, trust_env=False) as http:
            with http.stream("POST", "/message:stream", json=body, headers=headers) as response:
                self.assertEqual(response.status_code, 200)
                frames = list(run_brain_a2a.parse_sse(response, TOKEN))
        artifact_frames = [frame["artifactUpdate"]["artifact"] for frame in frames if "artifactUpdate" in frame]
        self.assertEqual(len(artifact_frames), 1)
        data = artifact_frames[0]["parts"][0]["data"]
        self.assertEqual(data["schema"], "lng.station.channel.output/v1")
        self.assertEqual(data["task_id"], business_task_id)
        self.assertIn("突发性泄漏", data["text"])
        self.assertEqual(data["blocks"], [
            {"type": "text", "style": "body", "content": "突发性泄漏具有突发性。"},
            {"type": "quote", "content": "突发性泄漏是一种突然发生的泄漏。", "citation": "出处：《测试规程》1.1"},
        ])
        self.assertEqual(frames[-1]["statusUpdate"]["status"]["state"], "TASK_STATE_INPUT_REQUIRED")

    def test_live_repository_client_smoke_passes(self) -> None:
        with patch.dict("os.environ", {"A2A_BEARER_TOKEN": TOKEN}):
            with redirect_stdout(io.StringIO()) as output:
                code = verify_brain_a2a.main(["--base-url", self.base_url, "--timeout", "10"])
        payload = json.loads(output.getvalue())
        self.assertEqual(code, 0, output.getvalue())
        self.assertEqual(payload["checks"]["stream_and_get"]["source_lines"], 1)
        pending = payload["checks"]["clarify_and_replay"]
        continued = payload["checks"]["continue_task"]
        self.assertEqual(pending["task_id"], continued["task_id"])
        self.assertEqual(continued["state"], "TASK_STATE_INPUT_REQUIRED")

    def test_live_gate_d2_verifier_compares_get_and_sse(self) -> None:
        with tempfile.TemporaryDirectory() as temporary, patch.dict("os.environ", {"A2A_BEARER_TOKEN": TOKEN}):
            capture = Path(temporary) / "capture.json"
            with redirect_stdout(io.StringIO()) as output:
                code = run_gate_d2_sse_verify.main(["--base-url", self.base_url, "--capture", str(capture)])
            payload = json.loads(output.getvalue())
            self.assertEqual(code, 0, output.getvalue())
            self.assertTrue(payload["ok"])
            self.assertGreaterEqual(payload["progress_messages"], 2)
            evidence = json.loads(capture.read_text(encoding="utf-8"))
            self.assertEqual(evidence["frame_count"], len(evidence["frames"]))
            self.assertNotIn(TOKEN, capture.read_text(encoding="utf-8"))

    def test_old_plan_options_explain_wire_limit_before_connecting(self) -> None:
        cases = [
            (run_brain_a2a.main, "--require-llm-plan"),
            (verify_brain_a2a.main, "--expect-l2-plan"),
        ]
        for run, flag in cases:
            with self.subTest(flag=flag), redirect_stderr(io.StringIO()) as error:
                with self.assertRaises(SystemExit) as caught:
                    run(["--base-url", self.base_url, flag])
                self.assertEqual(caught.exception.code, 2)
                self.assertIn("channel.output/v1", error.getvalue())


class _TextChunks:
    def __init__(self, chunks: list[str]) -> None:
        self._chunks = chunks

    def iter_text(self):
        yield from self._chunks


class SseFramingTest(unittest.TestCase):
    def test_parse_sse_accepts_lf_crlf_and_bare_cr(self) -> None:
        frame = {"task": {"id": "t-1", "contextId": "c-1"}, "text": "读取\u2028依据"}
        encoded = json.dumps(frame, ensure_ascii=False)
        for name, separator in (("lf", "\n"), ("crlf", "\r\n"), ("cr", "\r")):
            with self.subTest(separator=name):
                body = f": ping{separator}{separator}data: {encoded}{separator}{separator}"
                parsed = list(run_brain_a2a.parse_sse(_TextChunks([body]), ""))
                self.assertEqual(parsed, [frame])

    def test_bare_cr_and_crlf_survive_chunk_boundaries(self) -> None:
        frame = {"ok": True}
        encoded = json.dumps(frame)
        cases = {
            "cr": [f"data: {encoded}\r", "\r"],
            "crlf": [f"data: {encoded}\r", "\n\r\n"],
        }
        for name, chunks in cases.items():
            with self.subTest(separator=name):
                self.assertEqual(list(run_brain_a2a.parse_sse(_TextChunks(chunks), "")), [frame])

    def test_unterminated_cr_line_is_not_a_frame(self) -> None:
        self.assertEqual(list(run_brain_a2a.parse_sse(_TextChunks(['data: {"n": 1}\r']), "")), [])

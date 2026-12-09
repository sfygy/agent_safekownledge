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
from contextlib import redirect_stdout
from itertools import chain, repeat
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
from scripts import run_brain_a2a


TOKEN = "phase1-bearer-token"


def _settings(port: int, database: Path) -> Settings:
    return Settings(
        app_name="lng-safety-kb",
        app_env="local",
        llm_base_url="",
        llm_model="",
        llm_api_key="",
        bge_model_path=".",
        kingbase_url="",
        milvus_uri="",
        milvus_token="",
        a2a_public_url=f"http://127.0.0.1:{port}",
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
            "speech": "突发性泄漏是一种突然发生的泄漏。",
            "output": {
                "answer_status": "answered",
                "question_type": "概念原理类",
                "paths_used": ["keyword"],
                "citations": [
                    {
                        "leaf_id": "leaf-1",
                        "quote": "突发性泄漏是一种突然发生的泄漏。",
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

    def test_worker_message_matches_brain_contract(self) -> None:
        message = run_brain_a2a.build_worker_message("brain-qa-001", "什么是突发性泄漏？", user_id="operator-001")
        self.assertNotIn("card_reply", json.dumps(message))
        data = message["parts"][0]["data"]
        self.assertEqual(data["schema"], "lng.station.worker.input/v1")
        self.assertEqual(data["step_input"], {"mode": "answer", "question": "什么是突发性泄漏？"})
        self.assertEqual(message["role"], "ROLE_USER")

    def test_completed_worker_is_not_a_plan(self) -> None:
        self.assertFalse(
            run_brain_a2a.is_plan(
                {"schema": run_brain_a2a.OUTPUT_SCHEMA, "status": "completed", "output": {"kind": "task_plan"}}
            )
        )
        with self.assertRaises(Exception) as caught:
            run_brain_a2a.assess_l2_plans(
                "T08",
                [
                    {
                        "schema": run_brain_a2a.OUTPUT_SCHEMA,
                        "status": "task_path",
                        "output": {
                            "schema": "lng.local.task_plan/v1",
                            "kind": "task_plan",
                            "plan_source": "rule_fallback",
                            "fallback_reason": "planner_unavailable",
                            "steps": [{"step_id": "kw", "action": "search_keywords"}],
                        },
                    }
                ],
                require_llm_plan=True,
            )
        self.assertIn("规则降级", str(caught.exception))

    def test_live_http_smoke_passes(self) -> None:
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = run_brain_a2a.main(
                [
                    "--base-url",
                    self.base_url,
                    "--token",
                    TOKEN,
                    "--expect-status",
                    "completed",
                    "--require-llm-plan",
                    "--timeout",
                    "10",
                ]
            )
        payload = json.loads(buffer.getvalue())
        self.assertEqual(code, 0, buffer.getvalue())
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["checks"]["T02"]["rejected"], 401)
        self.assertEqual(payload["checks"]["T04"]["answer_status"], "answered")
        self.assertEqual(payload["checks"]["T05"]["frames"] >= 3, True)
        self.assertEqual(payload["checks"]["T08"]["stream"]["plan_source"], "llm")
        self.assertFalse(payload["checks"]["T08"]["stream"]["executor_proven"])
        self.assertEqual(payload["checks"]["B01"]["continued_state"], "TASK_STATE_COMPLETED")
        self.assertEqual(payload["checks"]["B02"]["delegate_to"], "emergency")
        self.assertEqual(payload["checks"]["B03"]["completed_cancel"], 400)
        self.assertTrue(any("节点 6" in item for item in payload["limits"]))

    def test_live_http_smoke_passes_when_primary_task_needs_clarification(self) -> None:
        with redirect_stdout(io.StringIO()) as output:
            code = run_brain_a2a.main(
                [
                    "--base-url", self.base_url,
                    "--token", TOKEN,
                    "--timeout", "10",
                    "--question", "那台泵检修要注意什么？",
                    "--expect-status", "need_clarify",
                ]
            )
        payload = json.loads(output.getvalue())
        self.assertEqual(code, 0, output.getvalue())
        self.assertEqual(payload["checks"]["T04"]["state"], "TASK_STATE_INPUT_REQUIRED")
        self.assertFalse(payload["checks"]["T08"]["applicable"])
        self.assertEqual(payload["checks"]["B03"]["completed_cancel"], 400)

    def _run_with_plan_sources(self, sources: list[str], *extra: str) -> tuple[int, dict[str, Any], str]:
        plans: list[TaskPlan] = []
        for source in sources:
            plan = _plan("什么是突发性泄漏？")
            if source == "rule_fallback":
                plan = plan.model_copy(
                    update={
                        "plan_source": PlanSource.RULE_FALLBACK,
                        "fallback_reason": "planner_unavailable",
                    }
                )
            plans.append(plan)
        buffer = io.StringIO()
        with patch(f"{__name__}._plan", side_effect=chain(plans, repeat(plans[-1]))):
            with redirect_stdout(buffer):
                code = run_brain_a2a.main(
                    ["--base-url", self.base_url, "--token", TOKEN, "--timeout", "10", *extra]
                )
        text = buffer.getvalue()
        return code, json.loads(text), text

    def test_default_accepts_mixed_plan_sources_and_continues(self) -> None:
        code, payload, text = self._run_with_plan_sources(["llm", "rule_fallback"])
        self.assertEqual(code, 0, text)
        self.assertTrue(payload["ok"])
        self.assertNotEqual(payload["checks"]["T04"]["task_id"], payload["checks"]["T05"]["task_id"])
        self.assertEqual(payload["checks"]["T06"]["state"], "TASK_STATE_COMPLETED")
        send_plan = payload["checks"]["T08"]["send"]
        stream_plan = payload["checks"]["T08"]["stream"]
        self.assertEqual(send_plan["plan_source"], "llm")
        self.assertIsNone(send_plan["fallback_reason"])
        self.assertEqual(stream_plan["plan_source"], "rule_fallback")
        self.assertEqual(stream_plan["fallback_reason"], "planner_unavailable")
        self.assertFalse(send_plan["executor_proven"])
        self.assertFalse(stream_plan["executor_proven"])
        self.assertEqual(payload["checks"]["B01"]["continued_state"], "TASK_STATE_COMPLETED")
        self.assertEqual(payload["checks"]["B02"]["delegate_to"], "emergency")
        self.assertEqual(payload["checks"]["B03"]["completed_cancel"], 400)

    def test_require_llm_plan_rejects_each_task_independently(self) -> None:
        cases = (
            ["llm", "rule_fallback"],
            ["rule_fallback", "llm"],
        )
        for sources in cases:
            with self.subTest(sources=sources):
                code, payload, text = self._run_with_plan_sources(sources, "--require-llm-plan")
                self.assertEqual(code, 1, text)
                self.assertFalse(payload["ok"])
                self.assertEqual(payload["failed_check"], "T08")
                self.assertIn("规则降级", payload["error"])
                self.assertIn("planner_unavailable", payload["error"])
                self.assertEqual(payload["checks"]["T06"]["state"], "TASK_STATE_COMPLETED")
                self.assertNotIn("T08", payload["checks"])
                self.assertNotIn("B01", payload["checks"])
                self.assertNotIn("B02", payload["checks"])
                self.assertNotIn("B03", payload["checks"])

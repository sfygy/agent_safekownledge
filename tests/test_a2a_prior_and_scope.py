"""Continuation context and equipment-control scope stay inside the A2A task."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.a2a.adapter import adapt_worker
from app.a2a.router import mount_a2a
from app.a2a.service import DELEGATE_TEXT
from app.a2a.store import SqliteTaskStore
from app.config import Settings
from tests.a2a_fixtures import channel_message


CLARIFY = "那台储罐的安全阀校验周期是多久？"
SUPPLEMENT = "LNG 储罐"
MERGED = "LNG 储罐的安全阀校验周期是多久？"
FIRST = "储罐安全阀校验周期是多久？"
CONTROL = "请远程关闭接收站的阀门并操作 DCS"


def _settings() -> Settings:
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
        a2a_public_url="http://127.0.0.1:8000",
        a2a_sqlite_path="data/a2a_tasks.sqlite",
        a2a_bearer_token="",
        a2a_send_wait_seconds=90,
    )


def _payload(message_id: str, question: str, *, session_id: str = "test-session", task_id: str | None = None, context_id: str | None = None) -> dict:
    return {"message": channel_message(message_id, question, session_id=session_id, task_id=task_id, context_id=context_id)}


def _headers() -> dict[str, str]:
    return {"A2A-Version": "1.0"}


def _leaf(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "leaf_id": "kb-safety-2026-000000000001",
        "doc_name": "示例细则",
        "title_name": "第一章",
        "locator": "第1条",
        "leaf_type": "limit",
        "text": "LNG储罐安全阀的校验周期不超过1年。",
        "level": "集团级",
        "obligation": "shall",
        "limit_name": "校验周期",
        "limit_value": "1",
        "limit_unit": "年",
        "limit_condition": "LNG储罐",
        "path": "keyword",
        "score": 20,
    }
    row.update(overrides)
    return row


class PriorTurnAndScopeRouteTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = SqliteTaskStore(Path(self._tmp.name) / "tasks.sqlite")
        self.addCleanup(self.store.close)
        self.searches: list[str] = []
        self.seen: list[dict[str, object]] = []

        def keyword_search(query: str, limit: int = 5) -> list[dict[str, object]]:
            self.searches.append(query)
            compact = query.replace(" ", "")
            if query == FIRST or (
                "LNG" in compact and "安全阀" in compact and "校验" in compact and "那台" not in compact
            ):
                return [_leaf()]
            if "隔离" in compact:
                return [_leaf(leaf_id="isolate", text="隔离阀门前应泄压并上锁挂牌。", leaf_type="step")]
            if "应急处置" in compact or "泄漏" in compact:
                return [_leaf(leaf_id="leak", text="阀门泄漏后应切断气源并设置警戒。", leaf_type="step")]
            if "联锁" in compact or "设计规范" in compact:
                return [_leaf(leaf_id="dcs", text="DCS系统安全联锁应独立于过程控制。", leaf_type="clause")]
            return []

        def executor(data: dict) -> object:
            step = data["step_input"]
            self.seen.append({"question": step.get("question"), "prior_turn": step.get("prior_turn")})
            return adapt_worker(data)

        patches = (
            patch("app.retrieval.search_keywords", keyword_search),
            patch("app.retrieval.search_vectors", lambda query, limit=5: []),
            patch("app.conclude.configured_conclude", lambda: None),
        )
        for item in patches:
            item.start()
            self.addCleanup(item.stop)

        application = FastAPI()
        mount_a2a(application, _settings(), store=self.store, executor=executor)
        self.client = TestClient(application)

    def _send(self, message_id: str, question: str, **kwargs: object) -> dict:
        response = self.client.post(
            "/message:send",
            json=_payload(message_id, question, **kwargs),  # type: ignore[arg-type]
            headers=_headers(),
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["task"]

    def test_same_task_continuation_uses_prior_turn_for_retrieval(self) -> None:
        first = self._send("msg-first", FIRST, session_id="first")
        self.assertEqual(first["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        self.assertIsNone(self.seen[0]["prior_turn"])
        self.assertEqual(self.searches, [FIRST])
        self.assertIn("校验周期不超过1年", first["artifacts"][-1]["parts"][0]["data"]["blocks"][0]["content"])

        waiting = self._send("msg-clarify", CLARIFY)
        self.assertEqual(waiting["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        self.assertEqual(waiting["artifacts"], [])
        self.assertIn("设备类型", waiting["status"]["message"]["parts"][0]["data"]["text"])
        self.assertEqual(self.searches, [FIRST])
        self.assertIsNone(self.seen[-1]["prior_turn"])

        continued = self._send(
            "msg-more",
            SUPPLEMENT,
            task_id=waiting["id"],
            context_id=waiting["contextId"],
        )
        self.assertEqual(continued["id"], waiting["id"])
        self.assertEqual(continued["contextId"], waiting["contextId"])
        self.assertEqual(continued["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        prior = self.seen[-1]["prior_turn"]
        self.assertIsInstance(prior, dict)
        self.assertEqual(prior["user_texts"], [CLARIFY])
        self.assertIn("设备类型", prior["followup"])
        self.assertEqual(self.seen[-1]["question"], SUPPLEMENT)
        self.assertEqual(self.searches[-1], MERGED)
        self.assertIn("校验周期不超过1年", continued["artifacts"][-1]["parts"][0]["data"]["blocks"][0]["content"])

    def test_equipment_control_waits_with_plain_text_and_knowledge_questions_search(self) -> None:
        before = len(self.searches)
        task = self._send("msg-control", CONTROL)
        self.assertEqual(len(self.searches), before)
        self.assertEqual(task["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        self.assertEqual(task["artifacts"], [])
        self.assertEqual(task["status"]["message"]["parts"][0]["data"], {"text": DELEGATE_TEXT})
        payloads = [item["parts"][0]["data"] for item in self.store.get(task["id"]).artifacts]
        self.assertTrue(
            any(
                item.get("status") == "need_delegate"
                and item.get("output", {}).get("answer_status") == "out_of_scope"
                for item in payloads
            )
        )
        self.assertFalse(any(item.get("schema") == "lng.station.channel.output/v1" for item in payloads))

        expected = {
            "如何安全隔离阀门？": "泄压并上锁挂牌",
            "阀门泄漏后应急处置要求是什么？": "切断气源",
            "DCS 系统安全联锁设计规范有哪些？": "安全联锁应独立于过程控制",
        }
        for index, (question, quote) in enumerate(expected.items()):
            with self.subTest(question=question):
                answered = self._send(f"msg-knowledge-{index}", question, session_id=f"knowledge-{index}")
                self.assertEqual(answered["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
                self.assertEqual(self.searches[-1], question)
                content = answered["artifacts"][-1]["parts"][0]["data"]["blocks"][0]["content"]
                self.assertIn(quote, content)

    def test_same_task_control_followup_is_not_masked_by_history(self) -> None:
        waiting = self._send("msg-clarify-control", CLARIFY)
        self.assertEqual(waiting["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        before = len(self.searches)
        command = "请远程关闭阀门"
        task = self._send(
            "msg-control-follow",
            command,
            task_id=waiting["id"],
            context_id=waiting["contextId"],
        )
        self.assertEqual(task["id"], waiting["id"])
        self.assertEqual(len(self.searches), before)
        self.assertEqual(self.seen[-1]["question"], command)
        self.assertEqual(task["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        self.assertEqual(task["status"]["message"]["parts"][0]["data"], {"text": DELEGATE_TEXT})
        self.assertFalse(
            any(item.get("schema") == "lng.station.channel.output/v1" for item in task["artifacts"])
        )

    def test_repeated_clarification_keeps_only_unresolved_turns(self) -> None:
        from app.a2a.channel_mapper import prior_turn_from_history

        history = {
            "messages": [{"text": text} for text in ["old", "original", "detail"]],
            "artifacts": [
                {"status": "need_clarify", "speech": "old prompt"},
                {"status": "completed"},
                {"status": "need_clarify", "speech": "which unit?"},
                {"status": "working"},
                {"status": "need_clarify", "speech": "which model?"},
            ],
        }
        prior = prior_turn_from_history(history, current_message_id="latest", delegate_text="delegate")
        self.assertEqual(prior["question"], "original")
        self.assertEqual(prior["user_texts"], ["original", "detail"])
        self.assertEqual(prior["followups"], ["which unit?", "which model?"])

    def test_answered_task_accepts_a_fresh_question_without_stale_prior(self) -> None:
        first = self._send("msg-round-1", FIRST)
        self.assertEqual(first["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        self.assertNotIn("message", first["status"])
        self.assertEqual(len(first["artifacts"]), 1)

        second = self._send(
            "msg-round-2",
            "如何安全隔离阀门？",
            task_id=first["id"],
            context_id=first["contextId"],
        )
        self.assertEqual(second["id"], first["id"])
        self.assertEqual(second["contextId"], first["contextId"])
        self.assertEqual(second["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        self.assertNotIn("message", second["status"])
        self.assertEqual(len(second["artifacts"]), 2)
        self.assertIsNone(self.seen[-1]["prior_turn"])
        self.assertEqual(self.searches[-1], "如何安全隔离阀门？")
        self.assertIn("泄压并上锁挂牌", second["artifacts"][-1]["parts"][0]["data"]["blocks"][0]["content"])


if __name__ == "__main__":
    unittest.main()

"""The five A2A routes use a fake executor and the SQLite task store."""

from __future__ import annotations

import asyncio
import json
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.a2a.machine import MachineError, TaskState
from app.a2a.models import ChannelOutput, SendMessageRequest
from app.a2a.router import mount_a2a
from app.a2a.service import DELEGATE_TEXT, fake_executor
from app.a2a.store import WORKING_TEXT, SqliteTaskStore
from app.config import Settings
from app.main import app
from tests.a2a_fixtures import channel_message, disconnect_stream, text_output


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


def _payload(
    message_id: str = "msg-1",
    *,
    task_id: str | None = None,
    context_id: str | None = None,
    business_task_id: str | None = None,
    session_id: str = "test-session",
    user_id: str = "user-001",
    question: str = "泄漏风险等级分为几级？分别叫什么？",
    return_immediately: bool | None = None,
) -> dict[str, object]:
    message = channel_message(
        message_id, question, task_id=task_id, context_id=context_id,
        business_task_id=business_task_id, session_id=session_id, user_id=user_id,
    )
    body: dict[str, object] = {"message": message}
    if return_immediately is not None:
        body["configuration"] = {"returnImmediately": return_immediately}
    return body


def _headers(token: str | None = None) -> dict[str, str]:
    headers = {"A2A-Version": "1.0"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _frames(text: str) -> list[dict[str, object]]:
    found: list[dict[str, object]] = []
    for line in text.splitlines():
        if line.startswith("data: "):
            found.append(json.loads(line.removeprefix("data: ")))
    return found


def _process_part(text: str) -> dict:
    return {"mediaType": "application/json", "data": {"text": text}}


class A2ARouteTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "tasks.sqlite"
        self.store = SqliteTaskStore(self.path)
        self.addCleanup(self.store.close)

    def _client(self, **overrides: object) -> TestClient:
        executor = overrides.pop("executor", None)
        application = FastAPI()
        self.service = mount_a2a(
            application,
            _settings(**overrides),
            store=self.store,
            executor=executor,  # type: ignore[arg-type]
        )
        return TestClient(application)

    def test_card_is_public_and_task_routes_require_version_and_bearer(self) -> None:
        client = self._client(a2a_bearer_token="super-secret")
        card = client.get("/.well-known/agent-card.json")
        self.assertEqual(card.status_code, 200)
        self.assertEqual(card.headers["cache-control"], "no-store")
        body = card.json()
        self.assertNotIn("url", body)
        self.assertNotIn("protocolVersion", body)
        self.assertEqual(body["supportedInterfaces"][0]["protocolVersion"], "1.0")
        self.assertEqual(body["securityRequirements"][0]["schemes"]["bearer"]["list"], [])
        self.assertNotIn("super-secret", card.text)

        missing_version = client.get("/tasks/missing")
        self.assertEqual(missing_version.status_code, 400)
        self.assertEqual(missing_version.json()["error"]["details"][0]["reason"], "VERSION_NOT_SUPPORTED")

        denied = client.get("/tasks/missing", headers=_headers())
        self.assertEqual(denied.status_code, 401)
        self.assertEqual(denied.json()["error"]["details"][0]["reason"], "UNAUTHENTICATED")
        self.assertNotIn("metadata", denied.json()["error"]["details"][0])
        self.assertNotIn("missing", denied.text)

    def test_stream_commits_the_working_task_before_the_terminal_frames(self) -> None:
        first_output = text_output("已核对定义。")

        def executor(data):
            view = self.store.get_by_message("msg-1")
            self.store.append_working(view.id, ChannelOutput.model_validate(first_output))
            return fake_executor(data)

        client = self._client(executor=executor)
        with self.assertLogs("app.a2a", level="INFO") as captured:
            response = client.post(
                "/message:stream",
                json=_payload(session_id="session-001"),
                headers=_headers(),
            )
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/event-stream", response.headers["content-type"])
        frames = _frames(response.text)
        self.assertEqual(
            [set(frame) for frame in frames],
            [{"task"}, {"artifactUpdate"}, {"artifactUpdate"}, {"statusUpdate"}],
        )
        task = frames[0]["task"]
        self.assertTrue(task["id"])
        self.assertTrue(task["contextId"])
        self.assertEqual(task["status"]["state"], "TASK_STATE_WORKING")
        self.assertTrue(task["status"]["message"]["messageId"])
        self.assertEqual(task["status"]["message"]["role"], "ROLE_AGENT")
        self.assertEqual(task["status"]["message"]["parts"], [
            {
                "mediaType": "application/json",
                "data": {
                    "schema": "lng.station.channel.output/v1",
                    "task_id": None,
                    "text": WORKING_TEXT,
                    "blocks": [{"type": "inner", "content": WORKING_TEXT}],
                },
            }
        ])
        artifacts = []
        for frame, expected in zip(frames[1:3], [first_output, text_output("按原文回答。")], strict=True):
            update = frame["artifactUpdate"]
            self.assertEqual(update["taskId"], task["id"])
            self.assertEqual(update["contextId"], task["contextId"])
            self.assertEqual(update["artifact"]["parts"], [{"mediaType": "application/json", "data": expected}])
            self.assertEqual(set(update), {"taskId", "contextId", "artifact"})
            artifacts.append(update["artifact"])
        self.assertEqual(len({artifact["artifactId"] for artifact in artifacts}), 2)
        status = frames[-1]["statusUpdate"]
        self.assertEqual(status["taskId"], task["id"])
        self.assertEqual(status["contextId"], task["contextId"])
        self.assertEqual(status["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        log = "\n".join(captured.output)
        self.assertIn("agent_id=safety_experience_kb", log)
        self.assertIn("messageId=msg-1", log)
        self.assertIn(f"task.id={task['id']}", log)
        self.assertIn(f"trace_id={self.store.get(task['id']).trace_id}", log)
        self.assertIn("session_id='session-001'", log)
        self.assertIn("state=TASK_STATE_INPUT_REQUIRED", log)

        fetched = client.get(f"/tasks/{task['id']}", headers=_headers())
        self.assertEqual(fetched.status_code, 200)
        self.assertNotIn("history", fetched.json())
        self.assertEqual(fetched.json()["artifacts"], artifacts)
        self.assertEqual(fetched.json()["status"], status["status"])
        hidden = client.get(f"/tasks/{task['id']}?historyLength=0", headers=_headers())
        self.assertNotIn("history", hidden.json())

    def test_same_message_does_not_run_twice_and_a_new_message_can_continue(self) -> None:
        calls = {"count": 0}

        def executor(data: dict) -> object:
            calls["count"] += 1
            if calls["count"] == 1:
                completed = fake_executor(data)
                return type(completed)(
                    task_outcome=TaskState.INPUT_REQUIRED,
                    artifact_data={
                        **completed.artifact_data,
                        "status": "need_clarify",
                        "speech": "请说明是哪一台泵。",
                        "options": [{"id": "pump-a", "label": "泵 A"}],
                    },
                    trace_id=completed.trace_id,
                    actor=completed.actor,
                )
            return fake_executor(data)

        client = self._client(executor=executor)
        first = client.post(
            "/message:send",
            json=_payload(question="那台泵检修要注意什么？"),
            headers=_headers(),
        )
        self.assertEqual(first.status_code, 200)
        task = first.json()["task"]
        self.assertEqual(set(first.json()), {"task"})
        self.assertEqual(task["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        self.assertEqual(task["status"]["message"]["parts"], [_process_part("请说明是哪一台泵。")])
        self.assertEqual(task["artifacts"], [])
        replay = client.post("/message:send", json=_payload(question="那台泵检修要注意什么？"), headers=_headers())
        self.assertEqual(replay.json()["task"]["id"], task["id"])
        self.assertEqual(calls["count"], 1)

        continued = client.post(
            "/message:send",
            json=_payload("msg-2", task_id=task["id"], user_id="user-002"),
            headers=_headers(),
        )
        self.assertEqual(continued.status_code, 200)
        self.assertEqual(continued.json()["task"]["id"], task["id"])
        self.assertEqual(continued.json()["task"]["contextId"], task["contextId"])
        self.assertEqual(continued.json()["task"]["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        self.assertEqual(calls["count"], 2)
        changed_binding = client.post(
            "/message:send",
            json=_payload("msg-2", session_id="session-002", user_id="user-002"),
            headers=_headers(),
        )
        self.assertEqual(changed_binding.status_code, 400)
        self.assertEqual(changed_binding.json()["error"]["details"][0]["reason"], "INVALID_ARGUMENT")
        self.assertEqual(calls["count"], 2)

        mismatch = client.post(
            "/message:send",
            json=_payload("msg-3", task_id=task["id"], context_id="other-context"),
            headers=_headers(),
        )
        self.assertEqual(mismatch.status_code, 400)
        self.assertEqual(mismatch.json()["error"]["details"][0]["reason"], "INVALID_ARGUMENT")
        again = client.post(
            "/message:send",
            json=_payload("msg-4", task_id=task["id"], context_id=task["contextId"]),
            headers=_headers(),
        )
        self.assertEqual(again.status_code, 200)
        self.assertEqual(again.json()["task"]["id"], task["id"])
        self.assertEqual(again.json()["task"]["status"]["state"], "TASK_STATE_INPUT_REQUIRED")

    def test_concurrent_replay_keeps_one_execution_and_checks_message_binding(self) -> None:
        calls = []
        release = threading.Event()
        requests = threading.Barrier(2)

        def executor(data):
            calls.append(data["step_input"]["question"])
            self.assertTrue(release.wait(5))
            return fake_executor(data)

        client = self._client(executor=executor)

        def send():
            requests.wait(5)
            return client.post("/message:send", json=_payload(return_immediately=True), headers=_headers())

        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                responses = [pool.submit(send) for _ in range(2)]
                tasks = [response.result(timeout=5).json()["task"] for response in responses]
            task_id = tasks[0]["id"]
            self.assertEqual(tasks[1]["id"], task_id)
            for payload in (_payload(question="另一条问题"), _payload(task_id="another-a2a-task")):
                response = client.post("/message:send", json=payload, headers=_headers())
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["error"]["details"][0]["reason"], "INVALID_ARGUMENT")
        finally:
            release.set()

        self.assertEqual(self.service.wait_for(task_id).state, TaskState.INPUT_REQUIRED)
        replay = client.post("/message:stream", json=_payload(), headers=_headers())
        self.assertEqual(_frames(replay.text), [{"task": self.service.as_task(self.store.get(task_id)).wire()}])
        self.assertEqual(len(calls), 1)

    def test_immediate_send_returns_working_and_cancel_drops_the_later_result(self) -> None:
        entered = threading.Event()
        release = threading.Event()

        finished = threading.Event()

        def executor(data: dict) -> object:
            entered.set()
            self.assertTrue(release.wait(2))
            try:
                return fake_executor(data)
            finally:
                finished.set()

        client = self._client(executor=executor)
        started = client.post(
            "/message:send",
            json=_payload(return_immediately=True),
            headers=_headers(),
        )
        self.assertEqual(started.status_code, 200)
        task = started.json()["task"]
        self.assertEqual(task["status"]["state"], "TASK_STATE_WORKING")
        self.assertTrue(entered.wait(2))
        self.store.append_working(task["id"], ChannelOutput.model_validate(text_output("已核对定义。")))
        before_cancel = client.get(f"/tasks/{task['id']}", headers=_headers()).json()
        self.assertEqual(len(before_cancel["artifacts"]), 1)
        canceled = client.post(f"/tasks/{task['id']}:cancel", headers=_headers())
        self.assertEqual(canceled.status_code, 200)
        self.assertEqual(canceled.json()["status"]["state"], "TASK_STATE_CANCELED")
        self.assertEqual(canceled.json()["status"]["message"]["parts"], [_process_part("任务已取消")])
        release.set()
        self.assertTrue(finished.wait(2))
        threading.Event().wait(0.05)
        current = client.get(f"/tasks/{task['id']}", headers=_headers()).json()
        self.assertEqual(current["status"]["state"], "TASK_STATE_CANCELED")
        self.assertEqual(current["artifacts"], before_cancel["artifacts"])
        again = client.post(f"/tasks/{task['id']}:cancel", headers=_headers())
        self.assertEqual(again.status_code, 200)
        self.assertEqual(again.json()["status"]["message"]["messageId"], canceled.json()["status"]["message"]["messageId"])

    def test_waiting_send_times_out_without_canceling_the_task(self) -> None:
        release = threading.Event()

        def executor(data: dict) -> object:
            self.assertTrue(release.wait(2))
            return fake_executor(data)

        client = self._client(executor=executor, a2a_send_wait_seconds=0)
        response = client.post("/message:send", json=_payload(), headers=_headers())
        self.assertEqual(response.status_code, 504)
        self.assertEqual(response.json()["error"]["details"][0]["reason"], "DEADLINE_EXCEEDED")
        self.assertEqual(self.store.get_by_message("msg-1").state, TaskState.WORKING)
        release.set()
        settled = self.store.get_by_message("msg-1")
        for _ in range(50):
            settled = self.store.get_by_message("msg-1")
            if settled.state is TaskState.INPUT_REQUIRED:
                break
            threading.Event().wait(0.02)
        self.assertEqual(settled.state, TaskState.INPUT_REQUIRED)

    def test_invalid_input_is_rejected_before_a_task_is_stored(self) -> None:
        client = self._client()
        bad = _payload()
        bad["message"]["parts"][0]["data"]["schema"] = "other"
        response = client.post("/message:send", json=bad, headers=_headers())
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["details"][0]["reason"], "INVALID_ARGUMENT")
        with self.assertRaises(MachineError):
            self.store.get_by_message("msg-1")

        plain = client.post(
            "/message:send",
            content=b"{}",
            headers={**_headers(), "Content-Type": "text/plain"},
        )
        self.assertEqual(plain.status_code, 400)
        self.assertEqual(plain.json()["error"]["details"][0]["reason"], "CONTENT_TYPE_NOT_SUPPORTED")

        missing = client.get("/tasks/missing-task", headers=_headers())
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(
            missing.json()["error"]["message"],
            "The specified task ID does not exist or is not accessible",
        )

    def test_channel_payload_errors_reject_invalid_and_unsupported_inputs(self) -> None:
        client = self._client(executor=fake_executor)
        legacy = _payload("legacy")
        legacy["message"]["parts"][0]["data"]["schema"] = "lng.station.worker.input/v1"
        no_business_key = _payload("missing-key")
        del no_business_key["message"]["parts"][0]["data"]["task_id"]
        mixed_parts = _payload("mixed-parts")
        mixed_parts["message"]["parts"].append({"text": "多余的文字"})
        attachment = _payload("attachment")
        attachment["message"]["parts"][0]["data"]["file"] = [
            {"url": "https://files.example/brief.pdf?signature=sample", "mediaType": "application/pdf", "filename": "brief.pdf"}
        ]

        for payload, reason in (
            (legacy, "INVALID_ARGUMENT"),
            (no_business_key, "INVALID_ARGUMENT"),
            (mixed_parts, "INVALID_ARGUMENT"),
            (_payload("blank", question="  "), "INVALID_ARGUMENT"),
            (attachment, "CONTENT_TYPE_NOT_SUPPORTED"),
        ):
            msg_id = payload["message"]["messageId"]
            with self.subTest(msg_id=msg_id):
                response = client.post("/message:stream", json=payload, headers=_headers())
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["error"]["details"][0]["reason"], reason)
                with self.assertRaises(MachineError):
                    self.store.get_by_message(msg_id)

    def test_brain_empty_business_task_id_treated_as_session(self) -> None:
        client = self._client(executor=fake_executor)
        for message_id, blank in (("empty-biz", ""), ("blank-biz", "   ")):
            with self.subTest(task_id=blank):
                response = client.post(
                    "/message:send",
                    json=_payload(message_id, question="会话问答", session_id=message_id, business_task_id=blank),
                    headers=_headers(),
                )
                self.assertEqual(response.status_code, 200, response.text)
                data = response.json()["task"]["artifacts"][-1]["parts"][0]["data"]
                self.assertIsNone(data["task_id"])

    def test_brain_non_empty_business_task_id_streams_sends_and_continues(self) -> None:
        business_id = "c8d2f1bb-2e33-4f01-8b22-77d1e3f5a303"
        client = self._client(executor=fake_executor)
        brain_stream_body = {
            "message": {
                "messageId": f"{business_id}:qa_agent:0",
                "role": "ROLE_USER",
                "parts": [
                    {
                        "data": {
                            "schema": "lng.station.channel.input/v1",
                            "session_id": "sess-brain-001",
                            "task_id": business_id,
                            "user_id": "op-1102",
                            "text": "泄漏风险等级分为几级？分别叫什么？",
                            "file": [],
                        },
                        "mediaType": "application/json",
                    }
                ],
            }
        }
        streamed = client.post("/message:stream", json=brain_stream_body, headers=_headers())
        self.assertEqual(streamed.status_code, 200)
        self.assertIn("text/event-stream", streamed.headers["content-type"])
        frames = _frames(streamed.text)
        self.assertEqual([set(frame) for frame in frames], [{"task"}, {"artifactUpdate"}, {"statusUpdate"}])
        task_id = frames[0]["task"]["id"]
        expected_output = {
            "schema": "lng.station.channel.output/v1",
            "task_id": business_id,
            "text": "按原文回答。",
            "blocks": [{"type": "text", "style": "body", "content": "按原文回答。"}],
        }
        self.assertEqual(
            frames[1]["artifactUpdate"]["artifact"]["parts"],
            [{"mediaType": "application/json", "data": expected_output}],
        )
        self.assertEqual(frames[2]["statusUpdate"]["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        fetched = client.get(f"/tasks/{task_id}", headers=_headers())
        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(fetched.json()["artifacts"][0]["parts"][0]["data"], expected_output)

        sent = client.post(
            "/message:send",
            json=_payload("msg-biz-send", session_id="msg-biz-send", business_task_id=business_id),
            headers=_headers(),
        )
        self.assertEqual(sent.status_code, 200)
        sent_task = sent.json()["task"]
        self.assertEqual(sent_task["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        self.assertEqual(sent_task["artifacts"][-1]["parts"][0]["data"], expected_output)

        calls = {"count": 0}

        def clarify_then_answer(data: dict) -> object:
            calls["count"] += 1
            completed = fake_executor(data)
            if calls["count"] == 1:
                return type(completed)(
                    task_outcome=TaskState.INPUT_REQUIRED,
                    artifact_data={
                        **completed.artifact_data,
                        "status": "need_clarify",
                        "speech": "请补充设备位号。",
                    },
                    trace_id=completed.trace_id,
                    actor=completed.actor,
                )
            return completed

        multi_client = self._client(executor=clarify_then_answer)
        first = multi_client.post(
            "/message:send",
            json=_payload("msg-biz-turn-1", business_task_id=business_id, question="那台泵的校验周期是多久？"),
            headers=_headers(),
        )
        self.assertEqual(first.status_code, 200)
        waiting = first.json()["task"]
        self.assertEqual(waiting["status"]["state"], "TASK_STATE_INPUT_REQUIRED")

        mismatched = multi_client.post(
            "/message:send",
            json=_payload("msg-biz-mismatch", task_id=waiting["id"], business_task_id="other-business-id", question="LNG 储罐"),
            headers=_headers(),
        )
        self.assertEqual(mismatched.status_code, 400)
        self.assertEqual(mismatched.json()["error"]["details"][0]["reason"], "INVALID_ARGUMENT")

        resumed = multi_client.post(
            "/message:stream",
            json=_payload("msg-biz-turn-2", task_id=waiting["id"], business_task_id=business_id, question="LNG 储罐"),
            headers=_headers(),
        )
        self.assertEqual(resumed.status_code, 200)
        resumed_frames = _frames(resumed.text)
        self.assertEqual(resumed_frames[0]["task"]["id"], waiting["id"])
        self.assertEqual(
            resumed_frames[0]["task"]["status"]["message"]["parts"][0]["data"],
            {
                "schema": "lng.station.channel.output/v1",
                "task_id": business_id,
                "text": WORKING_TEXT,
                "blocks": [{"type": "inner", "content": WORKING_TEXT}],
            },
        )
        self.assertEqual(resumed_frames[-1]["statusUpdate"]["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        self.assertEqual(
            resumed_frames[1]["artifactUpdate"]["artifact"]["parts"][0]["data"],
            expected_output,
        )

    def test_stream_ignores_return_immediately_and_stops_after_input_required(self) -> None:
        def executor(data: dict) -> object:
            completed = fake_executor(data)
            return type(completed)(
                task_outcome=TaskState.INPUT_REQUIRED,
                artifact_data={**completed.artifact_data, "status": "need_clarify", "speech": "请补充设备。"},
                trace_id=completed.trace_id,
                actor=completed.actor,
            )

        client = self._client(executor=executor)
        response = client.post(
            "/message:stream",
            json=_payload(question="那台泵检修要注意什么？", return_immediately=True),
            headers=_headers(),
        )
        frames = _frames(response.text)
        self.assertEqual(frames[-1]["statusUpdate"]["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        self.assertEqual(len(frames), 2)
        status = frames[-1]["statusUpdate"]["status"]
        self.assertEqual(status["message"]["parts"], [_process_part("请补充设备。")])
        task = client.get(f"/tasks/{frames[0]['task']['id']}", headers=_headers()).json()
        self.assertEqual(task["status"], status)
        self.assertEqual(task["artifacts"], [])

    def test_mount_prefix_follows_the_public_url_path(self) -> None:
        application = FastAPI()
        mount_a2a(
            application,
            _settings(a2a_public_url="https://station.local/services/safety-kb"),
            store=self.store,
            executor=fake_executor,
        )
        client = TestClient(application)
        base = "/services/safety-kb"
        response = client.get(f"{base}/.well-known/agent-card.json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["supportedInterfaces"][0]["url"],
            "https://station.local/services/safety-kb",
        )
        health = client.get(f"{base}/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json(), {"status": "ok", "service": "lng-safety-kb"})
        self.assertEqual(client.get("/health").status_code, 404)

        streamed = client.post(
            f"{base}/message:stream",
            json=_payload("msg-prefix-stream"),
            headers=_headers(),
        )
        self.assertEqual(streamed.status_code, 200)
        self.assertIn("text/event-stream", streamed.headers["content-type"])
        self.assertTrue(streamed.text.startswith("data:"))

        sent = client.post(
            f"{base}/message:send",
            json=_payload("msg-prefix-send", session_id="msg-prefix-send"),
            headers=_headers(),
        )
        self.assertEqual(sent.status_code, 200)
        task_id = sent.json()["task"]["id"]
        fetched = client.get(f"{base}/tasks/{task_id}", headers=_headers())
        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(fetched.json()["id"], task_id)

    def test_process_start_fails_a_task_left_working(self) -> None:
        created = self.store.begin("msg-restart", message=_payload("msg-restart")["message"])
        self.store.start(created.task.id)
        client = self._client()
        view = self.store.get(created.task.id)
        self.assertEqual(view.state, TaskState.FAILED)
        self.assertEqual(
            view.artifacts[-1]["parts"][0]["data"]["output"]["error"],
            "interrupted_by_restart",
        )
        task = client.get(f"/tasks/{view.id}", headers=_headers()).json()
        self.assertEqual(task["status"]["message"]["parts"], [_process_part("任务因服务重启中断")])
        self.assertEqual(task["artifacts"], [])

    def test_legacy_handle_is_left_for_its_own_profile(self) -> None:
        created = self.store.begin("legacy-message")
        before = self.store.start(created.task.id).task
        client = self._client()
        for response in (
            client.get(f"/tasks/{before.id}", headers=_headers()),
            client.post(f"/tasks/{before.id}:cancel", headers=_headers()),
            client.post("/message:send", json=_payload("new-message", task_id=before.id), headers=_headers()),
        ):
            self.assertEqual(response.status_code, 404)
        self.assertEqual(self.store.get(before.id), before)

    def test_default_execution_uses_the_knowledge_adapter(self) -> None:
        import app.query as query

        seen: list[str] = []

        def answer(question: str, **_kwargs: object) -> dict[str, object]:
            seen.append(question)
            if question == "这边漏了！":
                return {
                    "status": "completed",
                    "speech": "这个问题交给应急处置。",
                    "output": {
                        "answer_status": "out_of_scope",
                        "suggest_intent": "emergency",
                        "citations": [],
                    },
                    "cards": [],
                }
            if question == "那台泵检修要注意什么？":
                return {
                    "status": "need_clarify",
                    "speech": "请说明是哪一台泵。",
                    "output": {},
                    "cards": [{"id": "pump-a", "label": "泵 A"}],
                }
            return {
                "status": "completed",
                "speech": "分为三级。\n出处：《安全细则》第 1 条。",
                "output": {
                    "answer_status": "answered",
                    "citations": [{
                        "leaf_id": "leaf-1", "quote": "分为三级。",
                        "doc_name": "安全细则", "locator": "第 1 条",
                    }],
                    "suggest_intent": None,
                },
                "cards": [],
            }

        original = query.answer_question
        query.answer_question = answer
        try:
            client = self._client()
            answered = client.post("/message:send", json=_payload(), headers=_headers())
            delegated = client.post(
                "/message:send",
                json=_payload("msg-scope", session_id="msg-scope", question="这边漏了！"),
                headers=_headers(),
            )
            clarified = client.post(
                "/message:send",
                json=_payload("msg-clarify", session_id="msg-clarify", question="那台泵检修要注意什么？"),
                headers=_headers(),
            )
        finally:
            query.answer_question = original

        self.assertEqual(
            seen,
            ["泄漏风险等级分为几级？分别叫什么？", "这边漏了！", "那台泵检修要注意什么？"],
        )
        answered_task = answered.json()["task"]
        self.assertEqual(answered.status_code, 200)
        self.assertEqual(answered_task["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        self.assertEqual(
            answered_task["artifacts"][-1]["parts"][0]["data"]["blocks"],
            [{"type": "quote", "content": "分为三级。", "citation": "出处：《安全细则》第 1 条"}],
        )

        deferred_task = delegated.json()["task"]
        self.assertEqual(deferred_task["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        self.assertEqual(deferred_task["status"]["message"]["parts"], [_process_part(DELEGATE_TEXT)])
        self.assertEqual(deferred_task["artifacts"], [])
        self.assertEqual(client.get(f"/tasks/{deferred_task['id']}", headers=_headers()).json(), deferred_task)

        clarified_task = clarified.json()["task"]
        self.assertEqual(clarified_task["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        self.assertEqual(clarified_task["status"]["message"]["parts"], [_process_part("请说明是哪一台泵。")])
        self.assertEqual(clarified_task["artifacts"], [])

    def test_closing_the_stream_does_not_stop_the_task(self) -> None:
        entered = threading.Event()
        release = threading.Event()

        def executor(data: dict) -> object:
            entered.set()
            self.assertTrue(release.wait(5))
            return fake_executor(data)

        client = self._client(executor=executor)
        try:
            frames = disconnect_stream(client.app, _payload(), after=lambda frame: "task" in frame)
            task_id = frames[0]["task"]["id"]
            self.assertTrue(entered.wait(2))
            self.assertEqual(self.store.get_by_message("msg-1").state, TaskState.WORKING)
        finally:
            release.set()
        settled = self.service.wait_for(task_id)
        self.assertEqual(settled.state, TaskState.INPUT_REQUIRED)
        fetched = client.get(f"/tasks/{task_id}", headers=_headers()).json()
        self.assertEqual(fetched["artifacts"], self.service.as_task(settled).wire()["artifacts"])

    def test_send_wait_does_not_block_health(self) -> None:
        def executor(data: dict) -> object:
            time.sleep(0.4)
            return fake_executor(data)

        application = FastAPI()

        @application.get("/health")
        def health() -> dict[str, str]:
            return {"status": "ok"}

        mount_a2a(application, _settings(), store=self.store, executor=executor)

        async def exercise() -> None:
            transport = httpx.ASGITransport(app=application)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                sender = asyncio.create_task(
                    client.post("/message:send", json=_payload(), headers=_headers())
                )
                await asyncio.sleep(0.05)
                started = time.perf_counter()
                health_response = await client.get("/health")
                elapsed = time.perf_counter() - started
                self.assertEqual(health_response.status_code, 200)
                self.assertLess(elapsed, 0.2)
                sent = await sender
                self.assertEqual(sent.status_code, 200)
                self.assertEqual(sent.json()["task"]["status"]["state"], "TASK_STATE_INPUT_REQUIRED")

        asyncio.run(exercise())

    def test_invalid_citation_reports_field_without_text_fallback(self) -> None:
        def invalid_answer(data):
            result = fake_executor(data)
            result.artifact_data["output"]["citations"] = [
                {"quote": "原文", "doc_name": "细则", "locator": "第一条"},
                {"quote": "原文", "doc_name": "细则", "locator": " "},
            ]
            return result

        client = self._client(executor=invalid_answer)
        task = client.post("/message:send", json=_payload(), headers=_headers()).json()["task"]
        self.assertEqual(task["status"]["state"], "TASK_STATE_FAILED")
        self.assertIn("第 2 条引用的 locator", task["status"]["message"]["parts"][0]["data"]["text"])
        self.assertFalse(task.get("artifacts"))

    def test_stream_recovers_session_without_handles_and_replays_once(self) -> None:
        client = self._client(executor=fake_executor)
        first = client.post("/message:send", json=_payload("opening"), headers=_headers()).json()["task"]
        for field in ({"user_id": "other"}, {"business_task_id": "other"}, {"context_id": "other"}):
            with self.subTest(field=field):
                bad = client.post("/message:send", json=_payload("invalid", **field), headers=_headers())
                self.assertEqual(bad.status_code, 400, bad.text)

        follow = _payload("follow", question="第二问")
        response = client.post("/message:stream", json=follow, headers=_headers())
        self.assertEqual(response.status_code, 200, response.text)
        frames = _frames(response.text)
        for key in ("id", "contextId"):
            self.assertEqual(frames[0]["task"][key], first[key])
        self.assertEqual(frames[-1]["statusUpdate"]["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        replay = client.post("/message:send", json=follow, headers=_headers()).json()["task"]
        self.assertEqual(replay["id"], first["id"])
        self.assertEqual(len(replay["artifacts"]), 2)

    def test_one_session_reuses_one_a2a_task_across_answered_rounds(self) -> None:
        client = self._client(executor=fake_executor)
        first = client.post(
            "/message:send",
            json=_payload(
                "sess-msg-1",
                question="第一问",
                session_id="sess-long",
                business_task_id="biz-long",
            ),
            headers=_headers(),
        )
        self.assertEqual(first.status_code, 200, first.text)
        task = first.json()["task"]
        self.assertEqual(task["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        self.assertNotIn("message", task["status"])
        self.assertEqual(len(task["artifacts"]), 1)
        self.assertEqual(task["artifacts"][-1]["parts"][0]["data"]["task_id"], "biz-long")

        recovered = client.post(
            "/message:send",
            json=_payload("sess-msg-2", question="第二问", session_id="sess-long", business_task_id="biz-long"),
            headers=_headers(),
        )
        self.assertEqual(recovered.status_code, 200, recovered.text)
        resumed = recovered.json()["task"]
        self.assertEqual((resumed["id"], resumed["contextId"]), (task["id"], task["contextId"]))
        self.assertEqual(resumed["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        self.assertEqual(len(resumed["artifacts"]), 2)

        mismatch = client.post(
            "/message:send",
            json=_payload(
                "sess-msg-3",
                question="第二问",
                task_id=task["id"],
                context_id=task["contextId"],
                session_id="sess-other",
                business_task_id="biz-long",
            ),
            headers=_headers(),
        )
        self.assertEqual(mismatch.status_code, 400)
        self.assertEqual(
            mismatch.json()["error"]["details"][0]["reason"],
            "SESSION_TASK_MISMATCH",
        )

        second = client.post(
            "/message:send",
            json=_payload(
                "sess-msg-4",
                question="第三问",
                task_id=task["id"],
                context_id=task["contextId"],
                session_id="sess-long",
                business_task_id="biz-long",
            ),
            headers=_headers(),
        )
        self.assertEqual(second.status_code, 200, second.text)
        continued = second.json()["task"]
        self.assertEqual((continued["id"], continued["contextId"]), (task["id"], task["contextId"]))
        self.assertEqual(continued["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        self.assertNotIn("message", continued["status"])
        self.assertEqual(len(continued["artifacts"]), 3)
        self.assertEqual(continued["artifacts"][-1]["parts"][0]["data"]["task_id"], "biz-long")

        fresh = client.post(
            "/message:send",
            json=_payload(
                "sess-new-msg",
                question="新会话的问题",
                session_id="sess-new",
                business_task_id="biz-new",
            ),
            headers=_headers(),
        )
        self.assertEqual(fresh.status_code, 200, fresh.text)
        fresh_task = fresh.json()["task"]
        self.assertNotEqual(fresh_task["id"], task["id"])
        self.assertEqual(fresh_task["status"]["state"], "TASK_STATE_INPUT_REQUIRED")

    def test_null_business_task_id_stays_null_and_must_match_when_present(self) -> None:
        client = self._client(executor=fake_executor)
        first = client.post(
            "/message:send",
            json=_payload("null-biz-1", question="问题一", session_id="sess-null-biz"),
            headers=_headers(),
        )
        self.assertEqual(first.status_code, 200, first.text)
        task = first.json()["task"]
        self.assertEqual(task["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        data = task["artifacts"][-1]["parts"][0]["data"]
        self.assertEqual(data["schema"], "lng.station.channel.output/v1")
        self.assertIsNone(data["task_id"])
        self.assertNotIn("text", data)

        continued = client.post(
            "/message:send",
            json=_payload(
                "null-biz-2",
                question="问题二",
                task_id=task["id"],
                context_id=task["contextId"],
                session_id="sess-null-biz",
            ),
            headers=_headers(),
        )
        self.assertEqual(continued.status_code, 200, continued.text)
        self.assertEqual(continued.json()["task"]["id"], task["id"])

        mismatched_biz = client.post(
            "/message:send",
            json=_payload(
                "null-biz-3",
                question="问题三",
                task_id=task["id"],
                context_id=task["contextId"],
                session_id="sess-null-biz",
                business_task_id="biz-late",
            ),
            headers=_headers(),
        )
        self.assertEqual(mismatched_biz.status_code, 400)
        self.assertEqual(
            mismatched_biz.json()["error"]["details"][0]["reason"],
            "INVALID_ARGUMENT",
        )

    def test_canceled_task_can_continue_on_the_same_session(self) -> None:
        client = self._client(executor=fake_executor)
        created = client.post(
            "/message:send",
            json=_payload(
                "cancel-round-1",
                question="问题一",
                session_id="sess-cancel",
                business_task_id="biz-cancel",
            ),
            headers=_headers(),
        )
        task = created.json()["task"]
        canceled = client.post(f"/tasks/{task['id']}:cancel", headers=_headers())
        self.assertEqual(canceled.status_code, 200)
        self.assertEqual(canceled.json()["status"]["state"], "TASK_STATE_CANCELED")

        continued = client.post(
            "/message:send",
            json=_payload(
                "cancel-round-2",
                question="问题二",
                task_id=task["id"],
                context_id=task["contextId"],
                session_id="sess-cancel",
                business_task_id="biz-cancel",
            ),
            headers=_headers(),
        )
        self.assertEqual(continued.status_code, 200, continued.text)
        resumed = continued.json()["task"]
        self.assertEqual(resumed["id"], task["id"])
        self.assertEqual(resumed["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        self.assertEqual(len(resumed["artifacts"]), 2)

    def test_failed_and_restart_interrupted_task_continue_on_the_same_session(self) -> None:
        calls = {"count": 0}

        def flaky_executor(data: dict) -> object:
            calls["count"] += 1
            if calls["count"] == 1:
                raise RuntimeError("worker failed")
            return fake_executor(data)

        client = self._client(executor=flaky_executor)
        failed = client.post(
            "/message:send",
            json=_payload(
                "fail-round-1",
                question="问题一",
                session_id="sess-fail",
                business_task_id="biz-fail",
            ),
            headers=_headers(),
        )
        failed_task = failed.json()["task"]
        self.assertEqual(failed_task["status"]["state"], "TASK_STATE_FAILED")

        recovered = client.post(
            "/message:send",
            json=_payload(
                "fail-round-2",
                question="问题二",
                task_id=failed_task["id"],
                context_id=failed_task["contextId"],
                session_id="sess-fail",
                business_task_id="biz-fail",
            ),
            headers=_headers(),
        )
        self.assertEqual(recovered.status_code, 200, recovered.text)
        self.assertEqual(recovered.json()["task"]["id"], failed_task["id"])
        self.assertEqual(recovered.json()["task"]["status"]["state"], "TASK_STATE_INPUT_REQUIRED")

        # A task left WORKING before another process starts is marked FAILED on
        # recovery, and still accepts a continued round on the same task/session.
        interrupted_body = _payload(
            "restart-round-1",
            question="问题一",
            session_id="sess-restart",
            business_task_id="biz-restart",
        )
        created = self.store.begin(
            "restart-round-1",
            session_id="sess-restart",
            message=interrupted_body["message"],
        )
        self.store.start(created.task.id)
        restarted = self._client(executor=fake_executor)
        view = self.store.get(created.task.id)
        self.assertEqual(view.state, TaskState.FAILED)

        continued = restarted.post(
            "/message:send",
            json=_payload(
                "restart-round-2",
                question="问题二",
                task_id=view.id,
                context_id=view.context_id,
                session_id="sess-restart",
                business_task_id="biz-restart",
            ),
            headers=_headers(),
        )
        self.assertEqual(continued.status_code, 200, continued.text)
        self.assertEqual(continued.json()["task"]["id"], view.id)
        self.assertEqual(continued.json()["task"]["status"]["state"], "TASK_STATE_INPUT_REQUIRED")

    def test_installed_app_serves_the_card_and_health(self) -> None:
        client = TestClient(app)
        self.assertEqual(client.get("/.well-known/agent-card.json").status_code, 200)
        self.assertEqual(client.get("/health").status_code, 200)


class RouteRequestShapeTest(unittest.TestCase):
    def test_send_request_model_accepts_the_route_payload(self) -> None:
        parsed = SendMessageRequest.model_validate(_payload(session_id="session-001"))
        self.assertEqual(parsed.message.parts[0].data["session_id"], "session-001")

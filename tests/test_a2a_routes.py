"""The five A2A routes use a fake executor and the SQLite task store."""

from __future__ import annotations

import asyncio
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.a2a.machine import MachineError, TaskState
from app.a2a.models import SendMessageRequest
from app.a2a.router import mount_a2a
from app.a2a.service import WORKING_TEXT, fake_executor
from app.a2a.store import SqliteTaskStore
from app.config import Settings
from app.main import app


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "app_name": "lng-safety-kb",
        "app_env": "local",
        "llm_base_url": "",
        "llm_model": "",
        "llm_api_key": "",
        "bge_model_path": ".",
        "kingbase_url": "",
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
    question: str = "泄漏风险等级分为几级？分别叫什么？",
    return_immediately: bool | None = None,
) -> dict[str, object]:
    message: dict[str, object] = {
        "messageId": message_id,
        "role": "ROLE_USER",
        "parts": [
            {
                "mediaType": "application/json",
                "data": {
                    "schema": "lng.station.worker.input/v1",
                    "trace_id": "trace-001",
                    "actor": {"user_id": "user-001", "role": "main_operator"},
                    "contract": {"intent": "knowledge_qa"},
                    "step_input": {
                        "mode": "answer",
                        "question": question,
                        "question_type": "条款规定类",
                    },
                },
            }
        ],
    }
    if task_id is not None:
        message["taskId"] = task_id
    if context_id is not None:
        message["contextId"] = context_id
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
        client = self._client(executor=fake_executor)
        with self.assertLogs("app.a2a", level="INFO") as captured:
            response = client.post("/message:stream", json=_payload(), headers=_headers())
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/event-stream", response.headers["content-type"])
        frames = _frames(response.text)
        self.assertEqual([set(frame) for frame in frames], [{"task"}, {"artifactUpdate"}, {"statusUpdate"}])
        task = frames[0]["task"]
        self.assertTrue(task["id"])
        self.assertTrue(task["contextId"])
        self.assertEqual(task["status"]["state"], "TASK_STATE_WORKING")
        self.assertTrue(task["status"]["message"]["messageId"])
        self.assertEqual(task["status"]["message"]["role"], "ROLE_AGENT")
        self.assertEqual(task["status"]["message"]["parts"], [{"text": WORKING_TEXT}])
        artifact = frames[1]["artifactUpdate"]
        self.assertEqual(artifact["taskId"], task["id"])
        self.assertEqual(artifact["contextId"], task["contextId"])
        self.assertEqual(artifact["artifact"]["parts"][0]["mediaType"], "application/json")
        self.assertEqual(artifact["artifact"]["parts"][0]["data"]["status"], "completed")
        status = frames[2]["statusUpdate"]
        self.assertEqual(status["taskId"], task["id"])
        self.assertEqual(status["contextId"], task["contextId"])
        self.assertEqual(status["status"]["state"], "TASK_STATE_COMPLETED")
        self.assertTrue(status["status"]["message"]["messageId"])
        self.assertEqual(status["status"]["message"]["parts"], [{"text": "按原文回答。"}])
        log = "\n".join(captured.output)
        self.assertIn("agent_id=safety_experience_kb", log)
        self.assertIn("messageId=msg-1", log)
        self.assertIn(f"task.id={task['id']}", log)
        self.assertIn("trace_id=trace-001", log)
        self.assertIn("state=TASK_STATE_COMPLETED", log)

        fetched = client.get(f"/tasks/{task['id']}", headers=_headers())
        self.assertEqual(fetched.status_code, 200)
        self.assertNotIn("history", fetched.json())
        self.assertEqual(fetched.json()["artifacts"][-1]["artifactId"], artifact["artifact"]["artifactId"])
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
        self.assertEqual(task["artifacts"][-1]["parts"][0]["data"]["status"], "need_clarify")
        replay = client.post("/message:send", json=_payload(question="那台泵检修要注意什么？"), headers=_headers())
        self.assertEqual(replay.json()["task"]["id"], task["id"])
        self.assertEqual(calls["count"], 1)

        continued = client.post(
            "/message:send",
            json=_payload("msg-2", task_id=task["id"], context_id=task["contextId"]),
            headers=_headers(),
        )
        self.assertEqual(continued.status_code, 200)
        self.assertEqual(continued.json()["task"]["id"], task["id"])
        self.assertEqual(continued.json()["task"]["status"]["state"], "TASK_STATE_COMPLETED")
        self.assertEqual(calls["count"], 2)

        mismatch = client.post(
            "/message:send",
            json=_payload("msg-3", task_id=task["id"], context_id="other-context"),
            headers=_headers(),
        )
        self.assertEqual(mismatch.status_code, 400)
        self.assertEqual(mismatch.json()["error"]["details"][0]["reason"], "INVALID_ARGUMENT")
        closed = client.post(
            "/message:send",
            json=_payload("msg-4", task_id=task["id"], context_id=task["contextId"]),
            headers=_headers(),
        )
        self.assertEqual(closed.status_code, 400)
        self.assertEqual(closed.json()["error"]["details"][0]["reason"], "UNSUPPORTED_OPERATION")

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
        canceled = client.post(f"/tasks/{task['id']}:cancel", headers=_headers())
        self.assertEqual(canceled.status_code, 200)
        self.assertEqual(canceled.json()["status"]["state"], "TASK_STATE_CANCELED")
        self.assertEqual(canceled.json()["status"]["message"]["parts"], [{"text": "任务已取消"}])
        release.set()
        self.assertTrue(finished.wait(2))
        threading.Event().wait(0.05)
        current = client.get(f"/tasks/{task['id']}", headers=_headers()).json()
        self.assertEqual(current["status"]["state"], "TASK_STATE_CANCELED")
        self.assertEqual(current["artifacts"], [])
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
            if settled.state is TaskState.COMPLETED:
                break
            threading.Event().wait(0.02)
        self.assertEqual(settled.state, TaskState.COMPLETED)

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
        self.assertEqual(len(frames), 3)

    def test_mount_prefix_follows_the_public_url_path(self) -> None:
        application = FastAPI()
        mount_a2a(
            application,
            _settings(a2a_public_url="https://station.local/services/safety-kb"),
            store=self.store,
        )
        response = TestClient(application).get("/services/safety-kb/.well-known/agent-card.json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["supportedInterfaces"][0]["url"],
            "https://station.local/services/safety-kb",
        )

    def test_process_start_fails_a_task_left_working(self) -> None:
        created = self.store.begin("msg-restart", trace_id="trace-001", agent_id="safety_experience_kb")
        self.store.start(created.task.id)
        application = FastAPI()
        mount_a2a(application, _settings(), store=self.store)
        view = self.store.get(created.task.id)
        self.assertEqual(view.state, TaskState.FAILED)
        self.assertEqual(
            view.artifacts[-1]["parts"][0]["data"]["output"]["error"],
            "interrupted_by_restart",
        )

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
                "speech": "分为三级。",
                "output": {
                    "answer_status": "answered",
                    "citations": [{"leaf_id": "leaf-1"}],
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
                json=_payload("msg-scope", question="这边漏了！"),
                headers=_headers(),
            )
            clarified = client.post(
                "/message:send",
                json=_payload("msg-clarify", question="那台泵检修要注意什么？"),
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
        self.assertEqual(answered_task["status"]["state"], "TASK_STATE_COMPLETED")
        self.assertEqual(answered_task["artifacts"][-1]["parts"][0]["data"]["status"], "completed")
        self.assertEqual(answered_task["status"]["message"]["parts"], [{"text": "分为三级。"}])

        delegated_data = delegated.json()["task"]["artifacts"][-1]["parts"][0]["data"]
        self.assertEqual(delegated.json()["task"]["status"]["state"], "TASK_STATE_COMPLETED")
        self.assertEqual(delegated_data["status"], "need_delegate")
        self.assertEqual(delegated_data["delegate_to"], "emergency")

        clarified_task = clarified.json()["task"]
        self.assertEqual(clarified_task["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        self.assertEqual(clarified_task["artifacts"][-1]["parts"][0]["data"]["status"], "need_clarify")
        self.assertEqual(
            clarified_task["artifacts"][-1]["parts"][0]["data"]["options"],
            [{"id": "pump-a", "label": "泵 A"}],
        )

    def test_closing_the_stream_does_not_stop_the_task(self) -> None:
        entered = threading.Event()
        release = threading.Event()

        def executor(data: dict) -> object:
            entered.set()
            self.assertTrue(release.wait(2))
            return fake_executor(data)

        client = self._client(executor=executor)

        def read_first_frame() -> None:
            with client.stream("POST", "/message:stream", json=_payload(), headers=_headers()) as response:
                self.assertEqual(response.status_code, 200)
                for chunk in response.iter_text():
                    if "TASK_STATE_WORKING" in chunk:
                        break

        reader = threading.Thread(target=read_first_frame)
        reader.start()
        self.assertTrue(entered.wait(2))
        reader.join(2)
        self.assertFalse(reader.is_alive())
        self.assertEqual(self.store.get_by_message("msg-1").state, TaskState.WORKING)
        release.set()
        settled = self.store.get_by_message("msg-1")
        for _ in range(50):
            settled = self.store.get_by_message("msg-1")
            if settled.state is TaskState.COMPLETED and settled.artifacts:
                break
            threading.Event().wait(0.02)
        self.assertEqual(settled.state, TaskState.COMPLETED)
        self.assertTrue(settled.artifacts)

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
                self.assertEqual(sent.json()["task"]["status"]["state"], "TASK_STATE_COMPLETED")

        asyncio.run(exercise())

    def test_installed_app_serves_the_card_and_health(self) -> None:
        client = TestClient(app)
        self.assertEqual(client.get("/.well-known/agent-card.json").status_code, 200)
        self.assertEqual(client.get("/health").status_code, 200)


class RouteRequestShapeTest(unittest.TestCase):
    def test_send_request_model_accepts_the_route_payload(self) -> None:
        parsed = SendMessageRequest.model_validate(_payload())
        self.assertEqual(parsed.message.parts[0].data["trace_id"], "trace-001")

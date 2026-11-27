"""Independent A2A client acceptance. The executor is injected, so KingbaseES stays unused."""

from __future__ import annotations

import tempfile
import threading
import unittest
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.a2a.adapter import adapt_worker
from app.a2a.client import A2AClient, worker_message
from app.a2a.router import mount_a2a
from app.a2a.store import SqliteTaskStore
from app.config import Settings

TOKEN = "phase1-bearer-token"
ANSWERED = "泄漏风险等级分为几级？分别叫什么？"
OUT_OF_SCOPE = "这边漏了！"
CLARIFY = "那台泵检修要注意什么？"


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
        "a2a_bearer_token": TOKEN,
        "a2a_send_wait_seconds": 90,
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def _answer(question: str, **_kwargs: object) -> dict[str, object]:
    if question == OUT_OF_SCOPE:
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
    if question == CLARIFY:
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


def _executor(data: dict) -> object:
    return adapt_worker(data, answer=_answer)


def _artifact(task: dict) -> dict:
    return task["artifacts"][-1]["parts"][0]["data"]


def _event_keys(frame: dict) -> set[str]:
    return set(frame)


class A2AClientAcceptanceTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "tasks.sqlite"
        self.store = SqliteTaskStore(self.path)
        self.addCleanup(self.store.close)

    def _client(self, executor=_executor, **overrides: object) -> A2AClient:
        application = FastAPI()
        mount_a2a(application, _settings(**overrides), store=self.store, executor=executor)
        session = TestClient(application)
        self.addCleanup(session.close)
        return A2AClient(token=TOKEN, http=session)

    def test_card_is_public_and_declares_bearer(self) -> None:
        client = self._client()
        response = client.agent_card()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        card = response.json()
        self.assertEqual(card["name"], "安全经验知识库")
        self.assertTrue(card["description"])
        self.assertEqual(card["version"], "0.1.0")
        self.assertTrue(card["skills"])
        self.assertEqual(card["skills"][0]["id"], "safety_experience_kb")
        interface = card["supportedInterfaces"][0]
        self.assertEqual(interface["protocolBinding"], "HTTP+JSON")
        self.assertEqual(interface["protocolVersion"], "1.0")
        self.assertNotIn("url", card)
        self.assertNotIn("protocolVersion", card)
        self.assertTrue(card["capabilities"]["streaming"])
        self.assertFalse(card["capabilities"]["pushNotifications"])
        self.assertFalse(card["capabilities"]["extendedAgentCard"])
        self.assertEqual(card["securitySchemes"]["bearer"]["httpAuthSecurityScheme"]["scheme"], "Bearer")
        self.assertIn("bearer", card["securityRequirements"][0]["schemes"])
        self.assertNotIn(TOKEN, response.text)

    def test_stream_opens_on_the_task_and_send_blocks_until_it_settles(self) -> None:
        client = self._client()
        message = worker_message("msg-stream", ANSWERED)
        with self.assertLogs("app.a2a", level="INFO") as captured:
            with client.open_stream(message) as response:
                self.assertEqual(response.status_code, 200)
                self.assertIn("text/event-stream", response.headers["content-type"])
                frames = list(A2AClient.iter_frames(response))

        self.assertEqual([_event_keys(frame) for frame in frames], [{"task"}, {"artifactUpdate"}, {"statusUpdate"}])
        task = frames[0]["task"]
        self.assertTrue(task["id"])
        self.assertTrue(task["contextId"])
        self.assertEqual(frames[1]["artifactUpdate"]["taskId"], task["id"])
        self.assertEqual(frames[1]["artifactUpdate"]["contextId"], task["contextId"])
        self.assertEqual(frames[2]["statusUpdate"]["status"]["state"], "TASK_STATE_COMPLETED")
        streamed = frames[1]["artifactUpdate"]["artifact"]
        self.assertEqual(streamed["parts"][0]["data"]["status"], "completed")

        fetched = client.get_task(task["id"])
        self.assertEqual(fetched.status_code, 200)
        self.assertNotIn("history", fetched.json())
        self.assertEqual(fetched.json()["artifacts"][-1]["artifactId"], streamed["artifactId"])
        hidden = client.get_task(task["id"], history_length=0)
        self.assertNotIn("history", hidden.json())

        log = "\n".join(captured.output)
        self.assertIn("agent_id=safety_experience_kb", log)
        self.assertIn("messageId=msg-stream", log)
        self.assertIn(f"task.id={task['id']}", log)
        self.assertIn("trace_id=trace-001", log)
        self.assertIn("state=TASK_STATE_COMPLETED", log)
        self.assertIn("reason=", log)
        self.assertNotIn(TOKEN, log)

        waited = client.send(worker_message("msg-wait", ANSWERED))
        self.assertEqual(waited.status_code, 200)
        self.assertEqual(set(waited.json()), {"task"})
        self.assertEqual(waited.json()["task"]["status"]["state"], "TASK_STATE_COMPLETED")
        self.assertEqual(_artifact(waited.json()["task"])["status"], "completed")

    def test_return_immediately_hands_back_the_working_task(self) -> None:
        entered = threading.Event()
        release = threading.Event()

        def executor(data: dict) -> object:
            entered.set()
            release.wait(2)
            return _executor(data)

        client = self._client(executor)
        try:
            response = client.send(worker_message("msg-now", ANSWERED), return_immediately=True)
            self.assertEqual(response.status_code, 200)
            task = response.json()["task"]
            self.assertEqual(task["status"]["state"], "TASK_STATE_WORKING")
            self.assertTrue(entered.wait(2))
            current = client.get_task(task["id"])
            self.assertEqual(current.json()["status"]["state"], "TASK_STATE_WORKING")
        finally:
            release.set()

        settled = self._wait(client, task["id"], "TASK_STATE_COMPLETED")
        self.assertEqual(settled.json()["status"]["state"], "TASK_STATE_COMPLETED")
        self.assertEqual(_artifact(settled.json())["status"], "completed")

    def test_closing_the_stream_leaves_a_task_that_get_can_read(self) -> None:
        entered = threading.Event()
        release = threading.Event()
        seen: list[dict] = []
        errors: list[BaseException] = []

        def executor(data: dict) -> object:
            entered.set()
            release.wait(2)
            return _executor(data)

        client = self._client(executor)

        def read_first() -> None:
            try:
                with client.open_stream(worker_message("msg-drop", ANSWERED)) as response:
                    self.assertEqual(response.status_code, 200)
                    for frame in A2AClient.iter_frames(response):
                        seen.append(frame)
                        if "task" in frame:
                            break
            except BaseException as exc:
                errors.append(exc)

        reader = threading.Thread(target=read_first)
        reader.start()
        try:
            self.assertTrue(entered.wait(2))
            reader.join(2)
            self.assertFalse(reader.is_alive())
            self.assertEqual(errors, [])
            task = seen[0]["task"]
            working = client.get_task(task["id"])
            self.assertEqual(working.json()["status"]["state"], "TASK_STATE_WORKING")
        finally:
            release.set()
            reader.join(2)

        settled = self._wait(client, seen[0]["task"]["id"], "TASK_STATE_COMPLETED")
        self.assertEqual(_artifact(settled.json())["status"], "completed")

        with client.open_stream(worker_message("msg-artifact", ANSWERED)) as response:
            self.assertEqual(response.status_code, 200)
            artifact_id = ""
            task_id = ""
            for frame in A2AClient.iter_frames(response):
                if "task" in frame:
                    task_id = frame["task"]["id"]
                if "artifactUpdate" in frame:
                    artifact_id = frame["artifactUpdate"]["artifact"]["artifactId"]
                    break
        fetched = client.get_task(task_id)
        self.assertEqual(fetched.json()["artifacts"][-1]["artifactId"], artifact_id)
        self.assertEqual(_artifact(fetched.json())["status"], "completed")

    def test_one_message_id_does_not_open_a_second_task_and_clarify_can_continue(self) -> None:
        calls: list[str] = []

        def answer(question: str, **kwargs: object) -> dict[str, object]:
            calls.append(question)
            return _answer(question, **kwargs)

        def executor(data: dict) -> object:
            return adapt_worker(data, answer=answer)

        client = self._client(executor)
        with client.open_stream(worker_message("msg-clarify", CLARIFY)) as response:
            self.assertEqual(response.status_code, 200)
            frames = list(A2AClient.iter_frames(response))
        self.assertEqual([_event_keys(frame) for frame in frames], [{"task"}, {"artifactUpdate"}, {"statusUpdate"}])
        task = frames[0]["task"]
        self.assertEqual(frames[-1]["statusUpdate"]["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        data = frames[1]["artifactUpdate"]["artifact"]["parts"][0]["data"]
        self.assertEqual(data["status"], "need_clarify")
        self.assertEqual(data["options"][0]["id"], "pump-a")

        replay = client.send(worker_message("msg-clarify", CLARIFY))
        self.assertEqual(replay.json()["task"]["id"], task["id"])
        self.assertEqual(calls, [CLARIFY])

        continued = client.send(
            worker_message("msg-continue", ANSWERED, task_id=task["id"], context_id=task["contextId"])
        )
        self.assertEqual(continued.status_code, 200)
        self.assertEqual(continued.json()["task"]["id"], task["id"])
        self.assertEqual(continued.json()["task"]["status"]["state"], "TASK_STATE_COMPLETED")
        self.assertEqual(calls, [CLARIFY, ANSWERED])

    def test_out_of_scope_completes_with_need_delegate(self) -> None:
        client = self._client()
        response = client.send(worker_message("msg-scope", OUT_OF_SCOPE))
        task = response.json()["task"]
        self.assertEqual(task["status"]["state"], "TASK_STATE_COMPLETED")
        data = _artifact(task)
        self.assertEqual(data["status"], "need_delegate")
        self.assertEqual(data["delegate_to"], "emergency")

    def test_cancel_returns_the_updated_task(self) -> None:
        release = threading.Event()

        def executor(data: dict) -> object:
            release.wait(2)
            return _executor(data)

        client = self._client(executor)
        try:
            opened = client.send(worker_message("msg-cancel", ANSWERED), return_immediately=True)
            task = opened.json()["task"]
            self.assertEqual(task["status"]["state"], "TASK_STATE_WORKING")
            canceled = client.cancel(task["id"])
            self.assertEqual(canceled.status_code, 200)
            body = canceled.json()
            self.assertEqual(body["id"], task["id"])
            self.assertEqual(body["status"]["state"], "TASK_STATE_CANCELED")
            self.assertEqual(body["status"]["message"]["parts"], [{"text": "任务已取消"}])
        finally:
            release.set()

        again = self._wait(client, task["id"], "TASK_STATE_CANCELED")
        self.assertEqual(again.json()["status"]["state"], "TASK_STATE_CANCELED")

    def test_errors_hide_the_task_and_use_the_status_body(self) -> None:
        client = self._client()
        created = client.send(worker_message("msg-auth", ANSWERED))
        task_id = created.json()["task"]["id"]
        anonymous = A2AClient(token="", http=client.http)

        hidden = anonymous.get_task(task_id)
        missing = anonymous.get_task("missing-task")
        self.assertEqual(hidden.status_code, 401)
        self.assertEqual(hidden.json(), missing.json())
        self.assertNotIn(task_id, hidden.text)
        self.assertEqual(hidden.json()["error"]["details"][0]["reason"], "UNAUTHENTICATED")
        self.assertNotIn("taskId", hidden.json()["error"]["details"][0])

        absent = client.get_task("missing-task")
        self.assertEqual(absent.status_code, 404)
        self.assertEqual(absent.json()["error"]["code"], 404)
        self.assertEqual(absent.json()["error"]["status"], "NOT_FOUND")
        self.assertEqual(
            absent.json()["error"]["message"],
            "The specified task ID does not exist or is not accessible",
        )
        detail = absent.json()["error"]["details"][0]
        self.assertEqual(detail["@type"], "type.googleapis.com/google.rpc.ErrorInfo")
        self.assertEqual(detail["reason"], "TASK_NOT_FOUND")
        self.assertEqual(detail["domain"], "a2a-protocol.org")

        version = client.http.post(
            "/message:send",
            json={"message": worker_message("msg-version", ANSWERED)},
            headers={"Authorization": f"Bearer {TOKEN}"},
        )
        self.assertEqual(version.status_code, 400)
        self.assertEqual(version.json()["error"]["details"][0]["reason"], "VERSION_NOT_SUPPORTED")

        plain = client.http.post(
            "/message:send",
            content=b"{}",
            headers={**client.task_headers(), "Content-Type": "text/plain"},
        )
        self.assertEqual(plain.status_code, 400)
        self.assertEqual(plain.json()["error"]["details"][0]["reason"], "CONTENT_TYPE_NOT_SUPPORTED")

        subscribed = client.http.post("/tasks/missing-task:subscribe", json={}, headers=client.task_headers())
        self.assertEqual(subscribed.status_code, 405)
        self.assertNotIn("text/event-stream", subscribed.headers.get("content-type", ""))
        self.assertFalse(hasattr(A2AClient, "subscribe"))

    def _wait(self, client: A2AClient, task_id: str, state: str) -> httpx.Response:
        last = client.get_task(task_id)
        for _ in range(50):
            if last.json()["status"]["state"] == state:
                return last
            threading.Event().wait(0.02)
            last = client.get_task(task_id)
        return last

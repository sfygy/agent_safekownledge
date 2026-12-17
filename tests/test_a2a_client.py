"""Independent A2A client acceptance. The executor is injected, so KingbaseES stays unused."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.a2a.adapter import adapt_worker
from app.a2a.client import A2AClient, channel_message
from app.a2a.router import mount_a2a
from app.a2a.store import SqliteTaskStore
from app.config import Settings
from tests.a2a_fixtures import text_output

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
        "opengauss_url": "",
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
            "citations": [],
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
        message = channel_message("msg-stream", ANSWERED)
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
        self.assertEqual(frames[2]["statusUpdate"]["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        streamed = frames[1]["artifactUpdate"]["artifact"]
        self.assertEqual(streamed["parts"][0]["data"], text_output("分为三级。"))

        fetched = client.get_task(task["id"])
        self.assertEqual(fetched.status_code, 200)
        self.assertNotIn("history", fetched.json())
        self.assertEqual(fetched.json()["artifacts"], [streamed])
        hidden = client.get_task(task["id"], history_length=0)
        self.assertNotIn("history", hidden.json())

        log = "\n".join(captured.output)
        self.assertIn("agent_id=safety_experience_kb", log)
        self.assertIn("messageId=msg-stream", log)
        self.assertIn(f"task.id={task['id']}", log)
        self.assertIn(f"trace_id={self.store.get(task['id']).trace_id}", log)
        self.assertIn("state=TASK_STATE_INPUT_REQUIRED", log)
        self.assertIn("reason=", log)
        self.assertNotIn(TOKEN, log)

        waited = client.send(channel_message("msg-wait", ANSWERED))
        self.assertEqual(waited.status_code, 200)
        self.assertEqual(set(waited.json()), {"task"})
        self.assertEqual(waited.json()["task"]["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        self.assertEqual(_artifact(waited.json()["task"]), text_output("分为三级。"))

    def test_return_immediately_hands_back_the_working_task(self) -> None:
        entered = threading.Event()
        release = threading.Event()

        def executor(data: dict) -> object:
            entered.set()
            release.wait(2)
            return _executor(data)

        client = self._client(executor)
        try:
            response = client.send(channel_message("msg-now", ANSWERED), return_immediately=True)
            self.assertEqual(response.status_code, 200)
            task = response.json()["task"]
            self.assertEqual(task["status"]["state"], "TASK_STATE_WORKING")
            self.assertTrue(entered.wait(2))
            current = client.get_task(task["id"])
            self.assertEqual(current.json()["status"]["state"], "TASK_STATE_WORKING")
        finally:
            release.set()

        settled = self._wait(client, task["id"], "TASK_STATE_INPUT_REQUIRED")
        self.assertEqual(settled.json()["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        self.assertEqual(_artifact(settled.json()), text_output("分为三级。"))

    def test_non_null_business_id_completes_and_echoes_task_id(self) -> None:
        client = self._client()
        message = channel_message("business-message", ANSWERED, business_task_id="business-001")
        self.assertNotIn("taskId", message)
        self.assertEqual(message["parts"][0]["data"]["task_id"], "business-001")
        expected = {
            "schema": "lng.station.channel.output/v1",
            "task_id": "business-001",
            "text": "分为三级。",
            "blocks": [{"type": "text", "style": "body", "content": "分为三级。"}],
        }
        with client.open_stream(message) as response:
            self.assertEqual(response.status_code, 200)
            frames = list(A2AClient.iter_frames(response))
        self.assertEqual([_event_keys(frame) for frame in frames], [{"task"}, {"artifactUpdate"}, {"statusUpdate"}])
        self.assertEqual(frames[1]["artifactUpdate"]["artifact"]["parts"][0]["data"], expected)
        self.assertEqual(frames[2]["statusUpdate"]["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        fetched = client.get_task(frames[0]["task"]["id"])
        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(_artifact(fetched.json()), expected)

        sent = client.send(channel_message("business-send", ANSWERED, business_task_id="business-001"))
        self.assertEqual(sent.status_code, 200)
        self.assertEqual(_artifact(sent.json()["task"]), expected)

    def test_get_recovers_the_task_when_the_client_stops_reading_frames(self) -> None:
        client = self._client()
        with client.open_stream(channel_message("msg-artifact", ANSWERED)) as response:
            self.assertEqual(response.status_code, 200)
            frames = A2AClient.iter_frames(response)
            opened = next(frames)["task"]
            artifact = next(frames)["artifactUpdate"]["artifact"]
        fetched = client.get_task(opened["id"])
        self.assertEqual(fetched.json()["artifacts"], [artifact])
        self.assertEqual(_artifact(fetched.json()), text_output("分为三级。"))

    def test_one_message_id_does_not_open_a_second_task_and_clarify_can_continue(self) -> None:
        calls: list[str] = []

        def answer(question: str, **kwargs: object) -> dict[str, object]:
            calls.append(question)
            return _answer(question, **kwargs)

        def executor(data: dict) -> object:
            return adapt_worker(data, answer=answer)

        client = self._client(executor)
        with client.open_stream(channel_message("msg-clarify", CLARIFY)) as response:
            self.assertEqual(response.status_code, 200)
            frames = list(A2AClient.iter_frames(response))
        self.assertEqual([_event_keys(frame) for frame in frames], [{"task"}, {"statusUpdate"}])
        task = frames[0]["task"]
        self.assertEqual(frames[-1]["statusUpdate"]["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        data = frames[1]["statusUpdate"]["status"]["message"]["parts"][0]["data"]
        self.assertEqual(data, {"text": "请说明是哪一台泵。"})

        replay = client.send(channel_message("msg-clarify", CLARIFY))
        self.assertEqual(replay.json()["task"]["id"], task["id"])
        self.assertEqual(calls, [CLARIFY])

        continued = client.send(
            channel_message("msg-continue", ANSWERED, session_id="msg-clarify", task_id=task["id"], context_id=task["contextId"])
        )
        self.assertEqual(continued.status_code, 200)
        self.assertEqual(continued.json()["task"]["id"], task["id"])
        self.assertEqual(continued.json()["task"]["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        self.assertEqual(calls, [CLARIFY, ANSWERED])

    def test_out_of_scope_waits_with_plain_text_without_publishing_a_result(self) -> None:
        client = self._client()
        with client.open_stream(channel_message("msg-scope", OUT_OF_SCOPE)) as response:
            opening, last = list(A2AClient.iter_frames(response))
        task = client.get_task(opening["task"]["id"]).json()
        self.assertEqual(task["status"], last["statusUpdate"]["status"])
        self.assertEqual(task["status"]["state"], "TASK_STATE_INPUT_REQUIRED")
        self.assertEqual(task["artifacts"], [])
        self.assertEqual(
            task["status"]["message"]["parts"],
            [{"mediaType": "application/json", "data": {"text": "本轮问题超出安全知识问答范围。"}}],
        )
        self.assertNotIn("options", task["status"]["message"]["parts"][0]["data"])
        self.assertEqual(client.cancel(task["id"]).json()["status"]["state"], "TASK_STATE_CANCELED")

    def test_cancel_returns_the_updated_task(self) -> None:
        release = threading.Event()

        def executor(data: dict) -> object:
            release.wait(2)
            return _executor(data)

        client = self._client(executor)
        try:
            opened = client.send(channel_message("msg-cancel", ANSWERED), return_immediately=True)
            task = opened.json()["task"]
            self.assertEqual(task["status"]["state"], "TASK_STATE_WORKING")
            canceled = client.cancel(task["id"])
            self.assertEqual(canceled.status_code, 200)
            body = canceled.json()
            self.assertEqual(body["id"], task["id"])
            self.assertEqual(body["status"]["state"], "TASK_STATE_CANCELED")
            self.assertEqual(body["status"]["message"]["parts"], [
                {"mediaType": "application/json", "data": {"text": "任务已取消"}}
            ])
        finally:
            release.set()

        again = self._wait(client, task["id"], "TASK_STATE_CANCELED")
        self.assertEqual(again.json()["status"]["state"], "TASK_STATE_CANCELED")

    def test_errors_hide_the_task_and_use_the_status_body(self) -> None:
        client = self._client()
        created = client.send(channel_message("msg-auth", ANSWERED))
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
            json={"message": channel_message("msg-version", ANSWERED)},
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


class _InterruptedBody(httpx.SyncByteStream):
    def __init__(self, body: bytes) -> None:
        self.body = body

    def __iter__(self):
        for index in range(0, len(self.body), 13):
            yield self.body[index:index + 13]
        raise httpx.ReadError("test connection closed")


class StreamRecoveryTest(unittest.TestCase):
    identity = {"taskId": "remote-task", "contextId": "remote-context"}

    def _client(self, handler) -> A2AClient:
        http = httpx.Client(base_url="https://station.test", transport=httpx.MockTransport(handler))
        self.addCleanup(http.close)
        return A2AClient(http=http, token=TOKEN)

    def _task(self, state: str, artifacts: list[dict]) -> dict:
        return {
            "id": self.identity["taskId"],
            "contextId": self.identity["contextId"],
            "status": {"state": state},
            "artifacts": artifacts,
        }

    def _artifact(self, artifact_id: str, text: str) -> dict:
        return {"artifactId": artifact_id, "parts": [{"mediaType": "application/json", "data": text_output(text)}]}

    def _progress(self, text: str) -> dict:
        return {"statusUpdate": {
            **self.identity,
            "status": {
                "state": "TASK_STATE_WORKING",
                "message": {
                    **self.identity,
                    "messageId": "progress-1",
                    "role": "ROLE_AGENT",
                    "parts": [{"mediaType": "application/json", "data": {"text": text}}],
                },
            },
        }}

    def _sse(self, *frames: dict, interrupted: bool = False) -> httpx.Response:
        body = ": comment\r\n\r\n" + "".join(
            "".join("data:" + line + "\r\n" for line in json.dumps(frame, ensure_ascii=False, indent=2).split("\n"))
            + "\r\n"
            for frame in frames
        )
        payload = body.encode("utf-8")
        content = {"stream": _InterruptedBody(payload)} if interrupted else {"content": payload}
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, **content)

    def test_stream_validates_message_and_merges_full_artifacts_and_snapshots(self) -> None:
        old = self._artifact("one", "第一版本")
        new = self._artifact("one", "替换后的完整版")
        second = self._artifact("two", "另一份完整产物")
        progress = self._progress("读取\u2028依据")

        def respond(request):
            self.assertEqual(request.headers["accept"], "text/event-stream")
            self.assertEqual(request.headers["a2a-version"], "1.0")
            self.assertEqual(json.loads(request.content), {"message": {
                "messageId": "msg-1",
                "role": "ROLE_USER",
                "parts": [{"mediaType": "application/json", "data": {
                    "schema": "lng.station.channel.input/v1", "session_id": "msg-1", "task_id": None,
                    "user_id": "user-001", "text": ANSWERED, "file": [],
                }}],
            }})
            return self._sse(
                {"task": self._task("TASK_STATE_WORKING", [old])},
                progress,
                {"artifactUpdate": {**self.identity, "artifact": second}},
                {"task": self._task("TASK_STATE_WORKING", [new])},
                {"artifactUpdate": {**self.identity, "artifact": second}},
                {"statusUpdate": {**self.identity, "status": {"state": "TASK_STATE_COMPLETED"}}},
            )

        received = self._client(respond).stream_task(channel_message("msg-1", ANSWERED))
        self.assertEqual(received.frames[1], progress)
        self.assertEqual(received.task, self._task("TASK_STATE_COMPLETED", [new, second]))
        self.assertTrue(received.round_ended)
        self.assertFalse(received.recovered)

    def test_disconnect_gets_same_handle_and_accumulates_persisted_artifacts(self) -> None:
        first = self._artifact("one", "断流前产物")
        second = self._artifact("two", "断流后产物")
        stored = self._task("TASK_STATE_COMPLETED", [first, second])
        calls = []

        def respond(request):
            calls.append((request.method, request.url.raw_path.decode()))
            if request.method == "POST":
                return self._sse(
                    {"task": self._task("TASK_STATE_WORKING", [])},
                    self._progress("读取依据"),
                    {"artifactUpdate": {**self.identity, "artifact": first}},
                    interrupted=True,
                )
            return httpx.Response(200, json=stored)

        received = self._client(respond).stream_task(channel_message("msg-cut", ANSWERED))
        self.assertEqual(calls, [("POST", "/message:stream"), ("GET", "/tasks/remote-task?historyLength=0")])
        self.assertEqual(len(received.frames), 3)
        self.assertTrue(received.recovered)
        self.assertIsNone(received.recovery_error)
        self.assertEqual(received.task, stored)

    def test_get_errors_preserve_snapshot_and_only_404_invalidates_handle(self) -> None:
        task = self._task("TASK_STATE_WORKING", [])
        for status in (503, 404):
            with self.subTest(status=status):
                def respond(request):
                    if request.method == "POST":
                        return self._sse({"task": task})
                    return httpx.Response(status, json={"error": {"code": status}})

                received = self._client(respond).stream_task(channel_message(f"msg-{status}", ANSWERED))
                self.assertEqual(received.task, task)
                self.assertEqual(received.task_id, task["id"] if status == 503 else None)
                self.assertIsInstance(received.recovery_error, httpx.HTTPStatusError)
                self.assertFalse(received.recovered)

    def test_unterminated_first_frame_does_not_guess_a_handle(self) -> None:
        def respond(request):
            self.assertEqual(request.url.path, "/message:stream")
            body = "data: " + json.dumps({"task": self._task("TASK_STATE_WORKING", [])})
            return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})

        with self.assertRaisesRegex(ValueError, "before a Task handle"):
            self._client(respond).stream_task(channel_message("no-handle", ANSWERED))

    def test_unsupported_stream_reuses_message_in_send_then_gets_task(self) -> None:
        message = channel_message("same-message", ANSWERED)
        completed = self._task("TASK_STATE_COMPLETED", [self._artifact("answer", "答复")])
        paths = []

        def respond(request):
            paths.append(request.url.path)
            if request.url.path == "/message:stream":
                return httpx.Response(405)
            if request.url.path == "/message:send":
                self.assertEqual(json.loads(request.content), {
                    "message": message, "configuration": {"returnImmediately": True},
                })
                return httpx.Response(200, json={"task": self._task("TASK_STATE_WORKING", [])})
            return httpx.Response(200, json=completed)

        received = self._client(respond).stream_task(message)
        self.assertEqual(paths, ["/message:stream", "/message:send", "/tasks/remote-task"])
        self.assertEqual(received.task, completed)
        self.assertTrue(received.recovered)

    def test_request_errors_keep_the_original_400_without_resending(self) -> None:
        cases = [
            ("INVALID_ARGUMENT", None),
            ("UNSUPPORTED_OPERATION", "unregistered-business"),
        ]
        for reason, business_id in cases:
            with self.subTest(reason=reason):
                def respond(request):
                    self.assertEqual(request.url.path, "/message:stream")
                    return httpx.Response(400, json={"error": {"details": [{"reason": reason}]}})

                client = self._client(respond)
                message = channel_message("invalid-message", ANSWERED, business_task_id=business_id)
                with self.assertRaises(httpx.HTTPStatusError) as caught:
                    client.stream_task(message)
                self.assertEqual(caught.exception.response.status_code, 400)
                self.assertEqual(caught.exception.response.json()["error"]["details"][0]["reason"], reason)

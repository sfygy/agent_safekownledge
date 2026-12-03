"""Gate D4: SSE disconnect plus cancel while retrieval is blocked."""

from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.a2a.adapter import WorkerAdaptation, adapt_worker
from app.a2a.machine import TaskState
from app.a2a.store import SqliteTaskStore
from app.a2a.router import mount_a2a
from app.config import load_settings

_LEAF = {
    "leaf_id": "leaf-1",
    "doc_name": "细则",
    "locator": "第1条",
    "text": "逸散性泄漏指在密闭空间之外逐渐泄漏。",
    "quote": "逸散性泄漏指在密闭空间之外逐渐泄漏。",
    "path_used": "keyword",
    "keyword_score": 20,
}


def _headers() -> dict[str, str]:
    return {"A2A-Version": "1.0", "Content-Type": "application/json"}


def _payload(message_id: str) -> dict[str, object]:
    return {
        "message": {
            "messageId": message_id,
            "role": "ROLE_USER",
            "parts": [
                {
                    "mediaType": "application/json",
                    "data": {
                        "schema": "lng.station.worker.input/v1",
                        "trace_id": f"trace-{message_id}",
                        "actor": {"user_id": "gate-d4", "role": "main_operator"},
                        "contract": {"intent": "knowledge_qa"},
                        "step_input": {
                            "mode": "answer",
                            "question": "什么是逸散性泄漏？",
                            "question_type": "概念原理类",
                        },
                    },
                }
            ],
        }
    }


def _artifact_payload(artifact: dict) -> dict:
    parts = artifact.get("parts")
    if not isinstance(parts, list) or not parts:
        return {}
    data = parts[0].get("data")
    return data if isinstance(data, dict) else {}


def _schemas(artifacts: list[dict]) -> list[str]:
    return [str(_artifact_payload(item).get("schema")) for item in artifacts if _artifact_payload(item).get("schema")]


def _max_progress_percent(artifacts: list[dict]) -> int:
    values: list[int] = []
    for item in artifacts:
        data = _artifact_payload(item)
        progress = data.get("progress")
        if not isinstance(progress, dict):
            continue
        percent = progress.get("percent")
        if isinstance(percent, (int, float)):
            values.append(int(percent))
    return max(values) if values else 0


def _task_id_from_sse(buffer: str) -> str | None:
    for line in buffer.splitlines():
        if not line.startswith("data: "):
            continue
        try:
            payload = json.loads(line.removeprefix("data: "))
        except json.JSONDecodeError:
            continue
        task = payload.get("task")
        if isinstance(task, dict) and isinstance(task.get("id"), str):
            return task["id"]
    return None


class GateD4StreamCancelTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._store = SqliteTaskStore(Path(self._tmp.name) / "gate_d4.sqlite")
        self.addCleanup(self._store.close)
        self._app = FastAPI()
        self._service = mount_a2a(self._app, load_settings(), store=self._store, executor=self._custom_executor())
        self._client = TestClient(self._app)
        self._retrieve_entered = threading.Event()
        self._release_retrieve = threading.Event()
        self._run_finished = threading.Event()

    def _custom_executor(self):
        parent = self

        def executor(data: dict) -> WorkerAdaptation:
            def answer(_question: str, **_kwargs: object) -> dict[str, object]:
                from app.query import answer_question

                try:
                    return answer_question(
                        _question,
                        keyword_search=parent._blocked_keyword,
                        vector_search=lambda _q, *, limit: [],
                        conclude=None,
                        l1=_kwargs.get("l1"),
                    )
                finally:
                    parent._run_finished.set()

            return adapt_worker(data, answer=answer)

        return executor

    def _blocked_keyword(self, query: str, *, limit: int) -> list[dict]:
        self._retrieve_entered.set()
        if not self._release_retrieve.wait(timeout=30):
            raise TimeoutError("retrieve release timed out")
        return [_LEAF]

    def _stream_until_task_path(self, message_id: str) -> tuple[str, str]:
        buffer = ""
        task_id: str | None = None
        with self._client.stream(
            "POST",
            "/message:stream",
            json=_payload(message_id),
            headers=_headers(),
        ) as response:
            self.assertEqual(response.status_code, 200)
            for chunk in response.iter_text():
                buffer += chunk
                if task_id is None:
                    task_id = _task_id_from_sse(buffer)
                if "lng.local.task_path/v0" in buffer:
                    break
        self.assertIsNotNone(task_id)
        assert task_id is not None
        return task_id, buffer

    def test_sse_disconnect_then_cancel_keeps_path_without_worker(self) -> None:
        message_id = f"msg-gate-d4-{uuid.uuid4().hex[:8]}"

        stream_error: list[BaseException] = []
        stream_result: dict[str, str] = {}

        def read_stream() -> None:
            try:
                task_id, prefix = self._stream_until_task_path(message_id)
                stream_result["task_id"] = task_id
                stream_result["buffer"] = prefix
            except BaseException as exc:  # noqa: BLE001
                stream_error.append(exc)

        reader = threading.Thread(target=read_stream, name="gate-d4-sse")
        reader.start()
        self.assertTrue(self._retrieve_entered.wait(timeout=15), "keyword retrieve was not reached")

        view = None
        for _ in range(300):
            try:
                view = self._service.store.get_by_message(message_id)
            except Exception:
                time.sleep(0.02)
                continue
            if "lng.local.task_path/v0" in _schemas(view.artifacts):
                break
            time.sleep(0.02)
        else:
            self.fail("lng.local.task_path/v0 was not persisted before cancel")

        reader.join(timeout=15)
        self.assertFalse(stream_error, stream_error)
        self.assertFalse(reader.is_alive(), "SSE reader should close after task_path frame")
        task_id = view.id if view is not None else stream_result.get("task_id")
        self.assertIsNotNone(task_id)
        assert task_id is not None

        after_disconnect = self._client.get(f"/tasks/{task_id}", headers=_headers()).json()
        self.assertEqual(after_disconnect["status"]["state"], "TASK_STATE_WORKING")
        self.assertIn("lng.local.task_path/v0", _schemas(after_disconnect.get("artifacts", [])))
        self.assertNotIn("lng.station.worker.output/v1", _schemas(after_disconnect.get("artifacts", [])))

        canceled = self._client.post(f"/tasks/{task_id}:cancel", headers=_headers())
        self.assertEqual(canceled.status_code, 200)
        self.assertEqual(canceled.json()["status"]["state"], "TASK_STATE_CANCELED")
        canceled_body = canceled.json()
        self.assertIn("lng.local.task_path/v0", _schemas(canceled_body.get("artifacts", [])))
        self.assertNotIn("lng.station.worker.output/v1", _schemas(canceled_body.get("artifacts", [])))
        self.assertLess(_max_progress_percent(canceled_body.get("artifacts", [])), 100)

        self._release_retrieve.set()
        self.assertTrue(self._run_finished.wait(timeout=30), "background run did not exit")

        settled = self._client.get(f"/tasks/{task_id}", headers=_headers()).json()
        self.assertEqual(settled["status"]["state"], "TASK_STATE_CANCELED")
        self.assertIn("lng.local.task_path/v0", _schemas(settled.get("artifacts", [])))
        self.assertNotIn("lng.station.worker.output/v1", _schemas(settled.get("artifacts", [])))
        self.assertLess(_max_progress_percent(settled.get("artifacts", [])), 100)
        self.assertEqual(self._service.get(task_id).state, TaskState.CANCELED)


if __name__ == "__main__":
    unittest.main()
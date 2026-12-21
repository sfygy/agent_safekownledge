"""Gate D4: SSE disconnect plus cancel while retrieval is blocked."""

from __future__ import annotations

import tempfile
import threading
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.a2a.adapter import WorkerAdaptation, adapt_worker
from app.a2a.machine import TaskState
from app.a2a.store import SqliteTaskStore
from app.a2a.router import mount_a2a
from app.config import load_settings
from tests.a2a_fixtures import channel_message, disconnect_stream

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
        def executor(data: dict) -> WorkerAdaptation:
            def answer(_question: str, **_kwargs: object) -> dict[str, object]:
                from app.query import answer_question

                try:
                    return answer_question(
                        _question,
                        keyword_search=self._blocked_keyword,
                        vector_search=lambda _q, *, limit: [],
                        conclude=None,
                        l1=_kwargs.get("l1"),
                    )
                finally:
                    self._run_finished.set()

            return adapt_worker(data, answer=answer)

        return executor

    def _blocked_keyword(self, query: str, *, limit: int) -> list[dict]:
        self._retrieve_entered.set()
        if not self._release_retrieve.wait(timeout=30):
            raise TimeoutError("retrieve release timed out")
        return [_LEAF]

    def test_sse_disconnect_then_cancel_keeps_progress_and_discards_result(self) -> None:
        message = channel_message("msg-gate-d4", "什么是逸散性泄漏？")
        try:
            frames = disconnect_stream(self._app, {"message": message}, after=lambda frame: "statusUpdate" in frame)
            task_id = frames[0]["task"]["id"]
            self.assertTrue(self._retrieve_entered.wait(5))
            streamed_progress = frames[-1]["statusUpdate"]["status"]["message"]["parts"]
            self.assertEqual(streamed_progress[0]["mediaType"], "application/json")
            progress_data = streamed_progress[0]["data"]
            self.assertEqual(progress_data["schema"], "lng.station.channel.output/v1")
            self.assertEqual(progress_data["blocks"][0]["type"], "inner")
            self.assertTrue(progress_data["blocks"][0]["content"])
            self.assertTrue(progress_data["text"])

            after_disconnect = self._client.get(f"/tasks/{task_id}", headers=_headers()).json()
            self.assertEqual(after_disconnect["status"]["state"], "TASK_STATE_WORKING")
            self.assertEqual(after_disconnect["artifacts"], [])
            snapshot = after_disconnect["status"]["message"]["parts"][0]["data"]
            self.assertEqual(snapshot["schema"], "lng.station.channel.output/v1")
            self.assertEqual(snapshot["blocks"][0]["type"], "inner")
            self.assertTrue(snapshot["text"])
            internal = self._service.get(task_id).artifacts
            self.assertTrue(any(item["parts"][0]["data"]["schema"] == "lng.local.task_path/v0" for item in internal))

            canceled = self._client.post(f"/tasks/{task_id}:cancel", headers=_headers())
            self.assertEqual(canceled.status_code, 200)
            self.assertEqual(canceled.json()["status"]["state"], "TASK_STATE_CANCELED")
            self.assertNotIn("type", canceled.json()["status"]["message"]["parts"][0]["data"])
        finally:
            self._release_retrieve.set()
            self.assertTrue(self._run_finished.wait(5), "background run did not exit")

        settled = self._client.get(f"/tasks/{task_id}", headers=_headers()).json()
        self.assertEqual(settled, canceled.json())
        self.assertEqual(self._service.get(task_id).state, TaskState.CANCELED)
        self.assertEqual(settled["artifacts"], [])


if __name__ == "__main__":
    unittest.main()

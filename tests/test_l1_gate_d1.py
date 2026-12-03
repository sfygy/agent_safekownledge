"""Gate D1: task path must be in SQLite before retrieval finishes."""

from __future__ import annotations

import tempfile
import threading
import unittest
from pathlib import Path

from app.a2a.adapter import WorkerAdaptation, adapt_worker
from app.a2a.machine import TaskState
from app.a2a.models import SendMessageRequest
from app.a2a.service import TaskService
from app.a2a.store import SqliteTaskStore

_LEAF = {
    "leaf_id": "leaf-1",
    "doc_name": "细则",
    "locator": "第1条",
    "text": "逸散性泄漏指在密闭空间之外逐渐泄漏。",
    "quote": "逸散性泄漏指在密闭空间之外逐渐泄漏。",
    "path_used": "keyword",
    "keyword_score": 20,
}


def _request(question: str = "什么是逸散性泄漏？") -> SendMessageRequest:
    return SendMessageRequest.model_validate(
        {
            "message": {
                "messageId": "msg-d1",
                "role": "ROLE_USER",
                "parts": [
                    {
                        "mediaType": "application/json",
                        "data": {
                            "schema": "lng.station.worker.input/v1",
                            "trace_id": "trace-d1",
                            "actor": {"user_id": "user-001"},
                            "contract": {"intent": "knowledge_qa"},
                            "step_input": {
                                "mode": "answer",
                                "question": question,
                                "question_type": "概念原理类",
                            },
                        },
                    }
                ],
            }
        }
    )


def _artifact_payload(artifact: dict) -> dict:
    parts = artifact.get("parts")
    if not isinstance(parts, list) or not parts:
        return {}
    data = parts[0].get("data")
    return data if isinstance(data, dict) else {}


def _schemas(view) -> list[str]:
    return [_artifact_payload(item).get("schema") for item in view.artifacts]


class GateD1TaskPathVisibilityTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "tasks.sqlite"
        self.store = SqliteTaskStore(self.path)
        self.addCleanup(self.store.close)

    def _assert_path_visible_without_worker(self, task_id: str, service: TaskService) -> None:
        view = service.get(task_id)
        schemas = _schemas(view)
        self.assertIn("lng.local.task_path/v0", schemas)
        self.assertNotIn("lng.station.worker.output/v1", schemas)
        self.assertEqual(view.state, TaskState.WORKING)

    def test_task_path_in_sqlite_while_keyword_blocked(self) -> None:
        retrieve_entered = threading.Event()
        release = threading.Event()

        def keyword_search(query: str, *, limit: int) -> list[dict]:
            retrieve_entered.set()
            self.assertTrue(release.wait(timeout=10))
            return [_LEAF]

        def vector_search(query: str, *, limit: int) -> list[dict]:
            return []

        def answer(_question: str, **_kwargs: object) -> dict[str, object]:
            from app.query import answer_question

            return answer_question(
                _question,
                keyword_search=keyword_search,
                vector_search=vector_search,
                conclude=None,
                l1=_kwargs.get("l1"),
            )

        def executor(data: dict) -> WorkerAdaptation:
            return adapt_worker(data, answer=answer)

        service = TaskService(self.store, executor=executor, wait_seconds=30)
        submission = service.submit(_request())
        task_id = submission.view.id
        service.spawn(task_id, submission.data)
        self.assertTrue(retrieve_entered.wait(timeout=10))

        self._assert_path_visible_without_worker(task_id, service)

        release.set()
        final = service.wait_for(task_id)
        self.assertEqual(final.state, TaskState.COMPLETED)
        self.assertIn("lng.station.worker.output/v1", _schemas(final))

    def test_task_path_in_sqlite_while_vector_blocked(self) -> None:
        retrieve_entered = threading.Event()
        release = threading.Event()

        def keyword_search(query: str, *, limit: int) -> list[dict]:
            return [_LEAF]

        def vector_search(query: str, *, limit: int) -> list[dict]:
            retrieve_entered.set()
            self.assertTrue(release.wait(timeout=10))
            return []

        def answer(_question: str, **_kwargs: object) -> dict[str, object]:
            from app.query import answer_question

            return answer_question(
                _question,
                keyword_search=keyword_search,
                vector_search=vector_search,
                conclude=None,
                l1=_kwargs.get("l1"),
            )

        def executor(data: dict) -> WorkerAdaptation:
            return adapt_worker(data, answer=answer)

        service = TaskService(self.store, executor=executor, wait_seconds=30)
        submission = service.submit(_request())
        task_id = submission.view.id
        service.spawn(task_id, submission.data)
        self.assertTrue(retrieve_entered.wait(timeout=10))

        self._assert_path_visible_without_worker(task_id, service)

        release.set()
        final = service.wait_for(task_id)
        self.assertEqual(final.state, TaskState.COMPLETED)
        self.assertEqual(_schemas(final)[-1], "lng.station.worker.output/v1")


if __name__ == "__main__":
    unittest.main()
"""Task acceptance commits before a fake execution emits later frames."""

from __future__ import annotations

import tempfile
import threading
import unittest
from pathlib import Path

from app.a2a.adapter import WorkerAdaptation
from app.a2a.machine import TaskState
from app.a2a.models import SendMessageRequest
from app.a2a.service import TaskService, fake_executor
from app.a2a.store import SqliteTaskStore


def _request(message_id: str = "msg-1") -> SendMessageRequest:
    return SendMessageRequest.model_validate(
        {
            "message": {
                "messageId": message_id,
                "role": "ROLE_USER",
                "parts": [
                    {
                        "mediaType": "application/json",
                        "data": {
                            "schema": "lng.station.worker.input/v1",
                            "trace_id": "trace-001",
                            "actor": {"user_id": "user-001"},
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
    )


class TaskServiceTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "tasks.sqlite"
        self.store = SqliteTaskStore(self.path)
        self.addCleanup(self.store.close)
        self.calls = 0

        def executor(data: dict) -> object:
            self.calls += 1
            return fake_executor(data)

        self.service = TaskService(self.store, executor=executor, wait_seconds=1)

    def test_closing_the_stream_leaves_the_background_run_going(self) -> None:
        entered = threading.Event()
        release = threading.Event()

        def executor(data: dict) -> object:
            entered.set()
            self.assertTrue(release.wait(2))
            self.calls += 1
            return fake_executor(data)

        service = TaskService(self.store, executor=executor, wait_seconds=1)
        submission = service.submit(_request())
        reader = SqliteTaskStore(self.path)
        self.addCleanup(reader.close)
        service.spawn(submission.view.id, submission.data)
        self.assertTrue(entered.wait(2))
        events = service.iter_events(submission)
        first = next(events)
        events.close()
        self.assertEqual(first.task.status.state, TaskState.WORKING)
        self.assertEqual(reader.get(submission.view.id).state, TaskState.WORKING)
        self.assertEqual(self.calls, 0)
        release.set()
        stored = reader.get(submission.view.id)
        for _ in range(50):
            stored = reader.get(submission.view.id)
            if stored.state is TaskState.COMPLETED:
                break
            threading.Event().wait(0.02)
        self.assertEqual(stored.state, TaskState.COMPLETED)
        self.assertEqual(stored.artifacts[-1]["parts"][0]["data"]["status"], "completed")
        self.assertEqual(self.calls, 1)

    def test_rejected_artifact_still_fails_the_task(self) -> None:
        def executor(data: dict) -> WorkerAdaptation:
            adapted = fake_executor(data)
            poisoned = dict(adapted.artifact_data)
            poisoned["authorization"] = "secret"
            return WorkerAdaptation(
                task_outcome=adapted.task_outcome,
                artifact_data=poisoned,
                trace_id=adapted.trace_id,
                actor=adapted.actor,
            )

        service = TaskService(self.store, executor=executor, wait_seconds=1)
        submission = service.submit(_request("msg-secret"))
        view = service.run(submission.view.id, submission.data)
        self.assertEqual(view.state, TaskState.FAILED)
        data = view.artifacts[-1]["parts"][0]["data"]
        self.assertEqual(data["output"], {"error": "worker_failed"})
        self.assertEqual(data["speech"], "这一步没有完成。")
        self.assertNotIn("secret", str(view.artifacts))
        self.assertEqual(service.as_task(view).status.message.parts[0].text, "这一步没有完成。")

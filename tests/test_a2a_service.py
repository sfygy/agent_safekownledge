"""Task acceptance commits before a fake execution emits later frames."""

from __future__ import annotations

import tempfile
import threading
import unittest
from pathlib import Path

from app.a2a.adapter import WorkerAdaptation
from app.a2a.machine import TaskState
from app.a2a.models import ChannelOutput, SendMessageRequest, wire_dump
from app.a2a.service import TaskService, fake_executor
from app.a2a.store import SqliteTaskStore
from tests.a2a_fixtures import channel_message, text_output


def _request(message_id: str = "msg-1") -> SendMessageRequest:
    return SendMessageRequest.model_validate(
        {"message": channel_message(message_id, "什么是逸散性泄漏？")}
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

    def test_canceled_execution_cannot_publish_or_finish_the_next_round(self) -> None:
        first = self.service.submit(_request())
        task_id = first.view.id
        resumed = []
        aborted = []

        def late_executor(data):
            self.service.cancel(task_id)
            request = SendMessageRequest.model_validate({
                "message": channel_message("msg-2", "new question", task_id=task_id)
            })
            resumed.append(self.service.submit(request))
            callbacks = data["config"]["configurable"]
            aborted.append(callbacks["l2_abort"]())
            callbacks["l1_publish"]({"schema": "lng.local.task_path/v0", "steps": []})
            return fake_executor(data)

        old = TaskService(self.store, executor=late_executor)
        after = old.run(task_id, first.data)
        self.assertEqual(aborted, [True])
        self.assertEqual(after.state, TaskState.WORKING)
        self.assertEqual(after.artifacts, ())
        stale = self.store.finish(task_id, TaskState.FAILED, {}, expected_message_id="msg-1")
        self.assertEqual(stale.effect, "discarded")
        final = self.service.run(task_id, resumed[0].data)
        self.assertEqual(final.state, TaskState.INPUT_REQUIRED)
        self.assertEqual(final.message_ids, ("msg-1", "msg-2"))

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
            if stored.state is TaskState.INPUT_REQUIRED:
                break
            threading.Event().wait(0.02)
        self.assertEqual(stored.state, TaskState.INPUT_REQUIRED)
        self.assertEqual(stored.artifacts[-1]["parts"][0]["data"], text_output("按原文回答。"))
        self.assertEqual(self.calls, 1)

    def test_multiple_full_artifacts_are_committed_before_delivery(self) -> None:
        submission = self.service.submit(_request())
        task_id = submission.view.id
        reader = SqliteTaskStore(self.path)
        self.addCleanup(reader.close)
        events = self.service.iter_events(submission)
        self.addCleanup(events.close)
        opened = wire_dump(next(events))["task"]
        self.assertEqual(opened, self.service.as_task(reader.get(task_id)).wire())

        expected = []
        for text in ("第一份答复。", "第二份答复。"):
            data = text_output(text)
            self.store.append_working(task_id, ChannelOutput.model_validate(data))
            update = wire_dump(next(events))["artifactUpdate"]
            artifact = update["artifact"]
            self.assertEqual(update["taskId"], task_id)
            self.assertEqual(update["contextId"], opened["contextId"])
            self.assertEqual(artifact["parts"], [{"mediaType": "application/json", "data": data}])
            expected.append(artifact)
            committed = reader.get(task_id)
            self.assertEqual(committed.state, TaskState.WORKING)
            self.assertEqual(self.service.as_task(committed).wire()["artifacts"], expected)

        self.service.run(task_id, submission.data)
        final = [wire_dump(event) for event in events]
        expected.append(final[0]["artifactUpdate"]["artifact"])
        snapshot = self.service.as_task(reader.get(task_id)).wire()
        self.assertEqual(snapshot["artifacts"], expected)
        self.assertEqual(len({artifact["artifactId"] for artifact in expected}), 3)
        self.assertEqual(final[-1]["statusUpdate"]["status"], snapshot["status"])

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
        self.assertEqual(service.as_task(view).status.message.parts[0].data, {"text": "这一步没有完成。"})
        self.assertEqual(service.as_task(view).artifacts, [])

    def test_non_empty_business_task_id_echoes_task_id_and_text_in_channel_output(self) -> None:
        business_id = "c8d2f1bb-2e33-4f01-8b22-77d1e3f5a303"
        request = SendMessageRequest.model_validate(
            {
                "message": channel_message(
                    "msg-biz-1",
                    "什么是逸散性泄漏？",
                    business_task_id=business_id,
                    session_id="sess-brain-1",
                )
            }
        )
        submission = self.service.submit(request)
        self.assertTrue(submission.execute)
        self.assertEqual(submission.view.business_task_id, business_id)
        view = self.service.run(submission.view.id, submission.data)
        self.assertEqual(view.state, TaskState.INPUT_REQUIRED)
        expected = {
            "schema": "lng.station.channel.output/v1",
            "task_id": business_id,
            "text": "按原文回答。",
            "blocks": [{"type": "text", "style": "body", "content": "按原文回答。"}],
        }
        self.assertEqual(self.service.as_task(view).wire()["artifacts"][-1]["parts"][0]["data"], expected)

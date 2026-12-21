"""L1 artifacts are published through the A2A worker path."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.a2a.adapter import WorkerAdaptation, adapt_worker
from app.a2a.machine import TaskState
from app.a2a.models import SendMessageRequest, wire_dump
from app.a2a.service import TaskService, _worker_data_with_l1
from app.a2a.store import SqliteTaskStore
from tests.a2a_fixtures import channel_message


def _request(question: str = "什么是逸散性泄漏？") -> SendMessageRequest:
    return SendMessageRequest.model_validate({"message": channel_message("msg-l1", question)})


def _artifact_payload(artifact: dict) -> dict:
    parts = artifact.get("parts")
    if not isinstance(parts, list) or not parts:
        return {}
    data = parts[0].get("data")
    return data if isinstance(data, dict) else {}


class L1A2AStreamTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "tasks.sqlite"
        self.store = SqliteTaskStore(self.path)
        self.addCleanup(self.store.close)

    def test_service_persists_path_progress_and_final_artifacts(self) -> None:
        leaf = {
            "leaf_id": "leaf-1",
            "doc_name": "细则",
            "locator": "第1条",
            "leaf_type": "definition",
            "text": "逸散性泄漏指在密闭空间之外逐渐泄漏。",
            "level": "集团级",
            "score": 20,
        }

        def keyword_search(query: str, *, limit: int) -> list[dict]:
            return [leaf]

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

        service = TaskService(self.store, executor=executor, wait_seconds=5)
        submission = service.submit(_request())
        view = service.run(submission.view.id, submission.data)
        self.assertEqual(view.state, TaskState.INPUT_REQUIRED)
        payloads = [_artifact_payload(item) for item in view.artifacts]
        schemas = [item.get("schema") for item in payloads]
        self.assertIn("lng.local.task_path/v0", schemas)
        progress = [item for item in payloads if item.get("schema") == "lng.local.task_progress/v0"]
        self.assertGreaterEqual(len(progress), 2)
        for item in progress:
            self.assertLess(item.get("progress", {}).get("percent", 0), 100)
        final = payloads[-2]
        self.assertEqual(final.get("schema"), "lng.station.worker.output/v1")
        self.assertEqual(final.get("progress", {}).get("percent"), 100)
        self.assertLess(schemas.index("lng.local.task_path/v0"), schemas.index("lng.station.worker.output/v1"))
        self.assertIn("出处：《细则》第1条。", final["speech"])
        frames = [wire_dump(event) for event in service.iter_events(submission)]
        updates = [frame["artifactUpdate"]["artifact"] for frame in frames if "artifactUpdate" in frame]
        self.assertEqual(updates, service.as_task(view).wire()["artifacts"])
        self.assertEqual(len(updates), 1)
        quote, = updates[0]["parts"][0]["data"]["blocks"]
        self.assertEqual(quote["type"], "quote")
        self.assertEqual(quote["content"], final["output"]["citations"][0]["quote"])
        self.assertEqual(quote["citation"], "出处：《细则》第1条")
        milestones = [
            frame["statusUpdate"]["status"]["message"]["parts"][0]["data"]
            for frame in frames if "statusUpdate" in frame and "message" in frame["statusUpdate"]["status"]
        ]
        opening = frames[0]["task"]["status"]["message"]["parts"][0]["data"]
        self.assertEqual(
            opening,
            {
                "schema": "lng.station.channel.output/v1",
                "task_id": None,
                "text": "正在检索安全经验知识。",
                "blocks": [{"type": "inner", "content": "正在检索安全经验知识。"}],
            },
        )
        self.assertEqual(
            milestones,
            [
                {
                    "schema": "lng.station.channel.output/v1",
                    "task_id": None,
                    "text": item["progress"]["milestone"],
                    "blocks": [{"type": "inner", "content": item["progress"]["milestone"]}],
                }
                for item in progress
            ],
        )

    def test_emergency_still_invokes_graph_and_reaches_delegate(self) -> None:
        def executor(data: dict) -> WorkerAdaptation:
            def answer(q: str, **kw: object) -> dict[str, object]:
                from app.query import answer_question

                return answer_question(q, conclude=None, l1=kw.get("l1"))

            return adapt_worker(data, answer=answer)

        service = TaskService(self.store, executor=executor, wait_seconds=3)
        submission = service.submit(_request("这边漏了！"))
        view = service.run(submission.view.id, submission.data)
        schemas = [_artifact_payload(item).get("schema") for item in view.artifacts]
        self.assertIn("lng.local.task_path/v0", schemas)
        self.assertEqual(view.artifacts[-1]["parts"][0]["data"].get("status"), "need_delegate")
        self.assertEqual(view.artifacts[-1]["parts"][0]["data"].get("progress", {}).get("percent"), 100)

    def test_failed_task_keeps_progress_below_one_hundred(self) -> None:
        def keyword_search(query: str, *, limit: int) -> list[dict]:
            raise RuntimeError("kingbase down")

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

        service = TaskService(self.store, executor=executor, wait_seconds=5)
        submission = service.submit(_request())
        view = service.run(submission.view.id, submission.data)
        self.assertEqual(view.state, TaskState.FAILED)
        final = view.artifacts[-1]["parts"][0]["data"]
        self.assertEqual(final.get("status"), "failed")
        percent = final.get("progress", {}).get("percent", 0)
        self.assertGreater(percent, 0)
        self.assertLess(percent, 100)

    def test_adapt_worker_reads_publish_from_configurable(self) -> None:
        captured: list[dict] = []

        def publish(body: dict) -> None:
            captured.append(dict(body))

        data = _worker_data_with_l1(
            {
                "schema": "lng.station.worker.input/v1",
                "actor": {"user_id": "user-001"},
                "contract": {"intent": "knowledge_qa"},
                "step_input": {"mode": "answer", "question": "这边漏了！"},
            },
            publish,
        )
        adapted = adapt_worker(
            data,
            answer=lambda q, **kw: __import__("app.query", fromlist=["answer_question"]).answer_question(
                q,
                conclude=None,
                l1=kw.get("l1"),
            ),
        )
        self.assertTrue(any(item.get("schema") == "lng.local.task_path/v0" for item in captured))
        self.assertEqual(adapted.task_outcome, TaskState.INPUT_REQUIRED)


if __name__ == "__main__":
    unittest.main()

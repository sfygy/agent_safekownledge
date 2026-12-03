"""Gate D2: real business executor over HTTP SSE (POST /message:stream)."""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.a2a.router import mount_a2a
from app.a2a.service import knowledge_executor
from app.a2a.store import SqliteTaskStore
from app.config import load_settings

QUESTION = "什么是逸散性泄漏？"
_CAPTURE_PATH = Path(__file__).resolve().parents[1] / "artifacts" / "l1" / "gate_d2_sse_capture.json"


def _headers() -> dict[str, str]:
    return {"A2A-Version": "1.0", "Content-Type": "application/json"}


def _payload(question: str = QUESTION) -> dict[str, object]:
    return {
        "message": {
            "messageId": "msg-gate-d2",
            "role": "ROLE_USER",
            "parts": [
                {
                    "mediaType": "application/json",
                    "data": {
                        "schema": "lng.station.worker.input/v1",
                        "trace_id": "trace-gate-d2",
                        "actor": {"user_id": "gate-d2", "role": "main_operator"},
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


def _parse_sse(text: str) -> list[dict[str, object]]:
    frames: list[dict[str, object]] = []
    for line in text.splitlines():
        if line.startswith("data: "):
            frames.append(json.loads(line.removeprefix("data: ")))
    return frames


def _artifact_schema(frame: dict[str, object]) -> str | None:
    update = frame.get("artifactUpdate")
    if not isinstance(update, dict):
        return None
    artifact = update.get("artifact")
    if not isinstance(artifact, dict):
        return None
    parts = artifact.get("parts")
    if not isinstance(parts, list) or not parts:
        return None
    data = parts[0].get("data")
    if not isinstance(data, dict):
        return None
    schema = data.get("schema")
    return str(schema) if isinstance(schema, str) else None


def _progress_percent(frame: dict[str, object]) -> int | None:
    update = frame.get("artifactUpdate")
    if not isinstance(update, dict):
        return None
    artifact = update.get("artifact")
    if not isinstance(artifact, dict):
        return None
    parts = artifact.get("parts")
    if not isinstance(parts, list) or not parts:
        return None
    data = parts[0].get("data")
    if not isinstance(data, dict) or data.get("schema") != "lng.local.task_progress/v0":
        return None
    progress = data.get("progress")
    if not isinstance(progress, dict):
        return None
    percent = progress.get("percent")
    return int(percent) if isinstance(percent, (int, float)) else None


def _frame_kind(frame: dict[str, object]) -> str:
    if "task" in frame:
        return "task"
    if "artifactUpdate" in frame:
        return "artifactUpdate"
    if "statusUpdate" in frame:
        return "statusUpdate"
    return "unknown"


def _task_id_from_frame(frame: dict[str, object]) -> str | None:
    if "task" in frame:
        task = frame.get("task")
        if isinstance(task, dict) and isinstance(task.get("id"), str):
            return task["id"]
    if "artifactUpdate" in frame:
        update = frame.get("artifactUpdate")
        if isinstance(update, dict) and isinstance(update.get("taskId"), str):
            return update["taskId"]
    if "statusUpdate" in frame:
        update = frame.get("statusUpdate")
        if isinstance(update, dict) and isinstance(update.get("taskId"), str):
            return update["taskId"]
    return None


def _terminal_state(frame: dict[str, object]) -> str | None:
    if "statusUpdate" not in frame:
        return None
    update = frame.get("statusUpdate")
    if not isinstance(update, dict):
        return None
    status = update.get("status")
    if not isinstance(status, dict):
        return None
    state = status.get("state")
    return str(state) if isinstance(state, str) else None


def _event_order_summary(frames: list[dict[str, object]]) -> list[dict[str, object]]:
    order: list[dict[str, object]] = []
    for index, frame in enumerate(frames):
        item: dict[str, object] = {
            "index": index,
            "kind": _frame_kind(frame),
            "taskId": _task_id_from_frame(frame),
        }
        schema = _artifact_schema(frame)
        if schema:
            item["artifact_schema"] = schema
        terminal = _terminal_state(frame)
        if terminal:
            item["terminal_state"] = terminal
        order.append(item)
    return order


def _assert_task_ids_consistent(frames: list[dict[str, object]], testcase: unittest.TestCase) -> str:
    testcase.assertTrue(frames)
    task_id = _task_id_from_frame(frames[0])
    testcase.assertIsNotNone(task_id)
    assert task_id is not None
    for frame in frames[1:]:
        frame_id = _task_id_from_frame(frame)
        if frame_id is not None:
            testcase.assertEqual(frame_id, task_id)
    return task_id


def save_gate_d2_capture(
    *,
    raw_sse: str,
    frames: list[dict[str, object]],
    transport: str,
    base_url: str | None = None,
) -> None:
    _CAPTURE_PATH.parent.mkdir(parents=True, exist_ok=True)
    task_id = _task_id_from_frame(frames[0]) if frames else None
    payload = {
        "transport": transport,
        "base_url": base_url,
        "question": QUESTION,
        "task_id": task_id,
        "frame_count": len(frames),
        "event_order": _event_order_summary(frames),
        "raw_sse": raw_sse,
        "frames": frames,
    }
    _CAPTURE_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _real_retrieval_available() -> str | None:
    try:
        from app.retrieval import connect_kingbase, search_leaves

        with connect_kingbase() as connection:
            connection.execute("SELECT 1")
        hits = search_leaves("逸散性泄漏", limit=1)
        if not hits.get("keyword") and not hits.get("vector"):
            return "知识库探针无命中"
        return None
    except Exception as exc:  # noqa: BLE001
        return str(exc)


def _read_stream_sse(application: FastAPI) -> str:
    with TestClient(application) as client:
        with client.stream(
            "POST",
            "/message:stream",
            json=_payload(),
            headers=_headers(),
        ) as response:
            if response.status_code != 200:
                raise AssertionError(f"HTTP {response.status_code}: {response.text!r}")
            content_type = response.headers.get("content-type", "")
            if "text/event-stream" not in content_type:
                raise AssertionError(f"unexpected content-type: {content_type}")
            return "".join(response.iter_text())


class GateD2SSEHTTPTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._skip = _real_retrieval_available()

    def setUp(self) -> None:
        if self._skip:
            self.skipTest(f"Gate D2 需要真实 Kingbase/Milvus：{self._skip}")
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._store = SqliteTaskStore(Path(self._tmp.name) / "gate_d2.sqlite")
        self.addCleanup(self._store.close)
        self._application = FastAPI()
        mount_a2a(self._application, load_settings(), store=self._store, executor=knowledge_executor)

    def test_message_stream_real_kb_path_progress_and_result(self) -> None:
        body = _read_stream_sse(self._application)
        frames = _parse_sse(body)
        self.assertGreaterEqual(len(frames), 4)

        self.assertIn("task", frames[0])
        task = frames[0]["task"]
        self.assertIsInstance(task, dict)
        self.assertTrue(task.get("id"))
        self.assertEqual(task["status"]["state"], "TASK_STATE_WORKING")

        artifact_schemas: list[str] = []
        progress_percents: list[int] = []
        for frame in frames:
            schema = _artifact_schema(frame)
            if schema:
                artifact_schemas.append(schema)
            percent = _progress_percent(frame)
            if percent is not None:
                progress_percents.append(percent)

        self.assertIn("lng.local.task_path/v0", artifact_schemas)
        path_index = artifact_schemas.index("lng.local.task_path/v0")
        progress_count = artifact_schemas.count("lng.local.task_progress/v0")
        self.assertGreaterEqual(progress_count, 2)
        self.assertIn("lng.station.worker.output/v1", artifact_schemas)
        worker_index = len(artifact_schemas) - 1 - list(reversed(artifact_schemas)).index(
            "lng.station.worker.output/v1"
        )
        self.assertLess(path_index, worker_index)

        if len(progress_percents) >= 2:
            for left, right in zip(progress_percents, progress_percents[1:]):
                self.assertLessEqual(left, right)

        pre_terminal = [p for p in progress_percents if p < 100]
        if pre_terminal:
            self.assertLess(max(pre_terminal), 100)

        terminal = frames[-1]
        self.assertIn("statusUpdate", terminal)
        self.assertEqual(terminal["statusUpdate"]["status"]["state"], "TASK_STATE_COMPLETED")
        self.assertEqual(terminal["statusUpdate"]["taskId"], task["id"])

        task_id = _assert_task_ids_consistent(frames, self)
        worker_frames = [f for f in frames if _artifact_schema(f) == "lng.station.worker.output/v1"]
        self.assertTrue(worker_frames)
        worker_index = frames.index(worker_frames[-1])
        status_index = len(frames) - 1
        self.assertLess(worker_index, status_index)
        self.assertIn("statusUpdate", frames[status_index])
        self.assertEqual(_frame_kind(frames[status_index]), "statusUpdate")

        save_gate_d2_capture(raw_sse=body, frames=frames, transport="http_testclient")
        self.assertTrue(_CAPTURE_PATH.is_file())
        self.assertEqual(task_id, task["id"])

    def test_live_base_url_when_configured(self) -> None:
        """Optional: set GATE_D2_BASE_URL=http://127.0.0.1:8000 to hit a running uvicorn."""
        import os

        base = os.getenv("GATE_D2_BASE_URL", "").strip()
        if not base:
            self.skipTest("未设置 GATE_D2_BASE_URL，跳过对外 HTTP 探针")

        async def read_live() -> str:
            async with httpx.AsyncClient(base_url=base.rstrip("/"), timeout=180.0) as client:
                async with client.stream(
                    "POST",
                    "/message:stream",
                    json=_payload(),
                    headers=_headers(),
                ) as response:
                    self.assertEqual(response.status_code, 200)
                    parts: list[str] = []
                    async for chunk in response.aiter_text():
                        parts.append(chunk)
                    return "".join(parts)

        text = asyncio.run(read_live())
        schemas = [s for s in (_artifact_schema(f) for f in _parse_sse(text)) if s]
        self.assertIn("lng.local.task_path/v0", schemas)
        self.assertIn("lng.station.worker.output/v1", schemas)


if __name__ == "__main__":
    unittest.main()
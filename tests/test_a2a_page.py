"""The A2A workbench is served as an independent page."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app

_A2A_HTML = (Path(__file__).resolve().parents[1] / "web" / "a2a.html").read_text(encoding="utf-8")


_TERMINAL_TASK_STATES = frozenset(
    {
        "TASK_STATE_COMPLETED",
        "TASK_STATE_FAILED",
        "TASK_STATE_INPUT_REQUIRED",
        "TASK_STATE_CANCELED",
        "TASK_STATE_REJECTED",
    }
)


def _is_terminal_task_state(task_state: str) -> bool:
    return task_state in _TERMINAL_TASK_STATES


def _should_cap_progress_at_100(task_state: str, worker_status: str | None) -> bool:
    """Mirror ``shouldCapProgressAt100`` in ``web/a2a.html`` for contract tests."""

    if task_state == "TASK_STATE_COMPLETED":
        return True
    if task_state == "TASK_STATE_INPUT_REQUIRED":
        return worker_status in ("need_clarify", "need_delegate")
    return False


def _display_progress_percent(
    task_state: str,
    worker_status: str | None,
    worker_progress: int | None,
    latest_progress: int,
) -> int:
    percent = latest_progress
    if worker_progress is not None:
        percent = worker_progress
    if _should_cap_progress_at_100(task_state, worker_status):
        percent = max(percent, 100)
    return min(max(percent, 0), 100)


class A2APageTest(unittest.TestCase):
    def test_a2a_page_exposes_the_json_workbench(self) -> None:
        response = TestClient(app).get("/a2a")

        self.assertEqual(response.status_code, 200)
        self.assertIn("text/html", response.headers["content-type"])
        self.assertIn("/message:send", response.text)
        self.assertIn("/message:stream", response.text)
        self.assertIn("l1-observability", response.text)
        self.assertIn("task-path-track", response.text)
        self.assertIn("l1-progress-panel", response.text)
        self.assertIn("collectL1State", response.text)
        self.assertIn("isPlanArtifactPayload", response.text)
        self.assertIn('payload.output.kind === "task_plan"', response.text)
        self.assertIn('const REQUEST_ENDPOINT = "/message:stream"', response.text)
        self.assertIn("A2A-Version", response.text)
        self.assertIn("lng.station.worker.input/v1", response.text)
        self.assertIn("Artifact 汇总", response.text)
        self.assertIn("原始响应 JSON", response.text)
        self.assertIn("shouldCapProgressAt100", response.text)
        self.assertIn("isTerminalTaskState", response.text)
        self.assertIn("TASK_STATE_CANCELED", response.text)
        self.assertIn("TASK_STATE_REJECTED", response.text)


class A2ATerminalStateTest(unittest.TestCase):
    def test_canceled_and_rejected_are_terminal(self) -> None:
        self.assertTrue(_is_terminal_task_state("TASK_STATE_CANCELED"))
        self.assertTrue(_is_terminal_task_state("TASK_STATE_REJECTED"))

    def test_working_is_not_terminal(self) -> None:
        self.assertFalse(_is_terminal_task_state("TASK_STATE_WORKING"))

    def test_terminal_helper_in_page_source(self) -> None:
        self.assertIn("function isTerminalTaskState", _A2A_HTML)
        block = re.search(r"function isTerminalTaskState\(taskState\)\s*\{[\s\S]*?\n    \}", _A2A_HTML)
        self.assertIsNotNone(block)
        assert block is not None
        for state in _TERMINAL_TASK_STATES:
            self.assertIn(state, block.group(0))


class A2AProgressPercentTest(unittest.TestCase):
    def test_failed_task_keeps_worker_percent(self) -> None:
        self.assertEqual(_display_progress_percent("TASK_STATE_FAILED", "failed", 37, 37), 37)

    def test_completed_caps_to_100(self) -> None:
        self.assertEqual(_display_progress_percent("TASK_STATE_COMPLETED", "completed", 99, 50), 100)

    def test_need_clarify_caps_to_100(self) -> None:
        self.assertEqual(_display_progress_percent("TASK_STATE_INPUT_REQUIRED", "need_clarify", 75, 75), 100)

    def test_need_delegate_caps_to_100(self) -> None:
        self.assertEqual(_display_progress_percent("TASK_STATE_INPUT_REQUIRED", "need_delegate", 60, 60), 100)

    def test_working_does_not_cap(self) -> None:
        self.assertEqual(_display_progress_percent("TASK_STATE_WORKING", None, None, 62), 62)

    def test_should_cap_logic_matches_page_source(self) -> None:
        self.assertIn("function shouldCapProgressAt100", _A2A_HTML)
        self.assertRegex(_A2A_HTML, r'worker\.status === "need_clarify"')
        self.assertRegex(_A2A_HTML, r'worker\.status === "need_delegate"')
        cap_block = re.search(
            r"function shouldCapProgressAt100\(l1State\)\s*\{[\s\S]*?\n    \}",
            _A2A_HTML,
        )
        self.assertIsNotNone(cap_block)
        assert cap_block is not None
        self.assertNotIn("TASK_STATE_FAILED", cap_block.group(0))


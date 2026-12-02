"""The A2A workbench is served as an independent page."""

from __future__ import annotations

import unittest

from fastapi.testclient import TestClient

from app.main import app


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
        self.assertIn('const REQUEST_ENDPOINT = "/message:stream"', response.text)
        self.assertIn("A2A-Version", response.text)
        self.assertIn("lng.station.worker.input/v1", response.text)
        self.assertIn("Artifact 汇总", response.text)
        self.assertIn("原始响应 JSON", response.text)


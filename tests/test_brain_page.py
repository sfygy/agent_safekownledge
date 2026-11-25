"""The brain simulator page is served next to the worker invoke route."""

from __future__ import annotations

import unittest

from fastapi.testclient import TestClient

from app.main import app


class BrainPageTest(unittest.TestCase):
    def test_brain_page_points_at_the_worker_route(self) -> None:
        response = TestClient(app).get("/brain")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/html", response.headers["content-type"])
        self.assertIn("/v1/agent/safety_experience_kb/invoke", response.text)
        self.assertIn("brain-sim", response.text)
        self.assertIn("智能体收到大脑的请求", response.text)
        self.assertIn("智能体给出的回答", response.text)
        self.assertIn('"ontology_pack"', response.text)
        self.assertIn('"answer_status"', response.text)
        self.assertIn('"suggest_intent"', response.text)
        self.assertIn('"title_name"', response.text)

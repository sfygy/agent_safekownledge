"""Gate L2-A feature flag and planner configuration."""

from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest.mock import patch

from app.config import load_settings


class L2ConfigTest(unittest.TestCase):
    def test_l2_is_disabled_by_default(self) -> None:
        with patch.dict(
            os.environ,
            {
                "L2_PLANNER_ENABLED": "",
                "L2_EXECUTOR_ENABLED": "",
                "L2_PLANNER_PROVIDER": "",
                "L2_PLANNER_MODEL": "",
                "L2_PLANNER_ATTEMPTS": "",
                "L2_REPLAN_BUDGET": "",
                "L2_STEP_TIMEOUT_SECONDS": "",
                "OPENGAUSS_STATEMENT_TIMEOUT_MS": "",
                "MILVUS_SEARCH_TIMEOUT_SECONDS": "",
                "A2A_SSE_TIMEOUT_SECONDS": "",
                "ADMIN_BEARER_TOKEN": "",
            },
            clear=False,
        ):
            settings = load_settings(Path(__file__).resolve().parents[1])
        self.assertFalse(settings.l2_planner_enabled)
        self.assertFalse(settings.l2_executor_enabled)
        self.assertFalse(settings.l2_planner_configured)
        self.assertEqual(settings.planner_timeout_seconds, 30)
        self.assertEqual(settings.planner_attempts, 2)
        self.assertEqual(settings.l2_replan_budget, 1)
        self.assertEqual(settings.l2_redaction_strategy, "allowlisted_fields")
        self.assertEqual(settings.l2_step_timeout_seconds, 30.0)
        self.assertEqual(settings.opengauss_statement_timeout_ms, 5000)
        self.assertEqual(settings.milvus_search_timeout_seconds, 10.0)
        self.assertEqual(settings.a2a_sse_timeout_seconds, 120.0)
        self.assertEqual(settings.admin_bearer_token, "")

    def test_l2_can_be_disabled_explicitly(self) -> None:
        with patch.dict(
            os.environ,
            {
                "L2_PLANNER_ENABLED": "false",
                "L2_EXECUTOR_ENABLED": "false",
                "L2_PLANNER_PROVIDER": "",
                "L2_PLANNER_MODEL": "",
            },
            clear=False,
        ):
            settings = load_settings(Path(__file__).resolve().parents[1])
        self.assertFalse(settings.l2_planner_enabled)
        self.assertFalse(settings.l2_planner_configured)
        self.assertFalse(settings.l2_executor_enabled)

    def test_planner_settings_are_read_from_environment(self) -> None:
        with patch.dict(
            os.environ,
            {
                "L2_PLANNER_ENABLED": "true",
                "L2_EXECUTOR_ENABLED": "true",
                "L2_PLANNER_PROVIDER": "mock",
                "L2_PLANNER_MODEL": "planner-test",
                "L2_PLANNER_TIMEOUT_SECONDS": "12",
                "L2_PLANNER_ATTEMPTS": "1",
                "L2_STEP_TIMEOUT_SECONDS": "15.5",
                "L2_REDACTION_STRATEGY": "allowlisted_fields",
                "OPENGAUSS_STATEMENT_TIMEOUT_MS": "3000",
                "MILVUS_SEARCH_TIMEOUT_SECONDS": "6.5",
                "A2A_SSE_TIMEOUT_SECONDS": "45",
                "ADMIN_BEARER_TOKEN": "admin-test-token",
            },
            clear=False,
        ):
            settings = load_settings(Path(__file__).resolve().parents[1])
        self.assertTrue(settings.l2_planner_enabled)
        self.assertTrue(settings.l2_planner_configured)
        self.assertTrue(settings.l2_executor_enabled)
        self.assertEqual(settings.planner_provider, "mock")
        self.assertEqual(settings.planner_model, "planner-test")
        self.assertEqual(settings.planner_timeout_seconds, 12)
        self.assertEqual(settings.l2_step_timeout_seconds, 15.5)
        self.assertEqual(settings.opengauss_statement_timeout_ms, 3000)
        self.assertEqual(settings.milvus_search_timeout_seconds, 6.5)
        self.assertEqual(settings.a2a_sse_timeout_seconds, 45.0)
        self.assertEqual(settings.admin_bearer_token, "admin-test-token")


if __name__ == "__main__":
    unittest.main()

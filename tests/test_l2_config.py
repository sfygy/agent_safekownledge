"""Gate L2-A feature flag and planner configuration."""

from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest.mock import patch

from app.config import load_settings


class L2ConfigTest(unittest.TestCase):
    def test_l2_is_the_default_route(self) -> None:
        with patch.dict(
            os.environ,
            {
                "L2_PLANNER_ENABLED": "",
                "L2_EXECUTOR_ENABLED": "",
                "L2_PLANNER_PROVIDER": "",
                "L2_PLANNER_MODEL": "",
                "L2_PLANNER_ATTEMPTS": "",
                "L2_REPLAN_BUDGET": "",
            },
            clear=False,
        ):
            settings = load_settings(Path(__file__).resolve().parents[1])
        self.assertTrue(settings.l2_planner_enabled)
        self.assertTrue(settings.l2_executor_enabled)
        self.assertFalse(settings.l2_planner_configured)
        self.assertEqual(settings.planner_timeout_seconds, 30)
        self.assertEqual(settings.planner_attempts, 2)
        self.assertEqual(settings.l2_replan_budget, 1)
        self.assertEqual(settings.l2_redaction_strategy, "allowlisted_fields")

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
                "L2_REDACTION_STRATEGY": "allowlisted_fields",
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


if __name__ == "__main__":
    unittest.main()

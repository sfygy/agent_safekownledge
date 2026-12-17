from __future__ import annotations

import os
import sys
import unittest
from unittest.mock import patch

from scripts.run_g1_2_smoke_pipeline import main


class SmokePipelineGuardTests(unittest.TestCase):
    def test_full_pipeline_requires_explicit_password_or_skip_load(self) -> None:
        with patch.dict(os.environ, {}, clear=True), patch.object(
            sys,
            "argv",
            [
                "run_g1_2_smoke_pipeline.py",
                "--skip-eval",
                "--skip-isolation",
            ],
        ):
            with self.assertRaisesRegex(SystemExit, "未设 OPENGAUSS_PASSWORD"):
                main()


if __name__ == "__main__":
    unittest.main()

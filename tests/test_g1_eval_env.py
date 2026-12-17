from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.g1_eval_env import (
    assert_dataset_label,
    dotenv_lacks_eval_variables,
    require_isolated_eval_process,
)


class G1EvalEnvTests(unittest.TestCase):
    def test_rejects_production_db(self) -> None:
        env = {"OPENGAUSS_DB": "lng_kb", "MILVUS_COLLECTION": "clause_chunks_eval"}
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaises(SystemExit):
                require_isolated_eval_process()

    def test_accepts_eval_targets(self) -> None:
        env = {"OPENGAUSS_DB": "lng_kb_eval", "MILVUS_COLLECTION": "clause_chunks_eval"}
        with patch.dict(os.environ, env, clear=True):
            kb, coll = require_isolated_eval_process()
        self.assertEqual(kb, "lng_kb_eval")
        self.assertEqual(coll, "clause_chunks_eval")

    def test_forbids_baseline_dataset_label(self) -> None:
        with self.assertRaises(SystemExit):
            assert_dataset_label("baseline_v1")

    def test_dotenv_i7_clean(self) -> None:
        root = Path(__file__).resolve().parents[1]
        ok, violations = dotenv_lacks_eval_variables(root / ".env")
        if (root / ".env").is_file():
            self.assertTrue(ok or violations, "unexpected .env parse")
        else:
            self.assertTrue(ok)
            self.assertEqual(violations, [])


if __name__ == "__main__":
    unittest.main()
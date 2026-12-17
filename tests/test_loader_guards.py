"""I6 / I6b loader guard checks without touching production stores."""

from __future__ import annotations

import os
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

from scripts.load_guards import guard_kingbase_load, guard_milvus_load


class LoaderGuardRejectionTests(unittest.TestCase):
    def test_kingbase_rejects_missing_password(self) -> None:
        env = {"OPENGAUSS_DB": "lng_kb_eval"}
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaises(SystemExit) as ctx:
                guard_kingbase_load(allow_baseline=False)
        self.assertIn("OPENGAUSS_PASSWORD", str(ctx.exception))

    def test_kingbase_rejects_production_without_flag(self) -> None:
        env = {"OPENGAUSS_PASSWORD": "secret", "OPENGAUSS_DB": "lng_kb"}
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaises(SystemExit) as ctx:
                guard_kingbase_load(allow_baseline=False)
        self.assertIn("lng_kb", str(ctx.exception))

    def test_kingbase_rejects_baseline_without_explicit_env(self) -> None:
        env = {"OPENGAUSS_PASSWORD": "secret"}
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaises(SystemExit) as ctx:
                guard_kingbase_load(allow_baseline=True)
        self.assertIn("OPENGAUSS_DB=agents", str(ctx.exception))

    def test_milvus_rejects_missing_password(self) -> None:
        env = {"MILVUS_COLLECTION": "clause_chunks_eval"}
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaises(SystemExit) as ctx:
                guard_milvus_load(allow_baseline=False)
        self.assertIn("OPENGAUSS_PASSWORD", str(ctx.exception))

    def test_milvus_rejects_production_without_flag(self) -> None:
        env = {"OPENGAUSS_PASSWORD": "secret", "MILVUS_COLLECTION": "clause_chunks"}
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaises(SystemExit) as ctx:
                guard_milvus_load(allow_baseline=False)
        self.assertIn("clause_chunks", str(ctx.exception))

    def test_milvus_rejects_default_production_without_flag(self) -> None:
        env = {"OPENGAUSS_PASSWORD": "secret"}
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaises(SystemExit) as ctx:
                guard_milvus_load(allow_baseline=False)
        self.assertIn("clause_chunks", str(ctx.exception))

    def test_milvus_rejects_baseline_without_explicit_env(self) -> None:
        env = {"OPENGAUSS_PASSWORD": "secret"}
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaises(SystemExit) as ctx:
                guard_milvus_load(allow_baseline=True)
        self.assertIn("MILVUS_COLLECTION=clause_chunks", str(ctx.exception))


class LoaderGuardAllowTests(unittest.TestCase):
    def test_kingbase_eval_target_passes_without_print(self) -> None:
        env = {"OPENGAUSS_PASSWORD": "secret", "OPENGAUSS_DB": "lng_kb_eval"}
        with patch.dict(os.environ, env, clear=True):
            buffer = StringIO()
            with redirect_stdout(buffer):
                target = guard_kingbase_load(allow_baseline=False)
        self.assertEqual(target, "lng_kb_eval")
        self.assertEqual(buffer.getvalue(), "")

    def test_kingbase_baseline_prints_before_load(self) -> None:
        env = {
            "OPENGAUSS_PASSWORD": "secret",
            "OPENGAUSS_DB": "lng_kb",
        }
        with patch.dict(os.environ, env, clear=True):
            buffer = StringIO()
            with redirect_stdout(buffer):
                target = guard_kingbase_load(allow_baseline=True)
        self.assertEqual(target, "lng_kb")
        self.assertIn("TRUNCATE", buffer.getvalue())

    def test_milvus_eval_target_passes_without_print(self) -> None:
        env = {
            "OPENGAUSS_PASSWORD": "secret",
            "MILVUS_COLLECTION": "clause_chunks_eval",
        }
        with patch.dict(os.environ, env, clear=True):
            buffer = StringIO()
            with redirect_stdout(buffer):
                collection = guard_milvus_load(allow_baseline=False)
        self.assertEqual(collection, "clause_chunks_eval")
        self.assertEqual(buffer.getvalue(), "")

    def test_milvus_baseline_prints_before_drop(self) -> None:
        env = {
            "OPENGAUSS_PASSWORD": "secret",
            "MILVUS_COLLECTION": "clause_chunks",
        }
        with patch.dict(os.environ, env, clear=True):
            buffer = StringIO()
            with redirect_stdout(buffer):
                collection = guard_milvus_load(allow_baseline=True)
        self.assertEqual(collection, "clause_chunks")
        self.assertIn("drop/重建", buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
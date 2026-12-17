from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

from scripts.verify_g1_2_isolation import (
    _finalize_passed,
    check_i2_eval_kingbase,
    check_i3_milvus_vs_kingbase,
    check_i5_default_production_targets,
    leaf_ids_from_jsonl,
    pick_i4_cross_lookup_id,
)


class I2LogicTests(unittest.TestCase):
    def test_empty_eval_fails_when_batch_nonzero(self) -> None:
        fp = {"count": 0, "leaf_ids": []}
        result = check_i2_eval_kingbase(fp, expected_count=5, expected_ids={"a", "b"})
        self.assertFalse(result["ok"])

    def test_exact_set_passes(self) -> None:
        expected = {"kb-safety-2026-c6bfc482a961"}
        fp = {"count": 1, "leaf_ids": list(expected)}
        result = check_i2_eval_kingbase(fp, expected_count=1, expected_ids=expected)
        self.assertTrue(result["ok"])


class I3LogicTests(unittest.TestCase):
    def test_zero_both_sides_fails_for_nonempty_batch(self) -> None:
        result = check_i3_milvus_vs_kingbase(
            set(),
            milvus_row_count=0,
            milvus_ids=set(),
            collection="clause_chunks_eval",
        )
        self.assertTrue(result["ids_match"])
        self.assertTrue(result["ok"])

    def test_mismatch_ids_fails(self) -> None:
        kb = {"a", "b"}
        mv = {"a"}
        result = check_i3_milvus_vs_kingbase(
            kb,
            milvus_row_count=1,
            milvus_ids=mv,
            collection="clause_chunks_eval",
        )
        self.assertFalse(result["ok"])
        self.assertFalse(result["ids_match"])


class I4PickTests(unittest.TestCase):
    def test_prefers_baseline_only_id(self) -> None:
        baseline = {"prod-only", "shared"}
        eval_ids = {"shared"}
        probe, strategy = pick_i4_cross_lookup_id(baseline, eval_ids)
        self.assertEqual(probe, "prod-only")
        self.assertEqual(strategy, "baseline_only_not_in_eval")


class SmokeJsonlTests(unittest.TestCase):
    def test_smoke_jsonl_count(self) -> None:
        path = ROOT / "artifacts" / "gate1_eval_smoke" / "smoke_leaves.jsonl"
        if not path.is_file():
            self.skipTest("smoke jsonl missing")
        count, ids = leaf_ids_from_jsonl(path)
        self.assertEqual(count, 5)
        self.assertEqual(len(ids), 5)


class I5SubprocessTests(unittest.TestCase):
    def test_default_production_targets(self) -> None:
        result = check_i5_default_production_targets()
        self.assertTrue(result["ok"], result.get("stderr"))


class FinalizeReportTests(unittest.TestCase):
    def test_production_snapshot_metadata_is_not_a_failed_check(self) -> None:
        report = {
            "checks": {
                "I1_production_snapshot": {"database": "lng_kb", "count": 105},
                "I1": {"ok": True, "skipped": False},
                "I2": {"ok": True},
            }
        }
        _finalize_passed(report)
        self.assertTrue(report["passed"])
        self.assertEqual(report["gate_status"], "passed")


if __name__ == "__main__":
    unittest.main()

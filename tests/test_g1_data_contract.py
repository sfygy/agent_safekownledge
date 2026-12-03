"""G1.0 placeholder data locator reconciliation counts."""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

from scripts.confirm_g1_data_contract import validate_contract


class G1DataContractPlaceholderTests(unittest.TestCase):
    def test_placeholder_mapping_buckets(self) -> None:
        report, exit_code = validate_contract(
            leaves_path=ROOT / "artifacts" / "phase2" / "leaves.jsonl",
            manifest_path=ROOT / "artifacts" / "phase2" / "leaf_manifest.json",
            questions_path=ROOT / "处理文件" / "泄漏细则测试用例.jsonl",
        )
        self.assertEqual(report["question_count"], 76)
        self.assertEqual(report["ground_truth_mapping_ok"], 38)
        self.assertEqual(report["ground_truth_unmapped_empty"], 15)
        self.assertEqual(report["ground_truth_unmapped_locator"], 23)
        self.assertEqual(exit_code, 1)
        self.assertEqual(report["leaves_role"], "baseline_reference")
        self.assertTrue(report["inputs_are_example_placeholder"])
        self.assertFalse(report["counts_for_official_accuracy"])
        self.assertIn("correct_leaf_ids", report["eval_columns"])


if __name__ == "__main__":
    unittest.main()

from unittest.mock import patch


class G1FormalExitTests(unittest.TestCase):
    def test_formal_batch_exit_zero_with_unmapped(self) -> None:
        with patch(
            "scripts.confirm_g1_data_contract._is_example_placeholder",
            return_value=False,
        ):
            _report, exit_code = validate_contract(
                leaves_path=ROOT / "artifacts/phase2/leaves.jsonl",
                manifest_path=ROOT / "artifacts/phase2/leaf_manifest.json",
                questions_path=ROOT / "处理文件/泄漏细则测试用例.jsonl",
            )
        self.assertEqual(exit_code, 0)


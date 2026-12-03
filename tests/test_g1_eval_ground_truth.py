from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

from scripts.g1_eval_ground_truth import (
    classify_question_mapping,
    contract_exit_code,
    ground_truth_tokens,
)


class GroundTruthTokenTests(unittest.TestCase):
    def test_merges_leaf_ids_and_locators_with_separators(self) -> None:
        record = {
            "correct_leaf_ids": "kb-safety-2026-954315ad1c79;kb-safety-2026-6a64448cd391",
            "correct_locators": "第三条（二）,第三条（三）",
        }
        tokens = ground_truth_tokens(record)
        self.assertEqual(
            tokens,
            [
                "kb-safety-2026-954315ad1c79",
                "kb-safety-2026-6a64448cd391",
                "第三条（二）",
                "第三条（三）",
            ],
        )

    def test_leaf_ids_only_without_legacy(self) -> None:
        record = {
            "correct_leaf_ids": "kb-safety-2026-c6bfc482a961",
            "expected_citations": ["第十九条"],
        }
        self.assertEqual(ground_truth_tokens(record), ["kb-safety-2026-c6bfc482a961"])

    def test_legacy_only_when_keys_absent(self) -> None:
        record = {"expected_citations": "第十五条"}
        self.assertEqual(ground_truth_tokens(record), ["第十五条"])


class ClassifyMappingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        smoke = ROOT / "artifacts" / "gate1_eval_smoke" / "smoke_leaves.jsonl"
        if not smoke.is_file():
            cls.leaf_by_id = {}
            cls.locator_to_id = {}
            return
        import json

        leaves = [json.loads(line) for line in smoke.read_text(encoding="utf-8").splitlines() if line.strip()]
        cls.leaf_by_id = {str(leaf["leaf_id"]): leaf for leaf in leaves}
        cls.locator_to_id = {str(leaf["locator"]): str(leaf["leaf_id"]) for leaf in leaves}

    def test_maps_correct_leaf_ids(self) -> None:
        if not self.leaf_by_id:
            self.skipTest("smoke leaves missing")
        record = {
            "doc_name": "国家管网集团站场设备设施泄漏管理细则",
            "correct_leaf_ids": "kb-safety-2026-c6bfc482a961",
        }
        status, ids, failures = classify_question_mapping(
            record,
            leaf_by_id=self.leaf_by_id,
            locator_to_id=self.locator_to_id,
        )
        self.assertEqual(status, "ok")
        self.assertEqual(ids, ["kb-safety-2026-c6bfc482a961"])
        self.assertEqual(failures, [])

    def test_not_current_discards_whole_question(self) -> None:
        if not self.leaf_by_id:
            self.skipTest("smoke leaves missing")
        leaf_id = "kb-safety-2026-c6bfc482a961"
        leaf_by_id = dict(self.leaf_by_id)
        leaf_by_id[leaf_id] = {**leaf_by_id[leaf_id], "valid": "废止"}
        record = {
            "doc_name": "国家管网集团站场设备设施泄漏管理细则",
            "correct_leaf_ids": leaf_id,
        }
        status, ids, failures = classify_question_mapping(
            record,
            leaf_by_id=leaf_by_id,
            locator_to_id=self.locator_to_id,
        )
        self.assertEqual(status, "not_current")
        self.assertEqual(ids, [])
        self.assertEqual(failures, [leaf_id])


class ContractExitTests(unittest.TestCase):
    def test_formal_batch_zero_with_unmapped(self) -> None:
        code = contract_exit_code(
            is_example_placeholder=False,
            unmapped_empty=["q1"],
            unmapped_locator=[{"question_id": "q2"}],
            not_current=[],
        )
        self.assertEqual(code, 0)

    def test_example_placeholder_exits_one(self) -> None:
        code = contract_exit_code(
            is_example_placeholder=True,
            unmapped_empty=[],
            unmapped_locator=[{}],
            not_current=[],
        )
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
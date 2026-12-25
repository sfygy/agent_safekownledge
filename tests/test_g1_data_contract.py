"""G1.0 placeholder data locator reconciliation counts."""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import Workbook

ROOT = Path(__file__).resolve().parents[1]

from scripts.confirm_g1_data_contract import DEFAULT_QUESTIONS, _read_questions, validate_contract

# LNG-121: 数据文件被 .gitignore 排除，不随仓库分发；缺失时跳过而非 FileNotFoundError。
QUESTIONS_DATA_SKIP_REASON = (
    "数据文件被 .gitignore 排除（处理文件lng_kb/泄漏细则测试用例.jsonl 不随仓库分发）；"
    "恢复配方见 docs/modules/部署/TASK.md 第 16 行"
)


class G1DataContractPlaceholderTests(unittest.TestCase):
    @unittest.skipUnless(DEFAULT_QUESTIONS.is_file(), QUESTIONS_DATA_SKIP_REASON)
    def test_placeholder_mapping_buckets(self) -> None:
        report, exit_code = validate_contract(
            leaves_path=ROOT / "artifacts" / "phase2" / "leaves.jsonl",
            manifest_path=ROOT / "artifacts" / "phase2" / "leaf_manifest.json",
            questions_path=DEFAULT_QUESTIONS,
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

from unittest.mock import patch


class G1FormalExitTests(unittest.TestCase):
    @unittest.skipUnless(DEFAULT_QUESTIONS.is_file(), QUESTIONS_DATA_SKIP_REASON)
    def test_formal_batch_exit_zero_with_unmapped(self) -> None:
        with patch(
            "scripts.confirm_g1_data_contract._is_example_placeholder",
            return_value=False,
        ):
            _report, exit_code = validate_contract(
                leaves_path=ROOT / "artifacts/phase2/leaves.jsonl",
                manifest_path=ROOT / "artifacts/phase2/leaf_manifest.json",
                questions_path=DEFAULT_QUESTIONS,
            )
        self.assertEqual(exit_code, 0)


class G1QuestionsExcelTests(unittest.TestCase):
    def test_excel_questions_are_normalized(self) -> None:
        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "questions.xlsx"
            workbook = Workbook()
            sheet = workbook.active
            sheet.append(
                [
                    "question_id",
                    "question",
                    "correct_leaf_ids",
                    "doc_name",
                    "question_type",
                    "notes",
                ]
            )
            sheet.append(["Q-001", "适用范围是什么？", "leaf-1;leaf-2", "doc", "事实", ""])
            workbook.save(path)
            workbook.close()

            records = _read_questions(path)

        self.assertEqual(records[0]["case_id"], "Q-001")
        self.assertEqual(records[0]["correct_leaf_ids"], "leaf-1;leaf-2")
        self.assertEqual(records[0]["note"], "")

    def test_excel_questions_require_answer_column(self) -> None:
        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "questions.xlsx"
            workbook = Workbook()
            sheet = workbook.active
            sheet.append(["question_id", "question"])
            sheet.append(["Q-001", "适用范围是什么？"])
            workbook.save(path)
            workbook.close()

            with self.assertRaises(SystemExit):
                _read_questions(path)


class GroundTruthTokenTests(unittest.TestCase):
    def test_legacy_citations_ignored_when_modern_columns_present(self) -> None:
        from scripts.g1_eval_ground_truth import ground_truth_tokens as _ground_truth_tokens

        record = {
            "correct_locators": "第十五条",
            "expected_citations": ["第十九条"],
        }
        self.assertEqual(_ground_truth_tokens(record), ["第十五条"])

    def test_legacy_citations_used_when_only_old_format(self) -> None:
        from scripts.g1_eval_ground_truth import ground_truth_tokens as _ground_truth_tokens

        record = {"expected_citations": ["第十五条", "第十六条"]}
        self.assertEqual(_ground_truth_tokens(record), ["第十五条", "第十六条"])


if __name__ == "__main__":
    unittest.main()


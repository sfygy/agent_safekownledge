from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]

from scripts.run_retrieval_eval_mvp import (
    _read_questions_any,
    citation_leaf_ids,
    compute_metrics,
    run_eval,
)


class RetrievalEvalMvpTests(unittest.TestCase):
    def test_citation_leaf_ids_dedupes_and_caps(self) -> None:
        citations = [
            {"leaf_id": "a"},
            {"leaf_id": "a"},
            {"leaf_id": "b"},
            {},
            {"leaf_id": "c"},
        ]
        self.assertEqual(citation_leaf_ids(citations), ["a", "b", "c"])

    def test_compute_metrics_empty(self) -> None:
        metrics = compute_metrics([])
        self.assertEqual(metrics["question_accuracy"], "N/A")
        self.assertEqual(metrics["retrieval_accuracy"], "N/A")

    def test_compute_metrics_hits(self) -> None:
        rows = [
            {
                "question_hit": 1,
                "returned_count": 2,
                "hit_leaf_ids": ["x"],
                "correct_leaf_ids": ["x", "y"],
            },
            {
                "question_hit": 0,
                "returned_count": 1,
                "hit_leaf_ids": [],
                "correct_leaf_ids": ["z"],
            },
        ]
        metrics = compute_metrics(rows)
        self.assertAlmostEqual(metrics["question_accuracy"], 0.5)
        self.assertAlmostEqual(metrics["retrieval_accuracy"], 1 / 3)

    def test_run_eval_dry_run_smoke_questions(self) -> None:
        smoke = ROOT / "artifacts" / "gate1_eval_smoke" / "smoke_leaves.jsonl"
        if not smoke.is_file():
            self.skipTest("smoke fixtures missing")
        leaves = [json.loads(line) for line in smoke.read_text(encoding="utf-8").splitlines() if line.strip()]
        questions = [
            json.loads(line)
            for line in (
                ROOT / "artifacts" / "gate1_eval_smoke" / "smoke_questions.jsonl"
            ).read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        for row in questions:
            row["question_id"] = row.pop("case_id")
        summary, details = run_eval(
            leaves=leaves,
            questions=questions,
            dataset_id="gate1_smoke_test",
            kingbase_db="lng_kb_eval",
            milvus_collection="clause_chunks_eval",
            overlap_warning=None,
            dry_run=True,
        )
        self.assertEqual(summary["valid_questions"], 2)
        self.assertTrue(all(row.get("eval_status") == "valid" for row in details))

    def test_cli_requires_eval_env(self) -> None:
        with patch.dict(os.environ, {"OPENGAUSS_DB": "lng_kb", "MILVUS_COLLECTION": "clause_chunks"}, clear=True):
            with self.assertRaises(SystemExit):
                from scripts.run_retrieval_eval_mvp import main

                with patch(
                    "sys.argv",
                    [
                        "run_retrieval_eval_mvp.py",
                        "--jsonl",
                        "artifacts/gate1_eval_smoke/smoke_leaves.jsonl",
                        "--manifest",
                        "artifacts/gate1_eval_smoke/smoke_manifest.json",
                        "--questions",
                        "artifacts/gate1_eval_smoke/smoke_questions.jsonl",
                        "--dataset-id",
                        "gate1_smoke_v1",
                        "--dry-run",
                    ],
                ):
                    main()

    def test_excel_questions_reject_duplicate_ids(self) -> None:
        from openpyxl import Workbook

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "questions.xlsx"
            workbook = Workbook()
            sheet = workbook.active
            sheet.append(["question_id", "question", "correct_leaf_ids"])
            sheet.append(["Q-001", "问题一", "leaf-1"])
            sheet.append(["Q-001", "问题二", "leaf-2"])
            workbook.save(path)
            workbook.close()

            with self.assertRaises(SystemExit):
                _read_questions_any(path)


if __name__ == "__main__":
    unittest.main()

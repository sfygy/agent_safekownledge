from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.config import load_settings
from app.l2.planner import PlannerUnavailable
from app.l2.validator import build_rule_fallback_plan
from app.question_pipeline import understand_question
from scripts.confirm_g1_data_contract import _read_leaves
from scripts.l2_eval import audit_citations
from scripts.run_retrieval_eval_mvp import _read_questions_any, run_comparison


class GateFEvaluationTest(unittest.TestCase):
    def setUp(self) -> None:
        fixtures = Path(__file__).resolve().parents[1] / "artifacts" / "gate1_eval_smoke"
        self.leaves = _read_leaves(fixtures / "smoke_leaves.jsonl")
        self.question = _read_questions_any(fixtures / "smoke_questions.jsonl")[0]
        leaf = next(row for row in self.leaves if row["locator"] == "第三条（二）")
        self.leaf_id = str(leaf["leaf_id"])
        self.keyword_hit = {**leaf, "path": "keyword", "score": 10.0}
        self.enterContext(patch("app.retrieval.search_keywords", return_value=[self.keyword_hit]))
        self.vector_search = self.enterContext(patch("app.retrieval.search_vectors", return_value=[]))
        self.fetch = self.enterContext(patch("app.retrieval.fetch_leaves", return_value={self.leaf_id: leaf}))
        self.out_dir = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def compare(self) -> dict:
        return run_comparison(
            self.out_dir,
            {},
            leaves=self.leaves,
            questions=[self.question],
            dataset_id="gate_l2_f_test",
            kingbase_db="lng_kb_eval",
            milvus_collection="clause_chunks_eval",
            overlap_warning=None,
            dry_run=False,
        )

    def test_comparison_records_rejected_proposal_and_executed_supplement(self) -> None:
        question = str(self.question["question"])
        proposal = build_rule_fallback_plan(understand_question(question), goal=question).wire()
        proposal["plan_source"] = "llm"
        del proposal["fallback_reason"]
        next(step for step in proposal["steps"] if step["action"] == "search_vectors")["path"] = "external"
        self.vector_search.side_effect = [[], RuntimeError("initial vector call failed"), []]

        with patch("app.l2.planner.L2Planner._complete", return_value=proposal) as planner:
            comparison = self.compare()

        self.assertTrue(comparison["passed"])
        expected_calls = 2 * max(1, load_settings().planner_attempts)
        self.assertEqual(planner.call_count, expected_calls)
        self.assertEqual(comparison["l1"]["question_accuracy"], comparison["l2"]["question_accuracy"])
        self.assertEqual(comparison["l2"]["plan_valid_rate"], 1.0)
        self.assertEqual(comparison["l2"]["required_path_recall"], 1.0)
        self.assertEqual(comparison["l2"]["unauthorized_path_rate"], 0.0)
        self.assertEqual(comparison["l2"]["execution_success_rate"], 1.0)
        self.assertEqual(comparison["l2"]["replan_rate"], 1.0)
        with (self.out_dir / "l2" / "details.csv").open(encoding="utf-8", newline="") as stream:
            row = next(csv.DictReader(stream))
        plan = json.loads(row["plan_evaluation"])
        self.assertIn("path_not_allowed", plan["planner_validation_codes"])
        self.assertEqual(plan["replan_attempts"], 1)
        self.assertEqual(plan["replan_count"], 1)
        self.assertEqual([item["source"] for item in plan["plans"]], ["rule_fallback", "rule_fallback"])
        self.assertEqual(json.loads(row["citation_audit"])["verified"], 1)

    def test_l1_executor_fallback_does_not_count_as_l2_execution(self) -> None:
        with (
            patch("app.l2.planner.L2Planner._complete", side_effect=PlannerUnavailable),
            patch("scripts.l2_eval.PlanExecutor.run_task", side_effect=RuntimeError("executor failed")),
        ):
            comparison = self.compare()

        self.assertFalse(comparison["passed"])
        self.assertTrue(comparison["checks"]["question_accuracy_at_least_l1"])
        self.assertEqual(comparison["l2"]["plan_valid_rate"], 1.0)
        self.assertEqual(comparison["l2"]["required_path_recall"], 0.0)
        self.assertEqual(comparison["l2"]["execution_success_rate"], 0.0)
        self.assertFalse(comparison["checks"]["searched_both_stores"])

    def test_citation_audit_requires_a_current_leaf_and_exact_text(self) -> None:
        audit = audit_citations([
            {"leaf_id": self.leaf_id, "quote": self.keyword_hit["text"]},
            {"leaf_id": self.leaf_id, "quote": "changed text"},
            {"leaf_id": "missing", "quote": "missing leaf"},
            {"quote": "missing leaf id"},
        ])

        self.assertEqual(audit["total"], 4)
        self.assertEqual(audit["verified"], 1)
        self.assertEqual([row["reason"] for row in audit["failures"]], [
            "quote_mismatch", "leaf_missing_or_not_current", "missing_leaf_id",
        ])
        self.fetch.assert_called_once_with([self.leaf_id, "missing"])

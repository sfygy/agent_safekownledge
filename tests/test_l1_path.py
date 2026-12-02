"""Task path generation for L1."""

from __future__ import annotations

import unittest

from app.l1.path import build_task_path, task_path_payload
from app.l1.progress import (
    ParallelProgress,
    apply_step_state,
    percent_for_path,
    progress_payload,
    retrieve_branch_done,
    retrieve_step_state,
)
from app.question_pipeline import Demand, PathDecision, QuestionPlan


def _demand(text: str) -> Demand:
    return Demand(
        text=text,
        question_type="条款规定类",
        paths=PathDecision(path1=False, path2=True, path3=True, path3_mode="required"),
    )


class L1PathTest(unittest.TestCase):
    def test_single_knowledge_path(self) -> None:
        plan = QuestionPlan("knowledge", (_demand("什么是逸散性泄漏？"),))
        path = build_task_path(plan)
        self.assertFalse(path.compound)
        ids = [step.id for step in path.steps]
        self.assertEqual(ids, ["understand", "retrieve", "evidence", "answer"])
        retrieve = path.steps[1]
        self.assertEqual(retrieve.parallel_group, "retrieve")
        payload = task_path_payload(path)
        self.assertEqual(payload["schema"], "lng.local.task_path/v0")
        self.assertEqual(payload["steps"][0]["state"], "done")

    def test_compound_path_matches_demands(self) -> None:
        plan = QuestionPlan(
            "knowledge",
            (
                _demand("LNG储罐巡检周期是多久？"),
                _demand("谁负责审批？"),
            ),
        )
        path = build_task_path(plan)
        self.assertTrue(path.compound)
        sub_steps = [step for step in path.steps if step.id.startswith("sub_retrieve:")]
        self.assertEqual(len(sub_steps), 2)
        self.assertEqual([step.id for step in sub_steps], ["sub_retrieve:0", "sub_retrieve:1"])

    def test_clarify_and_scope_paths(self) -> None:
        clarify = build_task_path(QuestionPlan("clarify"))
        self.assertEqual([step.id for step in clarify.steps], ["understand", "clarify"])
        emergency = build_task_path(QuestionPlan("emergency"))
        self.assertEqual(emergency.route, "emergency")
        self.assertEqual(emergency.steps[-1].id, "scope")

    def test_percent_grows_with_completed_steps(self) -> None:
        plan = QuestionPlan("knowledge", (_demand("测试"),))
        path = build_task_path(plan)
        self.assertEqual(percent_for_path(path), 25)
        path = apply_step_state(path, "retrieve", "done")
        self.assertEqual(percent_for_path(path), 50)

    def test_parallel_retrieve_internal_state(self) -> None:
        parallel = ParallelProgress("retrieve", {})
        parallel = retrieve_branch_done(parallel, "keyword", "running")
        self.assertEqual(retrieve_step_state(parallel), "running")
        one_done = retrieve_branch_done(parallel, "keyword", "done")
        self.assertEqual(retrieve_step_state(one_done), "running")
        parallel = retrieve_branch_done(one_done, "vector", "done")
        self.assertEqual(retrieve_step_state(parallel), "done")
        vector_failed = retrieve_branch_done(one_done, "vector", "failed")
        self.assertEqual(retrieve_step_state(vector_failed), "done")
        payload = progress_payload(
            link="retrieve",
            milestone="检索",
            percent=40,
            step_id="retrieve",
            state="running",
            parallel=parallel,
        )
        self.assertEqual(payload["parallel"]["branches"]["vector"], "done")


if __name__ == "__main__":
    unittest.main()
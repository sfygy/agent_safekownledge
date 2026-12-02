"""Regression tests for Grok review fixes."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from app.l1.progress import ParallelProgress, retrieve_branch_done, retrieve_step_state
from app.l1.reporter import PublishingL1Reporter
from app.query import answer_question


class L1RegressionTest(unittest.TestCase):
    def test_retrieve_done_requires_both_branches(self) -> None:
        parallel = ParallelProgress("retrieve", {})
        parallel = retrieve_branch_done(parallel, "keyword", "done")
        self.assertEqual(retrieve_step_state(parallel), "running")

    def test_keyword_failed_blocks_retrieve_done(self) -> None:
        parallel = ParallelProgress("retrieve", {})
        parallel = retrieve_branch_done(parallel, "keyword", "failed")
        parallel = retrieve_branch_done(parallel, "vector", "done")
        self.assertEqual(retrieve_step_state(parallel), "running")

    def test_vector_failed_still_allows_retrieve_done(self) -> None:
        parallel = ParallelProgress("retrieve", {})
        parallel = retrieve_branch_done(parallel, "keyword", "done")
        parallel = retrieve_branch_done(parallel, "vector", "failed")
        self.assertEqual(retrieve_step_state(parallel), "done")

    def test_keyword_failed_milestone_preserved_when_vector_finishes(self) -> None:
        published: list[dict] = []
        reporter = PublishingL1Reporter(published.append)
        from app.question_pipeline import understand_question

        reporter.bind_plan(understand_question("测试"))
        reporter.on_parallel("keyword", "failed")
        reporter.on_parallel("vector", "done")
        last = published[-1]
        self.assertEqual(last.get("progress", {}).get("milestone"), "关键词检索失败")
        self.assertEqual(last.get("state"), "running")

    def test_progress_percent_never_regresses(self) -> None:
        published: list[dict] = []
        reporter = PublishingL1Reporter(published.append)
        from app.question_pipeline import understand_question

        reporter.bind_plan(understand_question("什么是逸散性泄漏？"))
        reporter.on_parallel("keyword", "running")
        first = published[-1]["progress"]["percent"]
        reporter.on_parallel("keyword", "done")
        second = published[-1]["progress"]["percent"]
        reporter.on_parallel("vector", "done")
        third = published[-1]["progress"]["percent"]
        self.assertLessEqual(first, second)
        self.assertLessEqual(second, third)

    def test_failed_with_conclude_skips_answer_step(self) -> None:
        events: list[tuple[str, str]] = []

        class Recorder:
            def bind_plan(self, plan: object) -> None:
                return

            def on_step_start(self, step_id: str, milestone: str) -> None:
                events.append(("start", step_id))

            def on_step_end(self, step_id: str, milestone: str) -> None:
                events.append(("end", step_id))

            def on_parallel(self, branch: str, state: str) -> None:
                return

        def keyword_search(query: str, *, limit: int) -> list[dict]:
            raise RuntimeError("down")

        def vector_search(query: str, *, limit: int) -> list[dict]:
            return []

        def conclude(_messages: list[dict[str, str]]) -> str:
            return "不应出现"

        answer_question(
            "什么是逸散性泄漏？",
            keyword_search=keyword_search,
            vector_search=vector_search,
            conclude=conclude,
            l1=Recorder(),
        )
        self.assertNotIn(("start", "answer"), events)
        self.assertNotIn(("end", "answer"), events)

    def test_keyword_error_does_not_complete_evidence(self) -> None:
        published: list[dict] = []
        reporter = PublishingL1Reporter(published.append)

        def keyword_search(query: str, *, limit: int) -> list[dict]:
            raise RuntimeError("down")

        def vector_search(query: str, *, limit: int) -> list[dict]:
            return []

        answer_question(
            "什么是逸散性泄漏？",
            keyword_search=keyword_search,
            vector_search=vector_search,
            conclude=None,
            l1=reporter,
        )
        evidence_done = any(
            item.get("step_id") == "evidence" and item.get("state") == "done"
            for item in published
            if item.get("schema") == "lng.local.task_progress/v0"
        )
        self.assertFalse(evidence_done)
        self.assertTrue(
            any(
                item.get("parallel", {}).get("branches", {}).get("keyword") == "failed"
                for item in published
                if item.get("schema") == "lng.local.task_progress/v0"
            )
        )

    def test_not_found_still_closes_answer_step(self) -> None:
        events: list[tuple[str, str]] = []

        class Recorder:
            def bind_plan(self, plan: object) -> None:
                return

            def on_step_start(self, step_id: str, milestone: str) -> None:
                events.append(("start", step_id))

            def on_step_end(self, step_id: str, milestone: str) -> None:
                events.append(("end", step_id))

            def on_parallel(self, branch: str, state: str) -> None:
                return

        def empty_kw(query: str, *, limit: int) -> list[dict]:
            return []

        answer_question(
            "完全没有匹配条款的独特问题？",
            keyword_search=empty_kw,
            vector_search=empty_kw,
            conclude=None,
            l1=Recorder(),
        )
        self.assertIn(("start", "answer"), events)
        self.assertIn(("end", "answer"), events)

    def test_compound_does_not_emit_single_question_steps(self) -> None:
        published: list[dict] = []
        reporter = PublishingL1Reporter(published.append)

        def invoke(query: str, **kwargs: object) -> dict[str, object]:
            return {
                "status": "completed",
                "speech": "引用",
                "output": {
                    "answer_status": "answered",
                    "citations": [
                        {
                            "leaf_id": "leaf-1",
                            "quote": "内容",
                            "doc_name": "细则",
                            "locator": "第1条",
                        }
                    ],
                    "paths_used": ["keyword"],
                },
                "cards": [],
            }

        question = "储罐什么时候巡检、谁负责审批？"
        with patch("app.query._invoke_graph", side_effect=invoke):
            answer_question(question, conclude=None, l1=reporter)
        steps = [
            item.get("step_id")
            for item in published
            if item.get("schema") == "lng.local.task_progress/v0"
        ]
        self.assertNotIn("retrieve", steps)
        self.assertNotIn("evidence", steps)
        self.assertIn("sub_retrieve:0", steps)
        self.assertIn("sub_retrieve:1", steps)

    def test_compound_failure_skips_sub_done_and_merge(self) -> None:
        reporter = OrderReporter()
        calls = {"count": 0}

        def invoke(_query: str, **kwargs: object) -> dict[str, object]:
            calls["count"] += 1
            if calls["count"] == 1:
                return {"status": "failed", "speech": "", "output": {"error": "kingbase_unavailable"}, "cards": []}
            return {"status": "completed", "speech": "x", "output": {"answer_status": "answered", "citations": []}, "cards": []}

        question = "储罐什么时候巡检、谁负责审批？"
        with patch("app.query._invoke_graph", side_effect=invoke):
            result = answer_question(question, conclude=None, l1=reporter)
        self.assertEqual(result.get("status"), "failed")
        self.assertNotIn(("end", "sub_retrieve:0"), reporter.events)
        self.assertNotIn(("start", "merge"), reporter.events)


class OrderReporter:
    def __init__(self) -> None:
        self.events: list[tuple[str, str]] = []

    def bind_plan(self, plan: object) -> None:
        return

    def on_step_start(self, step_id: str, milestone: str) -> None:
        self.events.append(("start", step_id))

    def on_step_end(self, step_id: str, milestone: str) -> None:
        self.events.append(("end", step_id))

    def on_parallel(self, branch: str, state: str) -> None:
        self.events.append(("parallel", branch))


if __name__ == "__main__":
    unittest.main()
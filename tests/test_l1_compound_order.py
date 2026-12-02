"""Compound sub-questions run sequentially for L1 reporting."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from app.query import answer_question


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
        return


class L1CompoundOrderTest(unittest.TestCase):
    def test_sub_questions_run_one_after_another(self) -> None:
        seen: list[int] = []
        reporter = OrderReporter()

        def invoke(_query: str, **kwargs: object) -> dict[str, object]:
            step = len(seen)
            seen.append(step)
            return {
                "status": "completed",
                "speech": f"回答{step}",
                "output": {
                    "answer_status": "answered",
                    "citations": [
                        {
                            "leaf_id": f"leaf-{step}",
                            "quote": "引用",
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
            result = answer_question(question, conclude=None, l1=reporter)
        self.assertEqual(result.get("status"), "completed")
        self.assertEqual(seen, [0, 1])
        sub_events = [item for item in reporter.events if item[1].startswith("sub_retrieve:")]
        self.assertEqual(
            sub_events,
            [
                ("start", "sub_retrieve:0"),
                ("end", "sub_retrieve:0"),
                ("start", "sub_retrieve:1"),
                ("end", "sub_retrieve:1"),
            ],
        )


if __name__ == "__main__":
    unittest.main()
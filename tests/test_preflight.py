"""Local preflight reads a question before any search."""

from __future__ import annotations

import unittest

from app.a2a.adapter import adapt_worker
from app.agent_invoke import AgentInvokeRequest, invoke_agent
from app.query import preflight_query


def _request(question: str, object_ids: list[str] | None = None) -> AgentInvokeRequest:
    return AgentInvokeRequest.model_validate(
        {
            "task_id": "brain-task-001",
            "request_id": "request-001",
            "trace_id": "trace-001",
            "actor": {"user_id": "user-001"},
            "step_input": {
                "mode": "answer",
                "question": question,
                "entities": {"work_type": [], "object_ids": object_ids or []},
                "ontology_pack": {"posts": [], "equipment": [], "leaf_ids": []},
            },
        }
    )


class PreflightTest(unittest.TestCase):
    def test_emergency_and_realtime_outrank_the_other_flags(self) -> None:
        self.assertEqual(preflight_query("这边漏了").route, "emergency")
        self.assertEqual(preflight_query("现在液位多少吨").route, "realtime_query")

    def test_vague_equipment_waits_for_an_object_id(self) -> None:
        vague = preflight_query("那台泵检修要注意什么？")
        self.assertEqual(vague.route, "clarify")
        named = preflight_query("那台泵检修要注意什么？", ["pump-01"])
        self.assertEqual(named.route, "knowledge")

    def test_compound_negative_and_false_premise_are_flags(self) -> None:
        compound = preflight_query("密封点台账要记什么、什么时候更新、谁负责建？")
        self.assertEqual(compound.route, "knowledge")
        self.assertEqual(len(compound.sub_questions), 3)
        negative = preflight_query("什么情况下不能动火？")
        self.assertTrue(negative.negative)
        self.assertEqual(negative.topic, "动火")
        exemption = preflight_query("什么情况下可以不加密巡检？")
        self.assertEqual(exemption.topic, "加密巡检")
        premise = preflight_query("密封点台账是不是每年更新一次？")
        self.assertTrue(premise.false_premise)
        self.assertIn("每年", premise.premise_tokens)
        self.assertIn("一次", premise.premise_tokens)

    def test_worker_and_a2a_forward_object_ids(self) -> None:
        seen: dict[str, object] = {}

        def answer(question: str, **kwargs: object) -> dict[str, object]:
            seen["question"] = question
            seen["object_ids"] = kwargs.get("object_ids")
            return {
                "status": "completed",
                "speech": "按原文回答。",
                "output": {"answer_status": "answered", "citations": []},
                "cards": [],
            }

        invoke_agent(_request("泄漏后怎么处置", ["eq-1"]), answer=answer)
        self.assertEqual(seen["object_ids"], ["eq-1"])

        payload = {
            "schema": "lng.station.worker.input/v1",
            "trace_id": "trace-001",
            "actor": {"user_id": "user-001"},
            "contract": {"intent": "knowledge_qa"},
            "step_input": {
                "mode": "answer",
                "question": "泄漏后怎么处置",
                "entities": {"object_ids": ["eq-2"]},
            },
        }
        adapt_worker(payload, answer=answer)
        self.assertEqual(seen["question"], "泄漏后怎么处置")
        self.assertEqual(seen["object_ids"], ["eq-2"])


if __name__ == "__main__":
    unittest.main()

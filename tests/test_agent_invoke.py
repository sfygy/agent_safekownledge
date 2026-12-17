"""The brain-facing invoke contract does not run a main graph."""

from __future__ import annotations

import unittest

from pydantic import ValidationError

from app.agent_invoke import AgentInvokeRequest, invoke_agent
from app.main import app


def _request(**step: object) -> AgentInvokeRequest:
    payload = {
        "task_id": "brain-task-001",
        "request_id": "request-001",
        "trace_id": "trace-001",
        "actor": {"user_id": "user-001"},
        "step_input": {
            "mode": "answer",
            "question": "法兰、快开盲板打开后应做哪些处理？",
            "question_type": "流程步骤类",
            "entities": {"work_type": [], "object_ids": []},
            "ontology_pack": {"posts": [], "equipment": [], "leaf_ids": []},
            "prior_turn": None,
        },
    }
    payload["step_input"].update(step)
    return AgentInvokeRequest.model_validate(payload)


class AgentInvokeTest(unittest.TestCase):
    def test_routes_leave_the_worker_contract(self) -> None:
        paths = {getattr(route, "path", "") for route in app.routes}
        self.assertIn("/v1/agent/safety_experience_kb/invoke", paths)
        self.assertNotIn("/v1/brain/tasks", paths)

    def test_prior_turn_is_forwarded_with_the_current_question(self) -> None:
        seen: dict[str, object] = {}

        def answer(question: str, **kwargs: object) -> dict[str, object]:
            seen["question"] = question
            seen["prior_turn"] = kwargs.get("prior_turn")
            return {
                "status": "completed",
                "speech": "按原文回答。",
                "output": {"answer_status": "answered", "citations": [], "suggest_intent": None},
                "cards": [],
            }

        prior = {"question": "储罐安全阀校验周期是多久？", "user_texts": ["储罐安全阀校验周期是多久？"]}
        result = invoke_agent(_request(question="LNG 储罐", prior_turn=prior), answer=answer)
        self.assertEqual(seen["question"], "LNG 储罐")
        self.assertEqual(seen["prior_turn"], prior)
        self.assertEqual(result["status"], "completed")

    def test_answer_echoes_task_metadata(self) -> None:
        seen: dict[str, object] = {}

        def answer(question: str, **kwargs: object) -> dict[str, object]:
            seen["question"] = question
            seen["ontology_pack"] = kwargs.get("ontology_pack")
            return {
                "status": "completed",
                "speech": "按原文回答。",
                "output": {
                    "answer_status": "answered",
                    "question_type": "数值参数类",
                    "paths_used": ["keyword"],
                    "citations": [],
                    "conflicts": [],
                    "suggest_intent": None,
                },
                "cards": [],
            }

        result = invoke_agent(_request(), answer=answer)
        self.assertEqual(seen["question"], "法兰、快开盲板打开后应做哪些处理？")
        self.assertEqual(result["task_id"], "brain-task-001")
        self.assertEqual(result["request_id"], "request-001")
        self.assertEqual(result["trace_id"], "trace-001")
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["output"]["answer_status"], "answered")
        self.assertEqual(result["progress"], {})
        self.assertEqual(result["cards"], [])
        self.assertEqual(result["remote"], {})

    def test_slice_forwards_the_ontology_pack(self) -> None:
        seen: dict[str, object] = {}

        def answer(question: str, **kwargs: object) -> dict[str, object]:
            seen["question"] = question
            seen["ontology_pack"] = kwargs.get("ontology_pack")
            return {
                "status": "completed",
                "speech": "按切片回答。",
                "output": {"answer_status": "not_found", "citations": [], "suggest_intent": None},
                "cards": [],
            }

        request = _request(
            mode="slice",
            question="什么是逸散性泄漏？",
            question_type="概念原理类",
            ontology_pack={"posts": [{"name": "运行岗"}], "equipment": [], "leaf_ids": ["leaf-1"]},
        )
        result = invoke_agent(request, answer=answer)
        self.assertEqual(seen["question"], "什么是逸散性泄漏？")
        self.assertEqual(seen["ontology_pack"]["leaf_ids"], ["leaf-1"])
        self.assertEqual(seen["ontology_pack"]["posts"], [{"name": "运行岗"}])
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["output"]["answer_status"], "not_found")

    def test_out_of_scope_stays_inside_this_agent(self) -> None:
        def answer(_question: str, **_kwargs: object) -> dict[str, object]:
            return {
                "status": "completed",
                "speech": "这个问题交给应急处置。",
                "output": {"answer_status": "out_of_scope", "suggest_intent": "emergency", "citations": []},
                "cards": [],
            }

        result = invoke_agent(_request(question="这边漏了！"), answer=answer)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["output"]["suggest_intent"], "emergency")
        self.assertNotIn("delegate", result)

    def test_store_failure_keeps_a_stable_error_code(self) -> None:
        def answer(_question: str, **_kwargs: object) -> dict[str, object]:
            return {
                "status": "failed",
                "speech": "知识库暂时不可用。",
                "output": {"error": "kingbase_unavailable"},
                "cards": [],
            }

        result = invoke_agent(_request(), answer=answer)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["output"]["error"], "kingbase_unavailable")
        self.assertEqual(result["task_id"], "brain-task-001")

    def test_request_requires_the_worker_envelope(self) -> None:
        with self.assertRaises(ValidationError):
            AgentInvokeRequest.model_validate(
                {
                    "task_id": "brain-task-001",
                    "request_id": "request-001",
                    "trace_id": "trace-001",
                    "actor": {"user_id": "user-001"},
                    "step_input": {"mode": "tick", "question": "泄漏风险等级分为几级？分别叫什么？"},
                }
            )
        with self.assertRaises(ValidationError):
            _request(question="")


if __name__ == "__main__":
    unittest.main()

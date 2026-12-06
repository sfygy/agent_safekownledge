"""Gate L2-C Planner scenarios."""

from __future__ import annotations

import json
import unittest
from types import SimpleNamespace

from app.l2.models import TASK_PLAN_SCHEMA
from app.l2.planner import L2Planner
from app.l2.prompts import PLANNER_PROMPT_VERSION
from app.question_pipeline import understand_question
from app.query import preflight_query


def _settings(**overrides: object) -> SimpleNamespace:
    values: dict[str, object] = {
        "l2_planner_enabled": True,
        "planner_provider": "mock",
        "planner_model": "planner-test",
        "planner_timeout_seconds": 7,
        "planner_attempts": 1,
        "l2_max_steps_per_demand": 8,
        "l2_max_steps_per_task": 16,
        "l2_replan_budget": 1,
        "l2_retrieve_parallelism": 2,
        "l2_redaction_strategy": "allowlisted_fields",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _plan_for(question_plan) -> dict:
    return {
        "schema": "lng.local.task_plan/v1",
        "plan_id": "planner-01",
        "plan_source": "llm",
        "route": "knowledge",
        "goal": "说明 LNG 的概念",
        "question_type": question_plan.demands[0].question_type,
        "steps": [
            {
                "step_id": "relation",
                "demand_index": 0,
                "step_type": "knowledge",
                "action": "search_keywords",
                "path": "relation",
                "query": "LNG是什么",
            },
            {
                "step_id": "vector",
                "demand_index": 0,
                "step_type": "knowledge",
                "action": "search_vectors",
                "path": "vector",
                "query": "LNG是什么",
                "evidence_mode": "required",
            },
            {
                "step_id": "merge",
                "demand_index": None,
                "step_type": "control",
                "action": "merge_evidence",
                "path": None,
                "depends_on": ["relation", "vector"],
            },
            {
                "step_id": "answer",
                "demand_index": None,
                "step_type": "control",
                "action": "generate_answer",
                "path": None,
                "depends_on": ["merge"],
            },
        ],
        "constraints": {
            "required_paths": ["relation", "vector"],
            "max_citations": 5,
            "replan_budget": 1,
        },
    }


class L2PlannerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.question = "LNG是什么"
        self.question_plan = understand_question(self.question)
        self.preflight = preflight_query(self.question)

    def test_normal_json_response_is_validated_and_keeps_constraints_in_prompt(self) -> None:
        raw_plan = _plan_for(self.question_plan)
        calls: list[tuple[list[dict[str, str]], int]] = []

        def complete(messages: list[dict[str, str]], *, timeout: int) -> str:
            calls.append((messages, timeout))
            return json.dumps(raw_plan, ensure_ascii=False)

        result = L2Planner(complete, settings=_settings()).plan(
            self.question,
            self.question_plan,
            self.preflight,
        )

        self.assertIsNotNone(result.plan)
        self.assertEqual(result.source, "llm")
        self.assertFalse(result.used_fallback)
        self.assertEqual(calls[0][1], 7)
        self.assertEqual(calls[0][0][0]["role"], "system")
        request = json.loads(calls[0][0][1]["content"])
        self.assertEqual(request["prompt_version"], PLANNER_PROMPT_VERSION)
        self.assertIn(TASK_PLAN_SCHEMA, calls[0][0][0]["content"])
        self.assertEqual(request["output_schema"]["properties"]["schema"]["default"], TASK_PLAN_SCHEMA)
        self.assertEqual(request["action_paths"]["search_vectors"], "vector")
        self.assertEqual(request["constraints"]["allowed_paths"], ["ontology", "relation", "vector"])
        self.assertEqual(request["demands"][0]["required_paths"], ["relation", "vector"])

    def test_invalid_json_returns_observable_rule_fallback(self) -> None:
        result = L2Planner(lambda _messages: "这不是 JSON", settings=_settings()).plan(
            self.question,
            self.question_plan,
            self.preflight,
        )

        self.assertTrue(result.used_fallback)
        self.assertEqual(result.fallback_reason, "planner_invalid_json")
        self.assertEqual(result.plan.plan_source.value, "rule_fallback")

    def test_provider_timeout_returns_observable_rule_fallback(self) -> None:
        def complete(_messages: list[dict[str, str]], *, timeout: int) -> str:
            raise TimeoutError("planner timeout")

        result = L2Planner(complete, settings=_settings()).plan(
            self.question,
            self.question_plan,
            self.preflight,
        )

        self.assertTrue(result.used_fallback)
        self.assertEqual(result.fallback_reason, "planner_unavailable")

    def test_unconfigured_provider_returns_observable_rule_fallback(self) -> None:
        result = L2Planner(settings=_settings(planner_provider="", planner_model="")).plan(
            self.question,
            self.question_plan,
            self.preflight,
        )

        self.assertTrue(result.used_fallback)
        self.assertEqual(result.fallback_reason, "planner_unavailable")

    def test_malformed_provider_envelope_does_not_escape_planner(self) -> None:
        result = L2Planner(lambda _messages: {"choices": []}, settings=_settings()).plan(
            self.question,
            self.question_plan,
            self.preflight,
        )

        self.assertTrue(result.used_fallback)
        self.assertEqual(result.fallback_reason, "planner_unavailable")

    def test_out_of_scope_route_bypasses_provider(self) -> None:
        question = "这边漏了，紧急停"
        question_plan = understand_question(question)
        preflight = preflight_query(question)
        calls: list[object] = []

        def complete(_messages: list[dict[str, str]]) -> str:
            calls.append(True)
            return "{}"

        result = L2Planner(complete, settings=_settings()).plan(
            question,
            question_plan,
            preflight,
        )

        self.assertEqual(result.source, "bypassed")
        self.assertEqual(result.fallback_reason, "route_bypass")
        self.assertIsNone(result.plan)
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()

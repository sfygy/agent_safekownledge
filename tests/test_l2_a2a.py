"""Gate L2-C plan publication and automatic continuation checks."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.a2a.machine import TaskMachine, TaskState
from app.l1.reporter import PublishingL1Reporter
from app.l2.models import (
    PlanConstraints,
    PlanSource,
    PlanStep,
    StepType,
    TaskPlan,
    task_plan_artifact_payload,
)
from app.l2.validator import build_rule_fallback_plan
from app.query import answer_question
from app.question_pipeline import understand_question


def _settings() -> SimpleNamespace:
    return SimpleNamespace(
        l2_planner_enabled=True,
        planner_provider="mock",
        planner_model="planner-test",
        planner_timeout_seconds=7,
        planner_attempts=1,
        l2_max_steps_per_demand=8,
        l2_max_steps_per_task=16,
        l2_replan_budget=1,
        l2_retrieve_parallelism=2,
        l2_redaction_strategy="allowlisted_fields",
    )


class _PlannerDouble:
    def __init__(self, plan) -> None:
        self.plan_value = plan
        self.calls: list[tuple[str, object, object]] = []

    def plan(self, query, question_plan, preflight, *, ontology_pack=None):
        self.calls.append((query, question_plan, preflight))
        return SimpleNamespace(plan=self.plan_value, source="rule_fallback")


class L2A2ATest(unittest.TestCase):
    def test_plan_artifact_keeps_task_working_until_terminal_result(self) -> None:
        question_plan = understand_question("LNG是什么")
        plan = build_rule_fallback_plan(question_plan, fallback_reason="test")
        machine = TaskMachine(ids=iter(["task-1", "ctx-1"]).__next__)
        machine.begin("message-1")
        machine.start("task-1")

        appended = machine.append_working("task-1", task_plan_artifact_payload(plan))

        self.assertEqual(appended.task.state, TaskState.WORKING)
        self.assertEqual(appended.task.artifacts[0]["status"], "task_path")
        self.assertEqual(appended.task.artifacts[0]["output"]["kind"], "task_plan")

        finished = machine.finish(
            "task-1",
            TaskState.COMPLETED,
            {
                "schema": "lng.station.worker.output/v1",
                "status": "completed",
                "output": {"answer_status": "answered", "citations": []},
                "progress": {"link": "answer", "milestone": "完成", "percent": 100},
                "speech": "",
                "options": [],
                "delegate_to": None,
            },
        )
        self.assertEqual(finished.task.state, TaskState.COMPLETED)

    def test_planner_exception_publishes_rule_fallback_before_execution(self) -> None:
        published: list[dict] = []

        def broken_planner(*_args, **_kwargs):
            raise TimeoutError("planner timeout")

        with patch(
            "app.query._invoke_graph",
            return_value={
                "status": "completed",
                "speech": "按原文回答。",
                "output": {"answer_status": "answered", "citations": []},
                "cards": [],
            },
        ):
            result = answer_question(
                "LNG是什么",
                l1=PublishingL1Reporter(published.append),
                l2_planner=broken_planner,
                l2_settings=_settings(),
            )

        self.assertEqual(result["status"], "completed")
        self.assertEqual(published[0]["output"]["kind"], "task_plan")
        self.assertEqual(published[0]["output"]["plan_source"], "rule_fallback")
        self.assertEqual(published[1]["schema"], "lng.local.task_path/v0")

    def test_invalid_injected_plan_keeps_specific_fallback_reason(self) -> None:
        published: list[dict] = []

        with patch(
            "app.query._invoke_graph",
            return_value={
                "status": "completed",
                "speech": "按原文回答。",
                "output": {"answer_status": "answered", "citations": []},
                "cards": [],
            },
        ):
            answer_question(
                "LNG是什么",
                l1=PublishingL1Reporter(published.append),
                l2_planner=lambda *_args: "{invalid",
                l2_settings=_settings(),
            )

        self.assertEqual(published[0]["output"]["fallback_reason"], "planner_invalid_json")

    def test_fallback_build_error_does_not_abort_l1_answer(self) -> None:
        published: list[dict] = []
        settings = _settings()
        settings.l2_max_steps_per_task = 0

        with patch(
            "app.query._invoke_graph",
            return_value={
                "status": "completed",
                "speech": "按原文回答。",
                "output": {"answer_status": "answered", "citations": []},
                "cards": [],
            },
        ):
            result = answer_question(
                "LNG是什么",
                l1=PublishingL1Reporter(published.append),
                l2_planner=lambda *_args: "{invalid",
                l2_settings=settings,
            )

        self.assertEqual(result["status"], "completed")
        self.assertEqual(published[0]["schema"], "lng.local.task_path/v0")

    def test_long_query_and_planner_failure_keep_l1_answer_running(self) -> None:
        published: list[dict] = []
        query = "LNG是什么" * 1200

        def broken_planner(*_args, **_kwargs):
            raise TimeoutError("planner timeout")

        with patch(
            "app.query._invoke_graph",
            return_value={
                "status": "completed",
                "speech": "按原文回答。",
                "output": {"answer_status": "answered", "citations": []},
                "cards": [],
            },
        ):
            result = answer_question(
                query,
                l1=PublishingL1Reporter(published.append),
                l2_planner=broken_planner,
                l2_settings=_settings(),
            )

        self.assertEqual(result["status"], "completed")
        self.assertEqual(len(published[0]["output"]["goal"]), 4000)
        self.assertEqual(published[1]["schema"], "lng.local.task_path/v0")

    def test_structurally_valid_but_illegal_task_plan_is_rejected_before_execution(self) -> None:
        published: list[dict] = []
        invalid_plan = TaskPlan(
            plan_id="invalid",
            plan_source=PlanSource.LLM,
            goal="LNG是什么",
            steps=[
                PlanStep(
                    step_id="bad",
                    demand_index=0,
                    step_type=StepType.KNOWLEDGE,
                    action="run_sql",
                    path="relation",
                    query="LNG是什么",
                )
            ],
            constraints=PlanConstraints(required_paths=["relation", "vector"]),
        )

        with patch(
            "app.query._invoke_graph",
            return_value={
                "status": "completed",
                "speech": "按原文回答。",
                "output": {"answer_status": "answered", "citations": []},
                "cards": [],
            },
        ) as invoke:
            answer_question(
                "LNG是什么",
                l1=PublishingL1Reporter(published.append),
                l2_planner=lambda *_args: invalid_plan,
                l2_settings=_settings(),
            )

        self.assertEqual(published[0]["output"]["plan_source"], "rule_fallback")
        self.assertEqual(published[0]["output"]["fallback_reason"], "unsupported_capability")
        invoke.assert_called_once()

    def test_plan_artifact_precedes_l1_path_and_execution_continues(self) -> None:
        question = "LNG是什么"
        question_plan = understand_question(question)
        planner = _PlannerDouble(build_rule_fallback_plan(question_plan, fallback_reason="test"))
        published: list[dict] = []
        reporter = PublishingL1Reporter(published.append)

        with patch(
            "app.query._invoke_graph",
            return_value={
                "status": "completed",
                "speech": "按原文回答。",
                "output": {"answer_status": "answered", "citations": []},
                "cards": [],
            },
        ) as invoke:
            result = answer_question(
                question,
                l1=reporter,
                l2_planner=planner,
                l2_settings=_settings(),
            )

        self.assertEqual(result["status"], "completed")
        self.assertEqual(len(planner.calls), 1)
        self.assertGreaterEqual(len(published), 2)
        self.assertEqual(published[0]["status"], "task_path")
        self.assertEqual(published[0]["output"]["kind"], "task_plan")
        self.assertEqual(published[0]["output"]["plan_source"], "rule_fallback")
        self.assertEqual(published[1]["schema"], "lng.local.task_path/v0")
        invoke.assert_called_once()

    def test_disabled_feature_skips_planner_and_preserves_path_artifact_order(self) -> None:
        question = "LNG是什么"
        question_plan = understand_question(question)
        planner = _PlannerDouble(build_rule_fallback_plan(question_plan, fallback_reason="should-not-run"))
        published: list[dict] = []

        with patch(
            "app.query._invoke_graph",
            return_value={
                "status": "completed",
                "speech": "按原文回答。",
                "output": {"answer_status": "answered", "citations": []},
                "cards": [],
            },
        ):
            answer_question(
                question,
                l1=PublishingL1Reporter(published.append),
                l2_planner=planner,
                l2_settings=SimpleNamespace(l2_planner_enabled=False),
            )

        self.assertEqual(planner.calls, [])
        self.assertEqual(published[0]["schema"], "lng.local.task_path/v0")
        self.assertNotIn("task_plan", published[0].get("output", {}))


if __name__ == "__main__":
    unittest.main()

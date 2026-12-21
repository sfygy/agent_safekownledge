"""L2 plan publication and fallback through the A2A task service."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.a2a.machine import TaskMachine, TaskState
from app.a2a.models import SendMessageRequest, wire_dump
from app.a2a.service import TaskService
from app.a2a.store import SqliteTaskStore
from app.l1.reporter import PublishingL1Reporter
from app.l2.executor import PlanExecutionError, PlanExecutor
from app.l2.models import (
    PlanConstraints,
    PlanSource,
    PlanStep,
    StepType,
    TaskPlan,
    task_plan_artifact_payload,
)
from app.l2.validator import build_rule_fallback_plan
from app.question_pipeline import understand_question
from app.query import _invoke_graph, answer_question
from tests.a2a_fixtures import channel_message


def _settings(*, executor_enabled: bool = False, attempts: int = 1) -> SimpleNamespace:
    return SimpleNamespace(
        l2_planner_enabled=True,
        l2_executor_enabled=executor_enabled,
        planner_provider="mock",
        planner_model="planner-test",
        planner_timeout_seconds=7,
        planner_attempts=attempts,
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


class L2FallbackServiceTest(unittest.TestCase):
    question = "LNG是什么"

    def setUp(self) -> None:
        store = SqliteTaskStore(":memory:")
        self.addCleanup(store.close)
        self.service = TaskService(store, settings=_settings(executor_enabled=True))
        self.leaf = {
            "leaf_id": "local-lng-definition",
            "doc_name": "示例细则",
            "title_name": "术语",
            "locator": "第一条",
            "leaf_type": "definition",
            "text": "LNG是液化天然气。",
            "level": "集团级",
            "path": "keyword",
            "score": 20,
        }
        self.enterContext(patch("app.conclude.configured_conclude", return_value=None))
        self.keyword = self.enterContext(patch("app.retrieval.search_keywords", return_value=[self.leaf]))
        self.vector = self.enterContext(patch("app.retrieval.search_vectors", return_value=[]))
        self.l1_graph = self.enterContext(patch("app.query._invoke_graph", wraps=_invoke_graph))

    def _run_question(self) -> dict:
        message = channel_message("fallback-message", self.question)
        request = SendMessageRequest.model_validate({"message": message})
        submitted = self.service.submit(request)
        self.assertEqual(submitted.view.state, TaskState.WORKING)
        finished = self.service.run(submitted.view.id, submitted.data)
        self.assertEqual(finished.state, TaskState.INPUT_REQUIRED)
        artifacts = [artifact["parts"][0]["data"] for artifact in self.service.get(finished.id).artifacts]

        self.assertEqual(artifacts[0]["status"], "task_path")
        plan = artifacts[0]["output"]
        self.assertEqual(plan["kind"], "task_plan")
        self.assertEqual(set(plan["constraints"]["required_paths"]), {"relation", "vector"})
        self.assertEqual(artifacts[1]["schema"], "lng.local.task_path/v0")
        self.assertEqual(artifacts[1]["route"], "knowledge")
        self.assertEqual(artifacts[2]["schema"], "lng.local.task_progress/v0")

        result = artifacts[-2]
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["progress"]["percent"], 100)
        self.assertEqual(result["output"]["answer_status"], "answered")
        self.assertEqual(result["output"]["paths_used"], ["keyword", "vector"])
        citations = result["output"]["citations"]
        self.assertEqual(len(citations), 1)
        self.assertEqual(citations[0]["leaf_id"], self.leaf["leaf_id"])
        self.assertEqual(citations[0]["quote"], self.leaf["text"])
        self.assertEqual(citations[0]["locator"], self.leaf["locator"])
        frames = [wire_dump(event) for event in self.service.iter_events(submitted)]
        self.assertEqual(
            frames[1]["statusUpdate"]["status"]["message"]["parts"][0]["data"],
            {
                "schema": "lng.station.channel.output/v1",
                "task_id": None,
                "text": artifacts[0]["progress"]["milestone"],
                "blocks": [{"type": "inner", "content": artifacts[0]["progress"]["milestone"]}],
            },
        )
        updates = [frame["artifactUpdate"]["artifact"] for frame in frames if "artifactUpdate" in frame]
        self.assertEqual(len(updates), 1)
        self.assertEqual(updates, self.service.as_task(finished).wire()["artifacts"])
        quote, = updates[0]["parts"][0]["data"]["blocks"]
        self.assertEqual(quote["type"], "quote")
        self.assertEqual(quote["content"], result["output"]["citations"][0]["quote"])
        self.assertEqual(quote["citation"], "出处：《示例细则》第一条")
        self.keyword.assert_called_once()
        self.vector.assert_called_once()
        return plan

    def test_planner_timeout_executes_rule_plan_and_keeps_the_answer(self) -> None:
        with (
            patch("app.l2.planner.L2Planner._complete", side_effect=TimeoutError("planner timeout")) as complete,
            patch.object(PlanExecutor, "run_task", autospec=True, side_effect=PlanExecutor.run_task) as execute,
        ):
            plan = self._run_question()

        complete.assert_called_once()
        self.assertEqual(plan["plan_source"], "rule_fallback")
        self.assertEqual(plan["fallback_reason"], "planner_unavailable")
        execute.assert_called_once()
        self.assertEqual(execute.call_args.args[1].plan_id, plan["plan_id"])
        self.l1_graph.assert_not_called()

    def test_executor_failure_runs_the_l1_graph_and_keeps_the_answer(self) -> None:
        model_plan = build_rule_fallback_plan(understand_question(self.question), goal=self.question)
        model_response = model_plan.model_dump(mode="json")
        model_response.update(plan_id="model-plan", plan_source="llm", fallback_reason=None)
        with (
            patch("app.l2.planner.L2Planner._complete", return_value=model_response),
            patch.object(
                PlanExecutor, "run_task", autospec=True, side_effect=PlanExecutionError("executor failed")
            ) as execute,
        ):
            plan = self._run_question()

        execute.assert_called_once()
        self.assertEqual(execute.call_args.args[1].plan_id, plan["plan_id"])
        self.assertEqual(plan["plan_source"], "llm")
        self.l1_graph.assert_called_once()


_TERMINAL_STATUS = {"completed", "need_clarify", "need_delegate", "failed"}


def _answered() -> dict:
    return {
        "status": "completed",
        "speech": "按原文回答。",
        "output": {
            "answer_status": "answered",
            "citations": [],
            "paths_used": ["keyword", "vector"],
        },
        "cards": [],
    }


def _llm_plan(question: str) -> dict:
    model_plan = build_rule_fallback_plan(understand_question(question), goal=question)
    body = model_plan.model_dump(mode="json")
    body.update(plan_id="model-plan", plan_source="llm", fallback_reason=None)
    return body


def _artifact_data(view) -> list[dict]:
    return [artifact["parts"][0]["data"] for artifact in view.artifacts]


def _plans(parts: list[dict]) -> list[dict]:
    plans = []
    for item in parts:
        output = item.get("output")
        if item.get("status") == "task_path" and isinstance(output, dict) and output.get("kind") == "task_plan":
            plans.append(output)
    return plans


def _terminals(parts: list[dict]) -> list[dict]:
    return [
        item
        for item in parts
        if item.get("schema") == "lng.station.worker.output/v1" and item.get("status") in _TERMINAL_STATUS
    ]


class L2RetryDeliveryTest(unittest.TestCase):
    """A2A delivery: one final result, one retry, then the existing degrade paths."""

    question = "LNG是什么"

    def setUp(self) -> None:
        store = SqliteTaskStore(":memory:")
        self.addCleanup(store.close)
        self.service = TaskService(store, settings=_settings(executor_enabled=True, attempts=2))
        self.enterContext(patch("app.conclude.configured_conclude", return_value=None))
        self.enterContext(patch("app.retrieval.search_keywords", return_value=[]))
        self.enterContext(patch("app.retrieval.search_vectors", return_value=[]))

    def _run(self, question: str | None = None, message_id: str = "retry-message") -> tuple[object, list[dict]]:
        message = channel_message(message_id, question or self.question, session_id=message_id)
        request = SendMessageRequest.model_validate({"message": message})
        submitted = self.service.submit(request)
        self.assertEqual(submitted.view.state, TaskState.WORKING)
        finished = self.service.run(submitted.view.id, submitted.data)
        parts = _artifact_data(self.service.get(finished.id))
        return finished, parts

    def test_first_success_publishes_one_final_result(self) -> None:
        with (
            patch("app.l2.planner.L2Planner._complete", return_value=_llm_plan(self.question)) as complete,
            patch.object(
                PlanExecutor,
                "run_task",
                autospec=True,
                return_value=SimpleNamespace(result=_answered()),
            ) as execute,
            patch("app.query._invoke_graph", return_value=_answered()) as l1_graph,
        ):
            finished, parts = self._run()

        self.assertEqual(finished.state, TaskState.INPUT_REQUIRED)
        complete.assert_called_once()
        execute.assert_called_once()
        l1_graph.assert_not_called()
        plans = _plans(parts)
        self.assertEqual(len(plans), 1)
        self.assertEqual(plans[0]["plan_source"], "llm")
        terminals = _terminals(parts)
        self.assertEqual(len(terminals), 1)
        self.assertEqual(terminals[0]["status"], "completed")
        self.assertEqual(terminals[0]["output"]["answer_status"], "answered")

    def test_planner_failure_then_retry_success_publishes_one_final_result(self) -> None:
        with (
            patch(
                "app.l2.planner.L2Planner._complete",
                side_effect=[TimeoutError("planner timeout"), _llm_plan(self.question)],
            ) as complete,
            patch.object(
                PlanExecutor,
                "run_task",
                autospec=True,
                return_value=SimpleNamespace(result=_answered()),
            ) as execute,
            patch("app.query._invoke_graph", return_value=_answered()) as l1_graph,
        ):
            finished, parts = self._run()

        self.assertEqual(finished.state, TaskState.INPUT_REQUIRED)
        self.assertEqual(complete.call_count, 2)
        execute.assert_called_once()
        l1_graph.assert_not_called()
        plans = _plans(parts)
        self.assertEqual([item["plan_source"] for item in plans], ["llm"])
        terminals = _terminals(parts)
        self.assertEqual(len(terminals), 1)
        self.assertEqual(terminals[0]["status"], "completed")

    def test_executor_retry_success_publishes_one_final_result(self) -> None:
        calls = {"n": 0}

        def run_task(_executor, _plan, **_kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                raise TimeoutError("executor timeout")
            return SimpleNamespace(result=_answered())

        with (
            patch("app.l2.planner.L2Planner._complete", return_value=_llm_plan(self.question)) as complete,
            patch.object(PlanExecutor, "run_task", autospec=True, side_effect=run_task),
            patch("app.query._invoke_graph", return_value=_answered()) as l1_graph,
        ):
            finished, parts = self._run()

        self.assertEqual(finished.state, TaskState.INPUT_REQUIRED)
        self.assertEqual(calls["n"], 2)
        self.assertEqual(complete.call_count, 2)
        l1_graph.assert_not_called()
        self.assertEqual(len(_plans(parts)), 2)
        terminals = _terminals(parts)
        self.assertEqual(len(terminals), 1)
        self.assertEqual(terminals[0]["status"], "completed")
        self.assertEqual(terminals[0]["output"]["answer_status"], "answered")

    def test_planner_retries_then_rule_plan_does_not_run_l1(self) -> None:
        seen: dict[str, str] = {}

        def run_task(_executor, plan, **_kwargs):
            seen["source"] = plan.plan_source.value
            seen["reason"] = plan.fallback_reason or ""
            return SimpleNamespace(result=_answered())

        with (
            patch(
                "app.l2.planner.L2Planner._complete",
                side_effect=TimeoutError("planner timeout"),
            ) as complete,
            patch.object(PlanExecutor, "run_task", autospec=True, side_effect=run_task),
            patch("app.query._invoke_graph", return_value=_answered()) as l1_graph,
        ):
            finished, parts = self._run()

        self.assertEqual(finished.state, TaskState.INPUT_REQUIRED)
        self.assertEqual(complete.call_count, 2)
        self.assertEqual(seen, {"source": "rule_fallback", "reason": "planner_unavailable"})
        l1_graph.assert_not_called()
        plans = _plans(parts)
        self.assertEqual(len(plans), 1)
        self.assertEqual(plans[0]["plan_source"], "rule_fallback")
        self.assertEqual(plans[0]["fallback_reason"], "planner_unavailable")
        self.assertEqual(len(_terminals(parts)), 1)

    def test_retryable_executor_failure_then_l1_publishes_one_final_result(self) -> None:
        with (
            patch("app.l2.planner.L2Planner._complete", return_value=_llm_plan(self.question)) as complete,
            patch.object(
                PlanExecutor,
                "run_task",
                autospec=True,
                side_effect=TimeoutError("executor timeout"),
            ) as execute,
            patch("app.query._invoke_graph", return_value=_answered()) as l1_graph,
        ):
            finished, parts = self._run()

        self.assertEqual(finished.state, TaskState.INPUT_REQUIRED)
        self.assertEqual(execute.call_count, 2)
        self.assertEqual(complete.call_count, 2)
        l1_graph.assert_called_once()
        self.assertEqual(len(_terminals(parts)), 1)
        self.assertEqual(_terminals(parts)[0]["status"], "completed")

    def test_unrecoverable_executor_error_uses_l1_without_a_second_attempt(self) -> None:
        with (
            patch("app.l2.planner.L2Planner._complete", return_value=_llm_plan(self.question)) as complete,
            patch.object(
                PlanExecutor,
                "run_task",
                autospec=True,
                side_effect=PlanExecutionError("executor failed"),
            ) as execute,
            patch("app.query._invoke_graph", return_value=_answered()) as l1_graph,
        ):
            finished, parts = self._run()

        self.assertEqual(finished.state, TaskState.INPUT_REQUIRED)
        complete.assert_called_once()
        execute.assert_called_once()
        l1_graph.assert_called_once()
        self.assertEqual(len(_terminals(parts)), 1)

    def test_clarify_and_delegate_do_not_retry_or_degrade(self) -> None:
        cases = (
            ("那台泵检修要注意什么？", TaskState.INPUT_REQUIRED, "need_clarify"),
            ("这边漏了，紧急停", TaskState.INPUT_REQUIRED, "need_delegate"),
        )
        for index, (question, state, status) in enumerate(cases):
            with self.subTest(question=question):
                with patch("app.l2.planner.L2Planner._complete") as complete:
                    finished, parts = self._run(question, message_id=f"route-{index}")
                complete.assert_not_called()
                self.assertEqual(finished.state, state)
                self.assertEqual(_plans(parts), [])
                terminals = _terminals(parts)
                self.assertEqual(len(terminals), 1)
                self.assertEqual(terminals[0]["status"], status)

    def test_cancel_does_not_retry_or_degrade(self) -> None:
        message = channel_message("cancel-message", self.question)
        request = SendMessageRequest.model_validate({"message": message})
        submitted = self.service.submit(request)
        task_id = submitted.view.id

        def run_task(_executor, _plan, **_kwargs):
            self.service.cancel(task_id)
            raise TimeoutError("executor timeout")

        with (
            patch("app.l2.planner.L2Planner._complete", return_value=_llm_plan(self.question)) as complete,
            patch.object(PlanExecutor, "run_task", autospec=True, side_effect=run_task) as execute,
            patch("app.query._invoke_graph", return_value=_answered()) as l1_graph,
        ):
            finished = self.service.run(task_id, submitted.data)

        view = self.service.get(finished.id)
        parts = _artifact_data(view)
        self.assertEqual(view.state, TaskState.CANCELED)
        complete.assert_called_once()
        execute.assert_called_once()
        l1_graph.assert_not_called()
        self.assertEqual(_terminals(parts), [])

    def test_cancel_during_first_planner_failure_does_not_retry(self) -> None:
        message = channel_message("cancel-planner-message", self.question)
        request = SendMessageRequest.model_validate({"message": message})
        submitted = self.service.submit(request)
        task_id = submitted.view.id
        calls = {"n": 0}

        def complete(_messages, *_args, **_kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                self.service.cancel(task_id)
                raise TimeoutError("planner timeout")
            return _llm_plan(self.question)

        with (
            patch("app.l2.planner.L2Planner._complete", side_effect=complete),
            patch.object(
                PlanExecutor,
                "run_task",
                autospec=True,
                return_value=SimpleNamespace(result=_answered()),
            ) as execute,
            patch("app.query._invoke_graph", return_value=_answered()) as l1_graph,
        ):
            finished = self.service.run(task_id, submitted.data)

        view = self.service.get(finished.id)
        parts = _artifact_data(view)
        self.assertEqual(view.state, TaskState.CANCELED)
        self.assertEqual(calls["n"], 1)
        execute.assert_not_called()
        l1_graph.assert_not_called()
        self.assertEqual(_terminals(parts), [])


if __name__ == "__main__":
    unittest.main()

"""Gate E observer, replan, and compound executor checks."""

from __future__ import annotations

import unittest
import json
import tempfile
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.a2a.adapter import adapt_worker
from app.a2a.router import mount_a2a
from app.a2a.store import SqliteTaskStore
from app.config import load_settings
from app.l1.reporter import PublishingL1Reporter
from app.l2.executor import PlanExecutor
from app.l2.models import PlanConstraints, PlanSource, PlanStep, StepType, TaskPlan
from app.l2.observer import EvidenceObserver
from app.l2.validator import build_rule_fallback_plan, build_rule_replan_plan, parse_task_plan
from app.query import answer_from_hits, answer_question, get_last_select_diagnostics, preflight_query
from app.question_pipeline import QuestionPlan, understand_question


def _leaf(leaf_id: str, text: str, *, leaf_type: str = "clause", **extra: object) -> dict[str, object]:
    value: dict[str, object] = {
        "leaf_id": leaf_id,
        "doc_name": "模拟细则",
        "title_name": "第一章",
        "locator": "第一条",
        "leaf_type": leaf_type,
        "text": text,
        "level": "集团级",
        "obligation": "shall",
        "limit_name": None,
        "limit_value": None,
        "limit_unit": None,
        "limit_condition": None,
        "path": "keyword",
        "score": 20,
    }
    value.update(extra)
    return value


class GateETest(unittest.TestCase):
    def test_observer_marks_failed_path_as_replan_gap(self) -> None:
        question_plan = understand_question("LNG是什么")
        plan = build_rule_replan_plan(
            question_plan,
            missing_paths={0: ("vector",)},
            goal="LNG是什么",
        )
        self.assertEqual(plan.constraints.replan_count, 1)
        self.assertEqual([step.path for step in plan.steps], ["vector"])
        self.assertEqual(
            parse_task_plan(plan, question_plan=question_plan, partial=True).constraints.replan_count,
            1,
        )

        observation = EvidenceObserver().observe(
            question_plan,
            facts=[
                {
                    "step_id": "d0-relation",
                    "demand_index": 0,
                    "path": "relation",
                    "status": "failed",
                    "leaf_ids": [],
                }
            ],
            steps=[
                PlanStep(
                    step_id="d0-relation",
                    demand_index=0,
                    step_type=StepType.KNOWLEDGE,
                    action="search_keywords",
                    path="relation",
                    query="LNG是什么",
                )
            ],
            keyword_error=True,
            replan_count=0,
            replan_budget=1,
        )
        self.assertIn("relation", observation.missing_paths)
        self.assertTrue(observation.can_replan)
        self.assertEqual(observation.answer_status, "failed")
        self.assertFalse(observation.sufficient)

        dependency_question_plan = understand_question("储罐什么时候巡检")
        dependency_observation = EvidenceObserver().observe(
            dependency_question_plan,
            facts=[
                {
                    "step_id": "ontology",
                    "demand_index": 0,
                    "path": "ontology",
                    "status": "failed",
                },
                {
                    "step_id": "verify",
                    "demand_index": 0,
                    "path": "relation",
                    "status": "done",
                },
            ],
            steps=[
                PlanStep(
                    step_id="ontology",
                    demand_index=0,
                    step_type=StepType.KNOWLEDGE,
                    action="align_and_traverse",
                    path="ontology",
                    query="LNG是什么",
                ),
                PlanStep(
                    step_id="verify",
                    demand_index=0,
                    step_type=StepType.KNOWLEDGE,
                    action="verify_and_fetch",
                    path="relation",
                    query="LNG是什么",
                    depends_on=["ontology"],
                ),
            ],
        )
        self.assertIn("ontology", dependency_observation.missing_paths)

        complete_plan = build_rule_fallback_plan(question_plan)
        completed_facts = [
            {
                "step_id": step.step_id,
                "demand_index": step.demand_index,
                "path": step.path,
                "status": "done",
                "leaf_ids": [],
            }
            for step in complete_plan.steps
            if step.step_type is StepType.KNOWLEDGE
        ]
        store_failure = EvidenceObserver().observe(
            question_plan,
            facts=completed_facts,
            steps=complete_plan.steps,
            keyword_error=True,
        )
        self.assertEqual(store_failure.answer_status, "failed")
        self.assertFalse(store_failure.sufficient)
        self.assertEqual(store_failure.reason, "retrieval_failed")

    def test_single_demand_replans_once_and_publishes_supplement(self) -> None:
        query = "LNG是什么"
        question_plan = understand_question(query)
        plan = TaskPlan(
            plan_id="initial-partial",
            plan_source=PlanSource.RULE_FALLBACK,
            fallback_reason="test",
            goal=query,
            question_type=question_plan.demands[0].question_type,
            steps=[
                PlanStep(
                    step_id="relation",
                    demand_index=0,
                    step_type=StepType.KNOWLEDGE,
                    action="search_keywords",
                    path="relation",
                    query=query,
                ),
                PlanStep(
                    step_id="answer",
                    demand_index=None,
                    step_type=StepType.CONTROL,
                    action="generate_answer",
                    path=None,
                    depends_on=["relation"],
                ),
            ],
            constraints=PlanConstraints(required_paths=["relation", "vector"]),
        )
        published: list[dict] = []
        reporter = PublishingL1Reporter(published.append)
        reporter.bind_plan(question_plan)
        reporter.bind_l2_plan(plan)
        calls: list[str] = []

        def keyword_search(_text: str, *, limit: int) -> list[dict[str, object]]:
            calls.append("keyword")
            return []

        def vector_search(_text: str, *, limit: int) -> list[dict[str, object]]:
            calls.append("vector")
            return [_leaf("vector-definition", "LNG是液化天然气。", leaf_type="definition")]

        outcome = PlanExecutor(
            keyword_search=keyword_search,
            vector_search=vector_search,
            reporter=reporter,
        ).run_task(plan, query=query, question_plan=question_plan)

        self.assertEqual(calls, ["keyword", "vector"])
        self.assertEqual(outcome.replan_count, 1)
        self.assertEqual(len(outcome.plans), 2)
        self.assertEqual(outcome.plans[-1].constraints.replan_count, 1)
        self.assertEqual(outcome.result["output"]["answer_status"], "answered")
        task_plans = [item for item in published if item.get("output", {}).get("kind") == "task_plan"]
        self.assertEqual(len(task_plans), 2)
        self.assertTrue(
            any(
                item.get("progress", {}).get("milestone") == "补充证据检索"
                for item in published
            )
        )
        self.assertLessEqual(
            task_plans[-1]["progress"]["percent"],
            99,
        )

    def test_replan_budget_exhaustion_terminates_without_second_retrieval(self) -> None:
        query = "LNG是什么"
        question_plan = understand_question(query)
        plan = TaskPlan(
            plan_id="budget-exhausted",
            plan_source=PlanSource.RULE_FALLBACK,
            fallback_reason="test",
            goal=query,
            question_type=question_plan.demands[0].question_type,
            steps=[
                PlanStep(
                    step_id="relation",
                    demand_index=0,
                    step_type=StepType.KNOWLEDGE,
                    action="search_keywords",
                    path="relation",
                    query=query,
                )
            ],
            constraints=PlanConstraints(
                required_paths=["relation", "vector"],
                replan_budget=0,
            ),
        )
        calls: list[str] = []
        outcome = PlanExecutor(
            keyword_search=lambda _text, limit=5: calls.append("keyword") or [],
            vector_search=lambda _text, limit=5: calls.append("vector") or [],
        ).run_task(plan, query=query, question_plan=question_plan)
        self.assertEqual(calls, ["keyword"])
        self.assertEqual(outcome.replan_count, 0)
        self.assertEqual(len(outcome.plans), 1)
        self.assertEqual(outcome.result["output"]["answer_status"], "not_found")

    def test_malformed_replan_candidate_falls_back_without_aborting(self) -> None:
        query = "LNG是什么"
        question_plan = understand_question(query)
        plan = TaskPlan(
            plan_id="malformed-replan",
            plan_source=PlanSource.RULE_FALLBACK,
            fallback_reason="test",
            goal=query,
            question_type=question_plan.demands[0].question_type,
            steps=[
                PlanStep(
                    step_id="relation",
                    demand_index=0,
                    step_type=StepType.KNOWLEDGE,
                    action="search_keywords",
                    path="relation",
                    query=query,
                )
            ],
            constraints=PlanConstraints(required_paths=["relation", "vector"]),
        )

        class BrokenReplanner:
            def replan(self, *_args: object, **_kwargs: object) -> dict[str, object]:
                return {"constraints": "malformed"}

        outcome = PlanExecutor(
            keyword_search=lambda _text, limit=5: [],
            vector_search=lambda _text, limit=5: [_leaf("vector-definition", "LNG是液化天然气。", leaf_type="definition")],
        ).run_task(
            plan,
            query=query,
            question_plan=question_plan,
            planner=BrokenReplanner(),
        )

        self.assertEqual(outcome.result["status"], "completed")
        self.assertEqual(outcome.result["output"]["answer_status"], "answered")
        self.assertEqual(outcome.replan_count, 1)

    def test_compound_demands_run_in_order_and_cap_citations(self) -> None:
        query = "储罐什么时候巡检、谁负责审批？"
        question_plan = understand_question(query)
        initial = build_rule_replan_plan(
            question_plan,
            missing_paths={
                0: ("ontology", "relation", "vector"),
                1: ("ontology", "relation", "vector"),
            },
            plan_id="compound-initial",
            goal=query,
        )
        # The supplement builder is intentionally used only as a schema check
        # here. Compound execution receives a normal replan_count=0 plan.
        initial = initial.model_copy(
            update={
                "plan_id": "compound-initial",
                "constraints": initial.constraints.model_copy(update={"replan_count": 0}),
            }
        )
        order: list[str] = []

        def keyword_search(text: str, *, limit: int) -> list[dict[str, object]]:
            order.append(text)
            if "巡检" in text:
                return [
                    _leaf(
                        "inspection",
                        "储罐应每月巡检。",
                        leaf_type="limit",
                        limit_name="巡检周期",
                        limit_value=1,
                        limit_unit="月",
                        limit_condition="储罐",
                    )
                ]
            return [_leaf("approval", "作业批准人负责审批。", leaf_type="responsibility")]

        def vector_search(_text: str, *, limit: int) -> list[dict[str, object]]:
            return []

        outcome = PlanExecutor(
            keyword_search=keyword_search,
            vector_search=vector_search,
        ).run_task(initial, query=query, question_plan=question_plan)

        self.assertEqual(outcome.result["status"], "completed")
        self.assertEqual(len(outcome.result["output"]["sub_questions"]), 2)
        self.assertLessEqual(len(outcome.result["output"]["citations"]), 5)
        demand_indexes = {fact.demand_index for fact in outcome.facts if fact.demand_index is not None}
        self.assertEqual(demand_indexes, {0, 1})
        self.assertEqual(len(order), 2)
        self.assertIn("巡检", order[0])
        self.assertIn("审批", order[1])

    def test_compound_replan_artifact_keeps_parent_demand_index(self) -> None:
        query = "储罐什么时候巡检、谁负责审批？"
        question_plan = understand_question(query)
        initial = TaskPlan(
            plan_id="compound-partial",
            plan_source=PlanSource.RULE_FALLBACK,
            fallback_reason="test",
            goal=query,
            question_type=None,
            steps=[
                PlanStep(
                    step_id="d0-ontology",
                    demand_index=0,
                    step_type=StepType.KNOWLEDGE,
                    action="align_and_traverse",
                    path="ontology",
                    query=question_plan.demands[0].text,
                ),
                PlanStep(
                    step_id="d0-verify",
                    demand_index=0,
                    step_type=StepType.KNOWLEDGE,
                    action="verify_and_fetch",
                    path="relation",
                    query=question_plan.demands[0].text,
                    depends_on=["d0-ontology"],
                ),
                PlanStep(
                    step_id="d0-relation",
                    demand_index=0,
                    step_type=StepType.KNOWLEDGE,
                    action="search_keywords",
                    path="relation",
                    query=question_plan.demands[0].text,
                ),
                PlanStep(
                    step_id="d0-vector",
                    demand_index=0,
                    step_type=StepType.KNOWLEDGE,
                    action="search_vectors",
                    path="vector",
                    query=question_plan.demands[0].text,
                ),
                PlanStep(
                    step_id="d1-relation",
                    demand_index=1,
                    step_type=StepType.KNOWLEDGE,
                    action="search_keywords",
                    path="relation",
                    query=question_plan.demands[1].text,
                ),
            ],
            constraints=PlanConstraints(
                required_paths=["ontology", "relation", "vector"],
                replan_budget=1,
            ),
        )
        published: list[dict] = []
        reporter = PublishingL1Reporter(published.append)
        reporter.bind_plan(question_plan)
        reporter.bind_l2_plan(initial)

        outcome = PlanExecutor(
            keyword_search=lambda text, limit=5: [_leaf("row-" + text, text)],
            vector_search=lambda _text, limit=5: [],
            reporter=reporter,
        ).run_task(initial, query=query, question_plan=question_plan)

        plans = [
            item["output"]
            for item in published
            if item.get("output", {}).get("kind") == "task_plan"
        ]
        self.assertEqual(len(plans), 2)
        supplemental_steps = [
            step
            for step in plans[-1]["steps"]
            if step.get("step_type") == "knowledge"
        ]
        self.assertTrue(supplemental_steps)
        self.assertEqual({step["demand_index"] for step in supplemental_steps}, {1})
        self.assertEqual(outcome.replan_count, 1)

    def test_exclusive_and_numeric_fallbacks_surface_in_diagnostics(self) -> None:
        clause = _leaf(
            "clause-only",
            "自动分析器室用于放置在线仪表。",
            leaf_type="clause",
            obligation="",
            score=12,
        )
        concept = answer_from_hits("什么是自动分析器室", [clause], [])
        self.assertEqual([item["leaf_id"] for item in concept["output"]["citations"]], ["clause-only"])
        self.assertIn("exclusive_clause", get_last_select_diagnostics().get("fallback_fired") or [])

        plain = _leaf(
            "plain-no-digit",
            "主要工艺处理系统包括储罐和泵。",
            leaf_type="clause",
            obligation="",
            score=18,
        )
        numeric = answer_from_hits("主要工艺处理系统包括哪几个", [plain], [])
        self.assertEqual([item["leaf_id"] for item in numeric["output"]["citations"]], ["plain-no-digit"])
        self.assertIn("numeric_all", get_last_select_diagnostics().get("fallback_fired") or [])

    def test_recall_limit_reaches_l2_executor_searches(self) -> None:
        seen: list[int] = []
        settings = SimpleNamespace(
            l2_planner_enabled=True,
            l2_executor_enabled=True,
            l2_max_steps_per_demand=8,
            l2_max_steps_per_task=16,
            l2_replan_budget=1,
            l2_retrieve_parallelism=2,
            planner_attempts=1,
        )

        class Planner:
            def plan(self, text, question_plan, preflight, *, ontology_pack=None):
                return SimpleNamespace(plan=build_rule_fallback_plan(question_plan, goal=text))

        def keyword_search(_text: str, *, limit: int) -> list[dict[str, object]]:
            seen.append(limit)
            return [_leaf("kw", "密封点按法兰核算。", score=12)]

        result = answer_question(
            "密封点确定原则",
            recall_limit=12,
            keyword_search=keyword_search,
            vector_search=lambda _text, limit=5: [],
            l2_planner=Planner(),
            l2_settings=settings,
        )
        self.assertEqual(result["status"], "completed")
        self.assertTrue(seen)
        self.assertTrue(all(value == 12 for value in seen))

    def test_answer_question_uses_compound_executor_when_enabled(self) -> None:
        query = "储罐什么时候巡检、谁负责审批？"
        settings = SimpleNamespace(
            l2_planner_enabled=True,
            l2_executor_enabled=True,
            l2_max_steps_per_demand=8,
            l2_max_steps_per_task=16,
            l2_replan_budget=1,
            l2_retrieve_parallelism=2,
            planner_attempts=1,
        )

        class Planner:
            def plan(self, text, question_plan, preflight, *, ontology_pack=None):
                return SimpleNamespace(plan=build_rule_fallback_plan(question_plan, goal=text))

        published: list[dict] = []
        reporter = PublishingL1Reporter(published.append)

        def keyword_search(text: str, *, limit: int) -> list[dict[str, object]]:
            if "巡检" in text:
                return [
                    _leaf(
                        "inspection-entry",
                        "储罐应每月巡检。",
                        leaf_type="limit",
                        limit_name="巡检周期",
                        limit_value=1,
                        limit_unit="月",
                        limit_condition="储罐",
                    )
                ]
            return [_leaf("approval-entry", "作业批准人负责审批。", leaf_type="responsibility")]

        result = answer_question(
            query,
            keyword_search=keyword_search,
            vector_search=lambda _text, limit=5: [],
            l1=reporter,
            l2_planner=Planner(),
            l2_settings=settings,
        )
        self.assertEqual(result["status"], "completed")
        self.assertEqual(len(result["output"]["sub_questions"]), 2)
        self.assertLessEqual(len(result["output"]["citations"]), 5)
        self.assertEqual(published[0]["output"]["kind"], "task_plan")
        self.assertTrue(any(item.get("step_id") == "sub_retrieve:0" for item in published))
        self.assertTrue(any(item.get("step_id") == "sub_retrieve:1" for item in published))

    def test_l2_reuses_publication_preflight_and_defers_compound_replans(self) -> None:
        query = "储罐什么时候巡检、谁负责审批？"
        settings = SimpleNamespace(
            l2_planner_enabled=True,
            l2_executor_enabled=True,
            l2_max_steps_per_demand=8,
            l2_max_steps_per_task=16,
            l2_replan_budget=1,
            l2_retrieve_parallelism=2,
            planner_attempts=1,
        )
        question_plan = understand_question(query)

        class Planner:
            def plan(self, text, plan, preflight, *, ontology_pack=None):
                return SimpleNamespace(plan=build_rule_fallback_plan(plan, goal=text))

        def keyword_search(text: str, *, limit: int) -> list[dict[str, object]]:
            if "巡检" in text:
                return [_leaf("inspection-preflight", "储罐应每月巡检。", leaf_type="limit")]
            return [_leaf("approval-preflight", "作业批准人负责审批。", leaf_type="responsibility")]

        with patch("app.query.preflight_query", wraps=preflight_query) as preflight:
            result = answer_question(
                query,
                keyword_search=keyword_search,
                vector_search=lambda _text, limit=5: [],
                l2_planner=Planner(),
                l2_settings=settings,
            )

        self.assertEqual(result["status"], "completed")
        self.assertEqual(preflight.call_count, 1)

    def test_compound_failed_demand_closes_sub_retrieve_progress(self) -> None:
        query = "储罐什么时候巡检、谁负责审批？"
        question_plan = understand_question(query)
        plan = build_rule_fallback_plan(question_plan, goal=query)
        published: list[dict] = []

        def broken_keyword(_text: str, *, limit: int) -> list[dict[str, object]]:
            raise RuntimeError("keyword store unavailable")

        reporter = PublishingL1Reporter(published.append)
        reporter.bind_plan(question_plan)
        outcome = PlanExecutor(
            keyword_search=broken_keyword,
            vector_search=lambda _text, limit=5: [],
            reporter=reporter,
        )
        result = outcome.run_task(plan, query=query, question_plan=question_plan)
        events = [
            item
            for item in published
            if item.get("schema") == "lng.local.task_progress/v0"
            and item.get("step_id") == "sub_retrieve:0"
        ]

        self.assertEqual(result.result["status"], "failed")
        states = [item.get("state") for item in events]
        self.assertTrue(states)
        self.assertEqual(states[0], "running")
        self.assertEqual(states[-1], "done")
        self.assertEqual(states.count("running"), states.count("done"))

    def test_simulated_brain_stream_publishes_plan_before_terminal_result(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        store = SqliteTaskStore(Path(temporary.name) / "gate_e.sqlite")
        self.addCleanup(store.close)
        settings = replace(
            load_settings(),
            l2_planner_enabled=True,
            l2_executor_enabled=True,
            planner_provider="",
            planner_model="",
        )

        def answer(question: str, **kwargs: object) -> dict[str, object]:
            return answer_question(
                question,
                keyword_search=lambda _text, limit=5: [
                    _leaf("simulated-definition", "LNG是液化天然气。", leaf_type="definition")
                ],
                vector_search=lambda _text, limit=5: [],
                conclude=None,
                l1=kwargs.get("l1"),
                l2_settings=kwargs.get("l2_settings"),
            )

        def executor(data: dict) -> object:
            return adapt_worker(data, answer=answer)

        application = FastAPI()
        mount_a2a(application, settings, store=store, executor=executor)
        client = TestClient(application)
        response = client.post(
            "/message:stream",
            json={
                "message": {
                    "messageId": "gate-e-stream",
                    "role": "ROLE_USER",
                    "parts": [
                        {
                            "mediaType": "application/json",
                            "data": {
                                "schema": "lng.station.worker.input/v1",
                                "actor": {"user_id": "simulated-brain"},
                                "contract": {"intent": "knowledge_qa"},
                                "step_input": {"mode": "answer", "question": "LNG是什么"},
                            },
                        }
                    ],
                }
            },
            headers={"A2A-Version": "1.0"},
        )

        frames = [
            json.loads(line.removeprefix("data: "))
            for line in response.text.splitlines()
            if line.startswith("data: ")
        ]
        artifacts = [
            frame["artifactUpdate"]["artifact"]
            for frame in frames
            if isinstance(frame.get("artifactUpdate"), dict)
        ]
        payloads = [artifact["parts"][0]["data"] for artifact in artifacts]
        schemas = [payload.get("schema") for payload in payloads]
        self.assertEqual(response.status_code, 200)
        self.assertIn("lng.station.worker.output/v1", schemas)
        plan_index = next(
            index
            for index, payload in enumerate(payloads)
            if payload.get("output", {}).get("kind") == "task_plan"
        )
        progress_index = next(
            index for index, payload in enumerate(payloads) if payload.get("schema") == "lng.local.task_progress/v0"
        )
        terminal_index = next(
            index
            for index, payload in enumerate(payloads)
            if payload.get("status") == "completed"
        )
        self.assertLess(plan_index, progress_index)
        self.assertLess(progress_index, terminal_index)
        self.assertEqual(frames[-1]["statusUpdate"]["status"]["state"], "TASK_STATE_COMPLETED")


if __name__ == "__main__":
    unittest.main()


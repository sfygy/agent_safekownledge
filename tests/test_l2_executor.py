"""Gate L2-D executor: three-path adapters, scheduling, and fallback rules."""

from __future__ import annotations

import os
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.l1.reporter import PublishingL1Reporter
from app.l2.executor import (
    PlanExecutionError,
    PlanExecutor,
    UnsupportedPlanStep,
)
from app.l2.models import PlanConstraints, PlanSource, PlanStep, StepType, TaskPlan
from app.l2.validator import build_rule_fallback_plan
from app.ontology import EmptyOntologyClient
from app.query import answer_question
from app.question_pipeline import understand_question


def leaf(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "leaf_id": "kb-safety-2026-000000000001",
        "doc_name": "示例细则",
        "title_name": "第一章 总则",
        "locator": "第一条",
        "leaf_type": "clause",
        "text": "严禁超温、超压运行。",
        "level": "集团级",
        "obligation": "shall_not",
        "limit_name": None,
        "limit_value": None,
        "limit_unit": None,
        "limit_condition": None,
        "path": "keyword",
        "score": 20,
    }
    row.update(overrides)
    return row


def distance_leaf(**overrides: object) -> dict[str, object]:
    row = leaf(
        leaf_id="limit-keyword",
        leaf_type="limit",
        obligation="shall",
        text="储罐区防火间距不应小于30米。",
        limit_name="防火间距",
        limit_value=30,
        limit_unit="m",
        limit_condition="储罐区",
    )
    row.update(overrides)
    return row


def _plan(question: str) -> TaskPlan:
    question_plan = understand_question(question)
    return build_rule_fallback_plan(question_plan, goal=question)


def _settings(**overrides: object) -> SimpleNamespace:
    values: dict[str, object] = {
        "l2_planner_enabled": True,
        "l2_executor_enabled": True,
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


class _PlannerDouble:
    def __init__(self) -> None:
        self.calls = 0

    def plan(self, query, question_plan, preflight, *, ontology_pack=None):
        self.calls += 1
        plan = build_rule_fallback_plan(question_plan, goal=query)
        return SimpleNamespace(plan=plan, source="rule_fallback")


class _RecordingClient(EmptyOntologyClient):
    def __init__(self, order: list[str] | None = None) -> None:
        self.calls: list[str] = []
        self.order = order

    def align_entity(self, mention: str) -> dict[str, object]:
        self.calls.append("align")
        if self.order is not None:
            self.order.append("align")
        return {
            "mention": mention,
            "matches": [{"object_id": "TK-02", "object_type": "EquipmentInstance", "name": "3号罐"}],
            "candidates": [],
        }

    def traverse(self, object_id: str, relation: str, depth: int = 1) -> dict[str, object]:
        self.calls.append(f"traverse:{relation}")
        targets = [{"leaf_id": "onto-leaf"}] if relation == "applies_to" else []
        return {"object_id": object_id, "relation": relation, "depth": depth, "targets": targets}

    def get_leaf_ref(self, leaf_id: str) -> dict[str, object] | None:
        if not leaf_id:
            return None
        return {"leaf_id": leaf_id, "level": "集团级", "text": "本体片段不进入引用。"}


class PlanExecutorTest(unittest.TestCase):
    def test_every_plan_step_maps_to_a_fact_and_one_answer(self) -> None:
        question = "LNG是什么"
        plan = _plan(question)
        executor = PlanExecutor(
            keyword_search=lambda text, limit=5: [
                leaf(leaf_type="definition", text="LNG是液化天然气。")
            ],
            vector_search=lambda text, limit=5: [
                leaf(
                    leaf_id="vector-only",
                    leaf_type="definition",
                    path="vector",
                    score=0.9,
                    text="液化天然气简称LNG。",
                )
            ],
        )

        outcome = executor.run(plan, query=question)

        self.assertEqual([fact.step_id for fact in outcome.facts], [step.step_id for step in plan.steps])
        self.assertTrue(all(fact.status.value == "done" for fact in outcome.facts))
        self.assertEqual(outcome.result["status"], "completed")
        self.assertEqual(outcome.result["output"]["answer_status"], "answered")
        cited = [item["leaf_id"] for item in outcome.result["output"]["citations"]]
        self.assertIn("kb-safety-2026-000000000001", cited)

    def test_keyword_and_vector_share_their_parallel_group(self) -> None:
        question = "LNG是什么"
        plan = _plan(question)
        barrier = threading.Barrier(2)

        def keyword(text: str, limit: int = 5) -> list[dict[str, object]]:
            barrier.wait(timeout=2)
            return [leaf()]

        def vector(text: str, limit: int = 5) -> list[dict[str, object]]:
            barrier.wait(timeout=2)
            return [leaf(leaf_id="vector-only", path="vector", score=0.9, text="LNG是液化天然气。")]

        outcome = PlanExecutor(keyword_search=keyword, vector_search=vector).run(plan, query=question)

        by_id = {fact.step_id: fact for fact in outcome.facts}
        self.assertEqual(by_id["d0-relation"].status.value, "done")
        self.assertEqual(by_id["d0-vector"].status.value, "done")

    def test_vector_only_leaf_never_becomes_a_citation_for_recall_only_question(self) -> None:
        question = "LNG储罐的防火间距是多少？"
        plan = _plan(question)
        self.assertEqual(understand_question(question).demands[0].paths.path3_mode, "recall_only")
        vector_leaf = distance_leaf(
            leaf_id="vector-only",
            path="vector",
            score=0.9,
            doc_name="另一份文件",
            locator="第九条",
            text="储罐区防火间距不应小于50米。",
        )

        with patch.dict(os.environ, {"LNG_VECTOR_GATE_MODE": "strict"}, clear=False):
            outcome = PlanExecutor(
                keyword_search=lambda text, limit=5: [distance_leaf()],
                vector_search=lambda text, limit=5: [vector_leaf],
            ).run(plan, query=question)

        citations = outcome.result["output"]["citations"]
        self.assertEqual([item["leaf_id"] for item in citations], ["limit-keyword"])
        vector_fact = next(fact for fact in outcome.facts if fact.step_id == "d0-vector")
        self.assertEqual(vector_fact.leaf_ids, ["vector-only"])

    def test_ontology_leaf_ids_are_verified_but_never_cited(self) -> None:
        question = "LNG储罐的防火间距是多少？"
        plan = _plan(question)
        step_ids = [step.step_id for step in plan.steps]
        self.assertIn("d0-ontology", step_ids)
        self.assertIn("d0-verify", step_ids)
        order: list[str] = []

        def fetch(leaf_ids: list[str]) -> dict[str, dict[str, object]]:
            order.append("fetch")
            self.assertEqual(leaf_ids, ["onto-leaf"])
            return {"onto-leaf": {"leaf_id": "onto-leaf", "text": "本体叶子原文。"}}

        outcome = PlanExecutor(
            keyword_search=lambda text, limit=5: [distance_leaf()],
            vector_search=lambda text, limit=5: [],
            ontology_client=_RecordingClient(order),
            fetch_leaves_fn=fetch,
        ).run(plan, query=question)

        ontology_fact = next(fact for fact in outcome.facts if fact.step_id == "d0-ontology")
        verify_fact = next(fact for fact in outcome.facts if fact.step_id == "d0-verify")
        self.assertEqual(ontology_fact.leaf_ids, ["onto-leaf"])
        self.assertEqual(verify_fact.leaf_ids, ["onto-leaf"])
        self.assertIn("align", order)
        self.assertGreater(order.index("fetch"), order.index("align"))
        self.assertEqual([item["leaf_id"] for item in outcome.result["output"]["citations"]], ["limit-keyword"])

    def test_keyword_failure_reuses_store_failed_semantics(self) -> None:
        question = "LNG是什么"
        plan = _plan(question)

        def broken(text: str, limit: int = 5) -> list[dict[str, object]]:
            raise RuntimeError("kingbase secret")

        outcome = PlanExecutor(
            keyword_search=broken,
            vector_search=lambda text, limit=5: [leaf()],
        ).run(plan, query=question)

        self.assertEqual(outcome.result["status"], "failed")
        self.assertEqual(outcome.result["output"]["error"], "kingbase_unavailable")
        self.assertNotIn("kingbase secret", str(outcome.result))
        keyword_fact = next(fact for fact in outcome.facts if fact.step_id == "d0-relation")
        self.assertEqual(keyword_fact.status.value, "failed")
        self.assertEqual(keyword_fact.error_code, "keyword_search_failed")

    def test_unsupported_action_is_rejected_before_any_search(self) -> None:
        calls: list[str] = []
        plan = TaskPlan(
            plan_id="plan-unsupported",
            plan_source=PlanSource.LLM,
            goal="运行 SQL",
            route="knowledge",
            steps=[
                PlanStep(
                    step_id="s1",
                    demand_index=0,
                    step_type=StepType.KNOWLEDGE,
                    action="run_sql",
                    path="relation",
                )
            ],
            constraints=PlanConstraints(),
        )

        with self.assertRaises(UnsupportedPlanStep):
            PlanExecutor(
                keyword_search=lambda text, limit=5: calls.append("keyword") or [],
            ).run(plan, query="LNG是什么")
        self.assertEqual(calls, [])

    def test_duplicate_knowledge_action_is_rejected(self) -> None:
        plan = TaskPlan(
            plan_id="plan-duplicate",
            plan_source=PlanSource.LLM,
            goal="重复检索",
            route="knowledge",
            steps=[
                PlanStep(
                    step_id="s1",
                    demand_index=0,
                    step_type=StepType.KNOWLEDGE,
                    action="search_keywords",
                    path="relation",
                    query="LNG是什么",
                ),
                PlanStep(
                    step_id="s2",
                    demand_index=0,
                    step_type=StepType.KNOWLEDGE,
                    action="search_keywords",
                    path="relation",
                    query="液化天然气",
                ),
            ],
            constraints=PlanConstraints(),
        )

        with self.assertRaises(PlanExecutionError):
            PlanExecutor().run(plan, query="LNG是什么")

    def test_control_step_with_partial_dependencies_uses_final_evidence(self) -> None:
        question = "LNG是什么"
        keyword_leaf = leaf(
            leaf_id="keyword-leaf",
            leaf_type="definition",
            score=5,
            text="LNG是液化天然气。",
        )
        vector_leaf = leaf(
            leaf_id="vector-leaf",
            leaf_type="definition",
            path="vector",
            score=0.9,
            text="液化天然气简称LNG。",
        )
        plan = TaskPlan(
            plan_id="plan-partial-control",
            plan_source=PlanSource.LLM,
            goal="控制步骤漏依赖",
            route="knowledge",
            question_type="概念原理类",
            steps=[
                PlanStep(
                    step_id="s1",
                    demand_index=0,
                    step_type=StepType.KNOWLEDGE,
                    action="search_keywords",
                    path="relation",
                    query=question,
                ),
                PlanStep(
                    step_id="merge",
                    demand_index=None,
                    step_type=StepType.CONTROL,
                    action="merge_evidence",
                    path=None,
                    depends_on=["s1"],
                ),
                PlanStep(
                    step_id="s2",
                    demand_index=0,
                    step_type=StepType.KNOWLEDGE,
                    action="search_vectors",
                    path="vector",
                    query=question,
                    depends_on=["s1"],
                ),
                PlanStep(
                    step_id="answer",
                    demand_index=None,
                    step_type=StepType.CONTROL,
                    action="generate_answer",
                    path=None,
                    depends_on=["s2"],
                ),
            ],
            constraints=PlanConstraints(),
        )

        outcome = PlanExecutor(
            keyword_search=lambda text, limit=5: [keyword_leaf],
            vector_search=lambda text, limit=5: [vector_leaf],
        ).run(plan, query=question)

        cited = {item["leaf_id"] for item in outcome.result["output"]["citations"]}
        self.assertIn("keyword-leaf", cited)
        self.assertIn("vector-leaf", cited)

    def test_vector_failure_keeps_keyword_evidence(self) -> None:
        question = "LNG是什么"
        plan = _plan(question)

        def broken(text: str, limit: int = 5) -> list[dict[str, object]]:
            raise RuntimeError("milvus down")

        outcome = PlanExecutor(
            keyword_search=lambda text, limit=5: [
                leaf(leaf_type="definition", text="LNG是液化天然气。")
            ],
            vector_search=broken,
        ).run(plan, query=question)

        self.assertEqual(outcome.result["status"], "completed")
        self.assertFalse(outcome.vector_ok)
        self.assertEqual(outcome.result["output"]["paths_used"], ["keyword"])
        self.assertEqual(
            [item["leaf_id"] for item in outcome.result["output"]["citations"]],
            ["kb-safety-2026-000000000001"],
        )
        vector_fact = next(fact for fact in outcome.facts if fact.step_id == "d0-vector")
        self.assertEqual(vector_fact.status.value, "failed")
        self.assertEqual(vector_fact.error_code, "vector_search_failed")

    def test_empty_ontology_continues_with_remaining_paths(self) -> None:
        question = "LNG储罐的防火间距是多少？"
        plan = _plan(question)

        outcome = PlanExecutor(
            keyword_search=lambda text, limit=5: [distance_leaf()],
            vector_search=lambda text, limit=5: [],
            ontology_client=EmptyOntologyClient(),
        ).run(plan, query=question)

        ontology_fact = next(fact for fact in outcome.facts if fact.step_id == "d0-ontology")
        verify_fact = next(fact for fact in outcome.facts if fact.step_id == "d0-verify")
        self.assertNotEqual(ontology_fact.status.value, "failed")
        self.assertEqual(ontology_fact.leaf_ids, [])
        self.assertEqual(verify_fact.completed_reason, "no_leaf_ids")
        self.assertEqual(
            [item["leaf_id"] for item in outcome.result["output"]["citations"]],
            ["limit-keyword"],
        )

    def test_dependent_step_does_not_start_before_dependency_finishes(self) -> None:
        question = "LNG是什么"
        plan = TaskPlan(
            plan_id="plan-dependency",
            plan_source=PlanSource.LLM,
            goal="依赖顺序",
            route="knowledge",
            steps=[
                PlanStep(
                    step_id="s1",
                    demand_index=0,
                    step_type=StepType.KNOWLEDGE,
                    action="search_keywords",
                    path="relation",
                    query=question,
                ),
                PlanStep(
                    step_id="s2",
                    demand_index=0,
                    step_type=StepType.KNOWLEDGE,
                    action="verify_and_fetch",
                    path="relation",
                    depends_on=["s1"],
                ),
            ],
            constraints=PlanConstraints(),
        )
        started = threading.Event()
        release = threading.Event()
        calls: list[str] = []
        lock = threading.Lock()

        def keyword(text: str, limit: int = 5) -> list[dict[str, object]]:
            with lock:
                calls.append("keyword")
            started.set()
            release.wait(2)
            return [leaf()]

        def fetch(leaf_ids: list[str]) -> dict[str, dict[str, object]]:
            with lock:
                calls.append("fetch")
            return {}

        captured: dict[str, object] = {}

        def execute() -> None:
            captured["outcome"] = PlanExecutor(
                keyword_search=keyword,
                fetch_leaves_fn=fetch,
            ).run(plan, query=question)

        worker = threading.Thread(target=execute)
        worker.start()
        self.assertTrue(started.wait(2))
        with lock:
            self.assertEqual(calls, ["keyword"])
        release.set()
        worker.join(2)
        self.assertFalse(worker.is_alive())
        with lock:
            self.assertEqual(calls, ["keyword", "fetch"])
        self.assertEqual(captured["outcome"].result["status"], "completed")

    def test_progress_events_replay_in_a_stable_order(self) -> None:
        question = "LNG是什么"
        plan = _plan(question)
        question_plan = understand_question(question)

        def run_once() -> list[tuple[str, str, int]]:
            published: list[dict] = []
            reporter = PublishingL1Reporter(published.append)
            reporter.bind_plan(question_plan)
            PlanExecutor(
                keyword_search=lambda text, limit=5: [
                    leaf(leaf_type="definition", text="LNG是液化天然气。")
                ],
                vector_search=lambda text, limit=5: [
                    leaf(
                        leaf_id="vector-leaf",
                        leaf_type="definition",
                        path="vector",
                        score=0.9,
                        text="液化天然气简称LNG。",
                    )
                ],
                reporter=reporter,
            ).run(plan, query=question)
            rows: list[tuple[str, str, int]] = []
            for item in published:
                if item.get("schema") != "lng.local.task_progress/v0":
                    continue
                progress = item.get("progress") or {}
                rows.append(
                    (
                        str(progress.get("link") or ""),
                        str(progress.get("milestone") or ""),
                        int(progress.get("percent") or 0),
                    )
                )
            return rows

        first = run_once()
        second = run_once()
        self.assertEqual(first, second)
        milestones = [milestone for link, milestone, _ in first if link == "retrieve"]
        self.assertEqual(
            milestones,
            ["关键词检索进行中", "向量检索进行中", "关键词检索已完成", "关键词与向量检索已完成"],
        )
        percents = [percent for _, _, percent in first]
        self.assertEqual(percents, sorted(percents))

    def test_execution_facts_do_not_keep_credentials(self) -> None:
        question = "LNG是什么"
        plan = TaskPlan(
            plan_id="plan-secret",
            plan_source=PlanSource.LLM,
            goal="脱敏",
            route="knowledge",
            steps=[
                PlanStep(
                    step_id="s1",
                    demand_index=0,
                    step_type=StepType.KNOWLEDGE,
                    action="search_keywords",
                    path="relation",
                    query="LNG password=secret123 api_key=abc",
                )
            ],
            constraints=PlanConstraints(),
        )

        outcome = PlanExecutor(
            keyword_search=lambda text, limit=5: [leaf()],
        ).run(plan, query=question)

        fact = outcome.facts[0]
        self.assertNotIn("secret123", fact.query)
        self.assertNotIn("abc", fact.query)
        self.assertIn("[REDACTED]", fact.query)
        self.assertNotIn("secret123", str(outcome.facts))

    def test_action_path_mismatch_is_rejected(self) -> None:
        plan = TaskPlan(
            plan_id="plan-mismatch",
            plan_source=PlanSource.LLM,
            goal="路径错配",
            route="knowledge",
            steps=[
                PlanStep(
                    step_id="s1",
                    demand_index=0,
                    step_type=StepType.KNOWLEDGE,
                    action="search_keywords",
                    path="vector",
                )
            ],
            constraints=PlanConstraints(),
        )

        with self.assertRaises(UnsupportedPlanStep):
            PlanExecutor().run(plan, query="LNG是什么")


class AnswerQuestionExecutorTest(unittest.TestCase):
    def test_enabled_executor_runs_plan_after_publishing_it(self) -> None:
        question = "LNG是什么"
        published: list[dict] = []
        reporter = PublishingL1Reporter(published.append)
        runner = PlanExecutor(
            keyword_search=lambda text, limit=5: [
                leaf(leaf_type="definition", text="LNG是液化天然气。")
            ],
            vector_search=lambda text, limit=5: [],
            reporter=reporter,
        )

        result = answer_question(
            question,
            l1=reporter,
            l2_planner=_PlannerDouble(),
            l2_settings=_settings(),
            l2_executor=runner,
        )

        self.assertEqual(result["status"], "completed")
        self.assertEqual(published[0]["output"]["kind"], "task_plan")
        self.assertEqual(published[1]["schema"], "lng.local.task_path/v0")
        self.assertTrue(
            any(item.get("schema") == "lng.local.task_progress/v0" for item in published[2:])
        )
        self.assertEqual(
            [item["leaf_id"] for item in result["output"]["citations"]],
            ["kb-safety-2026-000000000001"],
        )

    def test_executor_exception_falls_back_to_the_l1_graph(self) -> None:
        question = "LNG是什么"
        published: list[dict] = []
        fallback = {
            "status": "completed",
            "speech": "L1 回答。",
            "output": {"answer_status": "answered", "citations": []},
            "cards": [],
        }

        def broken_executor(*_args, **_kwargs):
            raise RuntimeError("executor bug")

        with patch("app.query._invoke_graph", return_value=fallback) as invoke:
            result = answer_question(
                question,
                l1=PublishingL1Reporter(published.append),
                l2_planner=_PlannerDouble(),
                l2_settings=_settings(),
                l2_executor=broken_executor,
            )

        self.assertEqual(result["speech"], "L1 回答。")
        invoke.assert_called_once()
        self.assertEqual(published[0]["output"]["kind"], "task_plan")

    def test_executor_disabled_keeps_the_l1_graph(self) -> None:
        question = "LNG是什么"
        calls: list[str] = []
        fallback = {
            "status": "completed",
            "speech": "L1 回答。",
            "output": {"answer_status": "answered", "citations": []},
            "cards": [],
        }

        def executor_double(*_args, **_kwargs):
            calls.append("executor")
            raise AssertionError("executor must not run")

        with patch("app.query._invoke_graph", return_value=fallback) as invoke:
            answer_question(
                question,
                l2_planner=_PlannerDouble(),
                l2_settings=_settings(l2_executor_enabled=False),
                l2_executor=executor_double,
            )

        self.assertEqual(calls, [])
        invoke.assert_called_once()

    def test_compound_question_stays_on_the_l1_path(self) -> None:
        question = "什么是LNG；什么是BOG？"
        self.assertEqual(len(understand_question(question).demands), 2)
        calls: list[str] = []
        fallback = {
            "status": "completed",
            "speech": "分别回答。",
            "output": {"answer_status": "answered", "citations": []},
            "cards": [],
        }

        def executor_double(*_args, **_kwargs):
            calls.append("executor")
            raise AssertionError("Gate D does not execute compound plans")

        with patch("app.query._answer_compound", return_value=fallback) as compound:
            result = answer_question(
                question,
                l2_planner=_PlannerDouble(),
                l2_settings=_settings(),
                l2_executor=executor_double,
            )

        self.assertEqual(result["speech"], "分别回答。")
        self.assertEqual(calls, [])
        compound.assert_called_once()


if __name__ == "__main__":
    unittest.main()

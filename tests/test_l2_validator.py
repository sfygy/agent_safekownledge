"""Gate L2-B fixed samples for the plan Validator."""

from __future__ import annotations

import copy
import unittest

from app.l2.models import PlanSource
from app.l2.validator import (
    PlanValidationError,
    build_rule_fallback_plan,
    check_plan,
    parse_task_plan,
    validate_or_fallback,
)
from app.question_pipeline import Demand, PathDecision, QuestionPlan


def _question_plan(*, compound: bool = False, path1: bool = False) -> QuestionPlan:
    demands = [
        Demand(
            text="储罐区安全检查",
            question_type="条款规定类",
            paths=PathDecision(path1=path1, path2=True, path3=True, path3_mode="recall_only"),
        )
    ]
    if compound:
        demands.append(
            Demand(
                text="谁负责审批",
                question_type="职责归属类",
                paths=PathDecision(path1=path1, path2=True, path3=True, path3_mode="optional"),
            )
        )
    return QuestionPlan("knowledge", tuple(demands))


def _step(
    step_id: str,
    *,
    action: str = "search_keywords",
    path: str | None = "relation",
    demand_index: int | None = 0,
    depends_on: list[str] | None = None,
    evidence_mode: str | None = None,
) -> dict:
    value = {
        "step_id": step_id,
        "demand_index": demand_index,
        "step_type": "control" if path is None else "knowledge",
        "action": action,
        "path": path,
        "query": "储罐区安全检查" if path is not None and action != "verify_and_fetch" else "",
        "depends_on": depends_on or [],
        "required": True,
    }
    if evidence_mode is not None:
        value["evidence_mode"] = evidence_mode
    return value


def _base(*steps: dict, required_paths: list[str] | None = None) -> dict:
    return {
        "schema": "lng.local.task_plan/v1",
        "plan_id": "plan-test",
        "plan_source": "llm",
        "route": "knowledge",
        "goal": "储罐区安全检查",
        "steps": list(steps),
        "constraints": {
            "required_paths": required_paths or ["relation", "vector"],
            "max_citations": 5,
            "replan_budget": 1,
        },
    }


def _complete_steps() -> tuple[dict, ...]:
    return (
        _step("s1"),
        _step("s2", action="search_vectors", path="vector", evidence_mode="recall_only"),
        _step("merge", action="merge_evidence", path=None, demand_index=None, depends_on=["s1", "s2"]),
        _step("answer", action="generate_answer", path=None, demand_index=None, depends_on=["merge"]),
    )


class L2ValidatorTest(unittest.TestCase):
    def test_single_question_fixed_json_is_valid(self) -> None:
        plan = parse_task_plan(
            _base(*_complete_steps()),
            question_plan=_question_plan(),
        )
        self.assertEqual(plan.plan_id, "plan-test")
        self.assertEqual(plan.steps[-1].action, "generate_answer")

    def test_compound_question_tracks_each_demand(self) -> None:
        steps = list(_complete_steps())
        steps.insert(
            2,
            _step("d1-relation", demand_index=1, action="search_keywords", path="relation"),
        )
        steps.insert(
            3,
            _step("d1-vector", demand_index=1, action="search_vectors", path="vector", evidence_mode="optional"),
        )
        steps[-2]["depends_on"] = ["s1", "s2", "d1-relation", "d1-vector"]
        plan = parse_task_plan(_base(*steps), question_plan=_question_plan(compound=True))
        self.assertEqual({step.demand_index for step in plan.steps if step.step_type == "knowledge"}, {0, 1})

    def test_missing_required_path_is_rejected(self) -> None:
        raw = _base(_step("s1"))
        check = check_plan(raw, question_plan=_question_plan())
        self.assertFalse(check.valid)
        self.assertIn("required_path_missing", {issue.code for issue in check.errors})

    def test_replan_count_does_not_allow_partial_initial_plan(self) -> None:
        raw = _base(_step("s1"))
        raw["constraints"]["replan_count"] = 1

        with self.assertRaises(PlanValidationError) as caught:
            parse_task_plan(raw, question_plan=_question_plan())

        self.assertEqual(caught.exception.code, "required_path_missing")
        partial = parse_task_plan(raw, question_plan=_question_plan(), partial=True)
        self.assertEqual(partial.constraints.replan_count, 1)

    def test_cycle_is_rejected_before_execution(self) -> None:
        first = _step("s1", depends_on=["s2"])
        second = _step("s2", action="search_vectors", path="vector", depends_on=["s1"])
        check = check_plan(_base(first, second), question_plan=_question_plan())
        self.assertFalse(check.valid)
        self.assertIn("cycle", {issue.code for issue in check.errors})

    def test_illegal_action_is_rejected(self) -> None:
        raw = _base(
            _step("s1", action="run_sql", path="relation"),
            _step("s2", action="search_vectors", path="vector", evidence_mode="recall_only"),
        )
        check = check_plan(raw, question_plan=_question_plan())
        self.assertFalse(check.valid)
        self.assertIn("illegal_action", {issue.code for issue in check.errors})

    def test_over_budget_plan_is_rejected(self) -> None:
        relation_steps = [_step(f"r{i}") for i in range(9)]
        relation_steps.append(_step("vector", action="search_vectors", path="vector", evidence_mode="recall_only"))
        check = check_plan(_base(*relation_steps), question_plan=_question_plan())
        self.assertFalse(check.valid)
        self.assertIn("step_budget_exceeded", {issue.code for issue in check.errors})

    def test_path_one_cannot_be_added_when_question_plan_disables_it(self) -> None:
        raw = _base(
            _step("ontology", action="align_and_traverse", path="ontology"),
            _step("relation"),
            _step("vector", action="search_vectors", path="vector", evidence_mode="recall_only"),
        )
        check = check_plan(raw, question_plan=_question_plan(path1=False))
        self.assertFalse(check.valid)
        self.assertIn("path_not_allowed", {issue.code for issue in check.errors})

    def test_rule_fallback_is_valid_and_marks_source(self) -> None:
        question_plan = _question_plan(path1=True)
        fallback = build_rule_fallback_plan(question_plan, fallback_reason="planner_timeout")
        check = check_plan(fallback, question_plan=question_plan)
        self.assertTrue(check.valid, check.errors)
        self.assertEqual(fallback.plan_source, PlanSource.RULE_FALLBACK)
        self.assertEqual(fallback.fallback_reason, "planner_timeout")
        self.assertEqual(fallback.steps[-1].action, "generate_answer")

    def test_compound_rule_fallback_trims_optional_steps_to_task_budget(self) -> None:
        demands = tuple(
            Demand(
                text=f"子问题 {index}",
                question_type="条款规定类",
                paths=PathDecision(path1=True, path2=True, path3=True, path3_mode="recall_only"),
            )
            for index in range(4)
        )
        question_plan = QuestionPlan("knowledge", demands)

        fallback = build_rule_fallback_plan(question_plan)
        check = check_plan(fallback, question_plan=question_plan)

        self.assertTrue(check.valid, check.errors)
        self.assertLessEqual(len(fallback.steps), 16)
        self.assertNotIn("verify_and_fetch", {step.action for step in fallback.steps})

    def test_rule_fallback_reports_impossible_task_budget(self) -> None:
        with self.assertRaises(PlanValidationError) as caught:
            build_rule_fallback_plan(
                _question_plan(),
                max_steps_per_task=2,
            )

        self.assertEqual(caught.exception.code, "fallback_budget_exceeded")

    def test_rule_fallback_bounds_long_artifact_text(self) -> None:
        fallback = build_rule_fallback_plan(
            _question_plan(),
            goal="x" * 5001,
        )

        self.assertEqual(len(fallback.goal), 4000)

    def test_invalid_json_falls_back_without_reaching_executor(self) -> None:
        fallback, issues = validate_or_fallback(
            "{invalid",
            _question_plan(),
            fallback_reason="planner_invalid_json",
        )
        self.assertEqual(fallback.plan_source, PlanSource.RULE_FALLBACK)
        self.assertEqual(fallback.fallback_reason, "planner_invalid_json")
        self.assertEqual(issues[0].code, "invalid_json")

    def test_secret_fields_are_removed_from_artifact_payload(self) -> None:
        raw = _base(*_complete_steps())
        raw["api_key"] = "should be rejected"
        check = check_plan(raw, question_plan=_question_plan())
        self.assertFalse(check.valid)
        self.assertIn("schema_invalid", {issue.code for issue in check.errors})

    def test_question_type_and_evidence_mode_cannot_override_question_plan(self) -> None:
        raw = _base(
            {
                **_step("relation"),
                "evidence_mode": "required",
            },
            _step("vector", action="search_vectors", path="vector", evidence_mode="recall_only"),
        )
        raw["question_type"] = "案例经验类"
        check = check_plan(raw, question_plan=_question_plan())
        codes = {issue.code for issue in check.errors}
        self.assertFalse(check.valid)
        self.assertIn("question_type_override", codes)
        self.assertIn("evidence_mode_invalid", codes)

    def test_plan_cannot_raise_execution_budgets(self) -> None:
        raw = _base(*_complete_steps())
        raw["constraints"].update(
            {
                "replan_budget": 2,
                "retrieve_parallelism": 3,
                "planner_attempts": 2,
            }
        )
        check = check_plan(raw, question_plan=_question_plan())
        self.assertFalse(check.valid)
        self.assertEqual(
            {issue.code for issue in check.errors},
            {"budget_override"},
        )


if __name__ == "__main__":
    unittest.main()

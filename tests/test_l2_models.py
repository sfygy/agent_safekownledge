"""Gate L2-A contract models and the existing Worker artifact envelope."""

from __future__ import annotations

import unittest

from app.l2.models import (
    EXECUTION_FACT_SCHEMA,
    TASK_PLAN_SCHEMA,
    ExecutionFact,
    ExecutionFactStatus,
    PlanConstraints,
    PlanSource,
    PlanStep,
    StepState,
    StepType,
    TaskPlan,
    task_plan_artifact_payload,
    task_plan_payload,
)
from app.l2.validator import parse_task_plan


def _plan() -> TaskPlan:
    return TaskPlan(
        plan_id="plan-01",
        plan_source=PlanSource.LLM,
        goal="整理储罐区安全检查要求",
        route="knowledge",
        question_type="条款规定类",
        steps=[
            PlanStep(
                step_id="s1",
                demand_index=0,
                step_type=StepType.KNOWLEDGE,
                action="search_keywords",
                path="relation",
                query="储罐区安全检查",
                required=True,
            ),
            PlanStep(
                step_id="s2",
                demand_index=0,
                step_type=StepType.KNOWLEDGE,
                action="search_vectors",
                path="vector",
                query="储罐区安全检查",
                required=True,
            ),
            PlanStep(
                step_id="merge",
                step_type=StepType.CONTROL,
                action="merge_evidence",
                depends_on=["s1", "s2"],
            ),
            PlanStep(
                step_id="answer",
                step_type=StepType.CONTROL,
                action="generate_answer",
                depends_on=["merge"],
            ),
        ],
        constraints=PlanConstraints(required_paths=["relation", "vector"]),
    )


class L2ModelTest(unittest.TestCase):
    def test_plan_contract_and_wire_payload(self) -> None:
        plan = _plan()
        self.assertEqual(plan.schema, TASK_PLAN_SCHEMA)
        self.assertEqual(plan.steps[0].state, StepState.PENDING)
        self.assertEqual(plan.steps[0].id, "s1")
        payload = task_plan_payload(plan)
        self.assertEqual(payload["schema"], TASK_PLAN_SCHEMA)
        self.assertEqual(payload["kind"], "task_plan")
        self.assertEqual(payload["plan_source"], "llm")
        self.assertEqual(parse_task_plan(payload).plan_id, "plan-01")

    def test_worker_artifact_reuses_existing_envelope(self) -> None:
        artifact = task_plan_artifact_payload(_plan())
        self.assertEqual(artifact["schema"], "lng.station.worker.output/v1")
        self.assertEqual(artifact["status"], "task_path")
        self.assertEqual(artifact["output"]["kind"], "task_plan")
        self.assertEqual(artifact["progress"]["link"], "plan")
        self.assertEqual(parse_task_plan(artifact).plan_id, "plan-01")

    def test_execution_fact_is_redacted_and_versioned(self) -> None:
        fact = ExecutionFact(
            step_id="s1",
            demand_index=0,
            path="relation",
            status=ExecutionFactStatus.DONE,
            leaf_ids=["leaf-1"],
            query="Bearer should-never-be-stored secret-token",
        )
        self.assertEqual(fact.schema, EXECUTION_FACT_SCHEMA)
        self.assertEqual(fact.hit_leaf_ids, ["leaf-1"])
        self.assertNotIn("secret-token", str(task_plan_payload(_plan())))

    def test_contract_models_serialize_wire_aliases(self) -> None:
        plan = _plan()
        self.assertIn("schema", plan.model_dump())
        self.assertNotIn("schema_", plan.model_dump())

    def test_execution_fact_rejects_unknown_path(self) -> None:
        with self.assertRaises(ValueError):
            ExecutionFact(
                step_id="s1",
                path="external_tool",
                status=ExecutionFactStatus.DONE,
            )

    def test_legacy_id_key_is_readable_but_wire_name_is_step_id(self) -> None:
        step = PlanStep.model_validate(
            {
                "id": "s1",
                "demand_index": 0,
                "step_type": "knowledge",
                "action": "search_keywords",
                "path": "relation",
                "query": "问题",
            }
        )
        self.assertEqual(step.step_id, "s1")
        self.assertNotIn("id", step.model_dump())


if __name__ == "__main__":
    unittest.main()

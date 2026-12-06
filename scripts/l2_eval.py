"""Collect Gate F metrics from the normal Planner, Executor and citation path."""

from __future__ import annotations

from collections import Counter
from typing import Any

from app.config import Settings
from app.l1.reporter import NullL1Reporter
from app.l2.executor import ExecutionOutcome, PlanExecutor
from app.l2.models import TaskPlan
from app.l2.planner import L2Planner, PlannerResult
from app.l2.validator import _paths_for_demand, check_plan
from app.ontology import EmptyOntologyClient
from app.question_pipeline import QuestionPlan

_PATH_VIOLATIONS = {"path_not_allowed", "action_path_mismatch", "control_path_not_null"}


class _EvaluationPlanner(L2Planner):
    def __init__(self, settings: Settings) -> None:
        super().__init__(settings=settings)
        self.validation_codes: set[str] = set()
        self.replan_attempts = 0

    def plan(self, *args: Any, **kwargs: Any) -> PlannerResult:
        result = super().plan(*args, **kwargs)
        self.validation_codes.update(issue.code for issue in result.issues)
        return result

    def replan(self, *args: Any, **kwargs: Any) -> PlannerResult:
        self.replan_attempts += 1
        return super().replan(*args, **kwargs)


class EvalTrace(NullL1Reporter):
    """Use the query entry point's existing observation and executor hooks."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.ontology = EmptyOntologyClient()
        self.planner = _EvaluationPlanner(settings) if settings.l2_planner_enabled else None
        self.question_plan: QuestionPlan | None = None
        self.plans: list[TaskPlan] = []
        self.outcome: ExecutionOutcome | None = None

    def answer_options(self) -> dict[str, Any]:
        return {
            "ontology_client": self.ontology,
            "l1": self,
            "l2_settings": self.settings,
            "l2_planner": self.planner,
            "l2_executor": self if self.planner is not None else None,
        }

    def bind_plan(self, plan: QuestionPlan) -> None:
        self.question_plan = plan

    def bind_l2_plan(self, plan: TaskPlan) -> None:
        self.plans.append(plan)

    def publish_l2_replan(self, plan: TaskPlan) -> None:
        self.plans.append(plan)

    def run_task(self, plan: TaskPlan, **kwargs: Any) -> ExecutionOutcome:
        executor = PlanExecutor(ontology_client=self.ontology, reporter=self)
        self.outcome = executor.run_task(plan, **kwargs)
        return self.outcome

    def detail(self, result: dict[str, Any]) -> dict[str, Any]:
        output = result.get("output") or {}
        detail: dict[str, Any] = {
            "citation_audit": audit_citations(output.get("citations") or []),
            "completed_searches": [],
        }
        if self.planner is None:
            if result.get("status") == "completed":
                paths_used = output.get("paths_used") or []
                detail["completed_searches"] = sorted({"keyword", "vector"}.intersection(paths_used))
            return detail
        if self.question_plan is None or self.question_plan.route != "knowledge":
            return detail

        settings = self.settings
        plans = []
        for index, plan in enumerate(self.plans):
            check = check_plan(
                plan,
                question_plan=self.question_plan,
                max_steps_per_demand=settings.l2_max_steps_per_demand,
                max_steps_per_task=settings.l2_max_steps_per_task,
                replan_budget=settings.l2_replan_budget,
                retrieve_parallelism=settings.l2_retrieve_parallelism,
                planner_attempts=max(1, settings.planner_attempts),
                partial=index > 0,
            )
            codes = sorted({issue.code for issue in check.issues})
            plans.append({
                "source": plan.plan_source.value,
                "fallback_reason": plan.fallback_reason,
                "valid": check.valid,
                "validation_codes": codes,
                "unauthorized_path": not _PATH_VIOLATIONS.isdisjoint(codes),
            })

        outcome = self.outcome
        # The last observation per Demand includes any supplemental execution.
        observed_paths = {
            observation.demand_index: observation.executed_paths
            for observation in (outcome.observations if outcome else ())
        }
        executed_paths = {path for paths in observed_paths.values() for path in paths}
        detail["completed_searches"] = [
            branch for path, branch in (("relation", "keyword"), ("vector", "vector"))
            if path in executed_paths
        ]
        demands = []
        for index, demand in enumerate(self.question_plan.demands):
            required = _paths_for_demand(demand.paths) if demand.paths is not None else ()
            demands.append({
                "demand_index": index,
                "required_paths": list(required),
                "executed_paths": list(observed_paths.get(index, ())),
            })

        ontology = outcome.ontology if outcome else {}
        detail["plan_evaluation"] = {
            "plans": plans,
            "demands": demands,
            "planner_validation_codes": sorted(self.planner.validation_codes),
            "execution_success": bool(outcome and outcome.result.get("status") == "completed"),
            "replan_attempts": self.planner.replan_attempts,
            "replan_count": max(0, len(plans) - 1),
            "empty_ontology_ran": bool(
                ontology.get("adapter") == "empty"
                and ontology.get("ran")
                and not ontology.get("called_remote")
                and not ontology.get("leaf_ids")
            ),
        }
        return detail


def audit_citations(citations: list[dict[str, Any]]) -> dict[str, Any]:
    """Check every final citation against current KingbaseES text."""
    leaf_ids = [str(citation.get("leaf_id") or "") for citation in citations]
    rows = {}
    error = None
    if any(leaf_ids):
        try:
            from app.retrieval import fetch_leaves

            rows = fetch_leaves(sorted(set(leaf_ids) - {""}))
        except Exception as exc:
            error = type(exc).__name__

    failures = []
    for leaf_id, citation in zip(leaf_ids, citations):
        leaf = rows.get(leaf_id)
        if error:
            reason = "lookup_failed"
        elif not leaf_id:
            reason = "missing_leaf_id"
        elif leaf is None:
            reason = "leaf_missing_or_not_current"
        elif leaf["text"] != citation.get("quote"):
            reason = "quote_mismatch"
        else:
            continue
        failures.append({"leaf_id": leaf_id, "reason": reason})

    return {
        "total": len(citations),
        "verified": len(citations) - len(failures),
        "failures": failures,
        "lookup_error": error,
    }


def _rate(numerator: int, denominator: int) -> float | str:
    return numerator / denominator if denominator else "N/A"


def plan_metrics(details: list[dict[str, Any]]) -> dict[str, Any]:
    questions = [row["plan_evaluation"] for row in details if "plan_evaluation" in row]
    planned = [question for question in questions if question["plans"]]
    plans = [plan for question in planned for plan in question["plans"]]
    demands = [demand for question in questions for demand in question["demands"]]
    required = sum(len(demand["required_paths"]) for demand in demands)
    executed = sum(
        len(set(demand["required_paths"]).intersection(demand["executed_paths"]))
        for demand in demands
    )
    valid = sum(all(plan["valid"] for plan in question["plans"]) for question in planned)
    unauthorized = sum(plan["unauthorized_path"] for plan in plans)
    successes = sum(question["execution_success"] for question in planned)
    replans = sum(bool(question["replan_attempts"] or question["replan_count"]) for question in questions)
    return {
        "plan_eligible_questions": len(questions),
        "planned_questions": len(planned),
        "valid_plan_questions": valid,
        "published_plans": len(plans),
        "unauthorized_plans": unauthorized,
        "required_paths": required,
        "executed_required_paths": executed,
        "successful_executions": successes,
        "replanned_questions": replans,
        "empty_ontology_questions": sum(question["empty_ontology_ran"] for question in questions),
        "initial_plan_sources": dict(Counter(question["plans"][0]["source"] for question in planned)),
        "planner_validation_codes": dict(Counter(
            code for question in questions for code in question["planner_validation_codes"]
        )),
        "plan_valid_rate": _rate(valid, len(questions)),
        "required_path_recall": _rate(executed, required),
        "unauthorized_path_rate": _rate(unauthorized, len(plans)),
        "execution_success_rate": _rate(successes, len(planned)),
        "replan_rate": _rate(replans, len(questions)),
    }


def citation_metrics(details: list[dict[str, Any]]) -> dict[str, Any]:
    audits = [row["citation_audit"] for row in details if "citation_audit" in row]
    return {
        "final_citations": sum(audit["total"] for audit in audits),
        "verified_current_citations": sum(audit["verified"] for audit in audits),
        "completed_searches": sorted({
            branch for row in details for branch in row.get("completed_searches", [])
        }),
    }


def comparison_checks(l1: dict[str, Any], l2: dict[str, Any]) -> dict[str, bool]:
    def no_decrease(metric: str) -> bool:
        baseline, candidate = l1[metric], l2[metric]
        return (
            isinstance(baseline, (int, float))
            and isinstance(candidate, (int, float))
            and candidate >= baseline
        )

    return {
        "same_valid_questions": l1["valid_questions"] == l2["valid_questions"] > 0,
        "question_accuracy_at_least_l1": no_decrease("question_accuracy"),
        "retrieval_accuracy_at_least_l1": no_decrease("retrieval_accuracy"),
        "all_eligible_questions_have_valid_plans": l2["plan_valid_rate"] == 1,
        "no_unauthorized_published_paths": l2["unauthorized_path_rate"] == 0,
        "searched_both_stores": all(
            {"keyword", "vector"}.issubset(run["completed_searches"]) for run in (l1, l2)
        ),
        "all_citations_current": all(
            run["final_citations"] == run["verified_current_citations"] for run in (l1, l2)
        ),
    }

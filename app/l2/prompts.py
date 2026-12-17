"""Versioned, JSON-only Planner prompt and deterministic input shaping."""

from __future__ import annotations

import json
from typing import Any

from app.l2.models import TASK_PLAN_SCHEMA, TaskPlan, redact_sensitive
from app.l2.validator import ACTION_PATHS
from app.question_pipeline import QuestionPlan
from app.query import Preflight


PLANNER_PROMPT_VERSION = "lng.local.l2_planner_prompt/v2"
ALLOWED_PATHS = ("ontology", "relation", "vector")
ALLOWED_ACTIONS = tuple(ACTION_PATHS)


def planner_system_prompt() -> str:
    """Return the stable system prompt used by the L2 Planner."""

    return (
        "你是 LNG 安全知识问答的计划生成器。"
        "只输出一个 JSON 对象，不要输出 Markdown、解释文字或代码围栏。"
        "按 output_schema 的字段定义生成计划。顶层必须填写 plan_id、goal、steps 和 constraints。"
        f"顶层 schema 固定为 {TASK_PLAN_SCHEMA}，route 为 knowledge，plan_source 为 llm。"
        "只允许调用本体、关系库和向量库三条知识路径。"
        "不要生成 SQL、图查询、写入、通知、应急、实时查询或其他智能体调用。"
        "QuestionPlan 给出的必跑路径、问题类型、澄清和证据规则不可覆盖。"
        "单问的顶层 question_type 使用对应 Demand 的值，复合问的顶层 question_type 填 null。"
        "对每个 Demand 按 required_paths 生成对应的检索步骤。步骤的 path 按 action_paths 映射，"
        "demand_index 取该 Demand 的索引，向量步骤的 evidence_mode 等于该 Demand 的 path3_mode。"
        "检索默认使用对应 Demand 的 query，改写须保留实体、否定、数值、单位和适用条件。"
        "控制步骤使用 step_type=control、path=null 和 demand_index=null。"
        "输出 constraints 的 required_paths 取各 Demand 必跑路径的并集，预算沿用输入中的值。"
    )


def planner_request(
    query: str,
    question_plan: QuestionPlan,
    preflight: Preflight,
    *,
    ontology_pack: dict[str, Any] | None = None,
    prior_results: dict[str, Any] | None = None,
    max_steps_per_demand: int = 8,
    max_steps_per_task: int = 16,
    replan_budget: int = 1,
    retrieve_parallelism: int = 2,
    planner_attempts: int = 2,
) -> dict[str, Any]:
    """Build the minimal deterministic context sent to a Planner provider."""

    demands: list[dict[str, Any]] = []
    for index, demand in enumerate(question_plan.demands):
        paths = demand.paths
        demands.append(
            {
                "demand_index": index,
                "query": demand.text,
                "question_type": demand.question_type,
                "negation_topic": demand.negation_topic,
                "premise_tokens": list(demand.premise_tokens),
                "constraints": list(demand.constraints),
                "required_paths": _required_paths(paths),
                "path3_mode": paths.path3_mode if paths is not None else None,
            }
        )
    context = {
        "prompt_version": PLANNER_PROMPT_VERSION,
        "output_schema": TaskPlan.model_json_schema(by_alias=True),
        "action_paths": ACTION_PATHS,
        "query": query,
        "route": question_plan.route,
        "context_relation": question_plan.context_relation,
        "preflight": {
            "compound": preflight.compound,
            "negative": preflight.negative,
            "false_premise": preflight.false_premise,
            "entities": list(preflight.entities),
            "conditions": list(preflight.conditions),
            "references": list(preflight.references),
            "context_relations": list(preflight.context_relations),
            "retrieval": _retrieval_context(preflight),
        },
        "demands": demands,
        "ontology": _ontology_summary(ontology_pack),
        "prior_results": prior_results or {},
        "constraints": {
            "allowed_paths": list(ALLOWED_PATHS),
            "allowed_actions": list(ALLOWED_ACTIONS),
            "max_steps_per_demand": max_steps_per_demand,
            "max_steps_per_task": max_steps_per_task,
            "replan_budget": replan_budget,
            "retrieve_parallelism": retrieve_parallelism,
            "planner_attempts": planner_attempts,
        },
    }
    return redact_sensitive(context)


def planner_messages(request: dict[str, Any]) -> list[dict[str, str]]:
    """Serialize the request as messages for an OpenAI-compatible provider."""

    return [
        {"role": "system", "content": planner_system_prompt()},
        {
            "role": "user",
            "content": json.dumps(request, ensure_ascii=False, separators=(",", ":")),
        },
    ]


def _required_paths(decision: Any) -> list[str]:
    if decision is None:
        return []
    paths: list[str] = []
    if decision.path1:
        paths.append("ontology")
    if decision.path2:
        paths.append("relation")
    if decision.path3:
        paths.append("vector")
    return paths


def _retrieval_context(preflight: Preflight) -> dict[str, Any] | None:
    retrieval = preflight.retrieval
    if retrieval is None:
        return None
    return {
        "question_type": retrieval.question_type,
        "path1": retrieval.path1,
        "path2": retrieval.path2,
        "path3": retrieval.path3,
        "vector_is_recall_only": retrieval.vector_is_recall_only,
    }


def _ontology_summary(pack: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(pack, dict):
        return {"present": False}
    return {
        "present": True,
        "post_count": len(pack.get("posts") or []),
        "equipment_count": len(pack.get("equipment") or []),
        "leaf_id_count": len(pack.get("leaf_ids") or []),
        "object_id_count": len(pack.get("object_ids") or []),
    }

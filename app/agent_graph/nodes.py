"""Nodes before retrieval: classify, then leave scope or ask for the equipment.

``classify`` reads the local question text only; a supplied question type
does not win. A clarify or out-of-scope turn ends the graph before any
retrieval path starts.
"""

from __future__ import annotations

from typing import Any

from langchain_core.runnables import RunnableConfig

from app.agent_graph.state import AnswerState, _l1_reporter
from app.query import QueryIntent, _out_of_scope
from app.question_pipeline import clarify_result, understand_question


def classify(state: AnswerState) -> dict[str, Any]:
    """Use the local question text. A supplied question type does not win."""

    plan = understand_question(state["query"], state.get("object_ids"))
    if plan.route == "clarify":
        return {"scope": "clarify", "question_type": None, "suggest_intent": None}
    if plan.route == "emergency":
        return {"scope": "emergency", "question_type": None, "suggest_intent": "emergency"}
    if plan.route == "realtime_query":
        return {"scope": "realtime_query", "question_type": None, "suggest_intent": "realtime_query"}
    if len(plan.demands) == 1:
        return {
            "scope": "knowledge_qa",
            "question_type": plan.demands[0].question_type,
            "suggest_intent": None,
        }
    from app.query import classify_query

    intent = classify_query(state["query"])
    return {
        "scope": intent.scope,
        "question_type": intent.question_type,
        "suggest_intent": intent.suggest_intent,
    }


def route_after_classify(state: AnswerState) -> str | list[str]:
    if state.get("scope") == "clarify":
        return "need_clarify"
    if state.get("scope") == "knowledge_qa":
        return ["path_ontology", "path_keyword", "path_vector"]
    return "out_of_scope"


def need_clarify(state: AnswerState, config: RunnableConfig) -> dict[str, Any]:
    """Stop before every retrieval path and ask which equipment is meant."""

    reporter = _l1_reporter(config)
    if reporter is not None:
        reporter.on_step_start("clarify", "识别缺失信息")
    result = {"result": clarify_result(state["query"])}
    if reporter is not None:
        reporter.on_step_end("clarify", "识别缺失信息")
    return result


def out_of_scope(state: AnswerState, config: RunnableConfig) -> dict[str, Any]:
    reporter = _l1_reporter(config)
    if reporter is not None:
        reporter.on_step_start("scope", "范围判断")
    intent = QueryIntent(state["scope"], state.get("question_type"), state.get("suggest_intent"))
    result = {"result": _out_of_scope(intent)}
    if reporter is not None:
        reporter.on_step_end("scope", "范围判断")
    return result

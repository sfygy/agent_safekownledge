"""One LangGraph for a single answer inside this agent.

The graph classifies one demand, then either returns out of scope, asks for
the equipment, or runs path 1, path 2, and path 3 together. It has no
checkpointer and does not interrupt. Search callables and the ontology client
come from ``config["configurable"]``.
"""

from __future__ import annotations

from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from typing_extensions import TypedDict

from app.ontology import run_path1
from app.query import (
    MAX_CITATIONS,
    QueryIntent,
    _RECALL_FLOOR,
    _out_of_scope,
    _store_failed,
    answer_from_hits,
    filter_vector_hits,
)
from app.question_pipeline import clarify_result, understand_question


class AnswerState(TypedDict, total=False):
    query: str
    limit: int
    recall: int
    object_ids: list[str]
    scope: str
    question_type: str | None
    suggest_intent: str | None
    ontology: dict[str, Any]
    keyword_hits: list[dict[str, Any]]
    keyword_error: bool
    vector_hits: list[dict[str, Any]]
    vector_ok: bool
    result: dict[str, Any]


def _l1_reporter(config: RunnableConfig | None) -> Any:
    return _configurable(config).get("l1_reporter")


def _configurable(config: RunnableConfig | None) -> dict[str, Any]:
    if not isinstance(config, dict):
        return {}
    raw = config.get("configurable")
    if not isinstance(raw, dict):
        return {}
    return raw


def _recall_limit(state: AnswerState) -> int:
    if state.get("recall") is not None:
        return int(state["recall"])
    limit = int(state.get("limit") or MAX_CITATIONS)
    bounded = max(1, min(limit, MAX_CITATIONS))
    return max(bounded, _RECALL_FLOOR)


def _empty_ontology(client: Any) -> dict[str, Any]:
    adapter = "empty"
    called_remote = False
    if client is not None:
        name = getattr(client, "adapter_name", None)
        if name:
            adapter = str(name)
        called_remote = bool(getattr(client, "called_remote", False))
    return {
        "adapter": adapter,
        "ran": False,
        "called_remote": called_remote,
        "aligned": [],
        "leaf_ids": [],
    }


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


def path_ontology(state: AnswerState, config: RunnableConfig) -> dict[str, Any]:
    """Run path 1. An exception leaves an empty result and does not cancel the others."""

    configurable = _configurable(config)
    client = configurable.get("ontology_client")
    try:
        result = run_path1(
            state["query"],
            state.get("question_type"),
            client=client,
            ontology_pack=configurable.get("ontology_pack"),
            object_ids=state.get("object_ids"),
        )
    except Exception:
        result = _empty_ontology(client)
    return {"ontology": result}


def _keyword_search(config: RunnableConfig):
    fn = _configurable(config).get("keyword_search")
    if fn is not None:
        return fn
    from app.retrieval import search_keywords

    return search_keywords


def _vector_search(config: RunnableConfig):
    fn = _configurable(config).get("vector_search")
    if fn is not None:
        return fn
    from app.retrieval import search_vectors

    return search_vectors


def path_keyword(state: AnswerState, config: RunnableConfig) -> dict[str, Any]:
    """Path 2. A search failure is a flag; the exception text stays out of the answer."""

    reporter = _l1_reporter(config)
    if reporter is not None:
        reporter.on_parallel("keyword", "running")
    search = _keyword_search(config)
    try:
        hits = search(state["query"], limit=_recall_limit(state))
    except Exception:
        payload = {"keyword_hits": [], "keyword_error": True}
        if reporter is not None:
            reporter.on_parallel("keyword", "done")
        return payload
    if reporter is not None:
        reporter.on_parallel("keyword", "done")
    return {"keyword_hits": list(hits), "keyword_error": False}


def path_vector(state: AnswerState, config: RunnableConfig) -> dict[str, Any]:
    """Path 3. A search failure clears the hits and records that retrieval did not finish."""

    reporter = _l1_reporter(config)
    if reporter is not None:
        reporter.on_parallel("vector", "running")
    search = _vector_search(config)
    try:
        hits = search(state["query"], limit=_recall_limit(state))
    except Exception:
        payload = {"vector_hits": [], "vector_ok": False}
        if reporter is not None:
            reporter.on_parallel("vector", "done")
        return payload
    if reporter is not None:
        reporter.on_parallel("vector", "done")
    return {"vector_hits": list(hits), "vector_ok": True}


def compose(state: AnswerState, config: RunnableConfig) -> dict[str, Any]:
    """Join the three paths, apply the path 3 citation rule, then assemble the answer."""

    reporter = _l1_reporter(config)
    if reporter is not None:
        reporter.on_step_start("evidence", "证据汇总")
    intent = QueryIntent(
        state.get("scope") or "knowledge_qa",
        state.get("question_type"),
        state.get("suggest_intent"),
    )
    if state.get("keyword_error"):
        payload = {"result": _store_failed(intent)}
        if reporter is not None:
            reporter.on_step_end("evidence", "证据汇总")
        return payload

    keyword_hits = list(state.get("keyword_hits") or [])
    vector_hits = list(state.get("vector_hits") or [])
    eligible = filter_vector_hits(intent.question_type, keyword_hits, vector_hits)
    result = answer_from_hits(
        state["query"],
        keyword_hits,
        eligible,
        limit=int(state.get("limit") or MAX_CITATIONS),
        vector_ok=bool(state.get("vector_ok")),
    )
    allowed = {hit["leaf_id"] for hit in keyword_hits + eligible}
    output = result.get("output")
    if isinstance(output, dict):
        citations = output.get("citations")
        if isinstance(citations, list):
            output["citations"] = [item for item in citations if item.get("leaf_id") in allowed]
        output["ontology"] = state.get("ontology") or _empty_ontology(None)
    payload = {"result": result}
    if reporter is not None:
        reporter.on_step_end("evidence", "证据汇总")
    return payload


def build_agent_graph():
    """Compile the one-shot answer graph. No checkpointer and no interrupts."""

    graph = StateGraph(AnswerState)
    graph.add_node("classify", classify)
    graph.add_node("out_of_scope", out_of_scope)
    graph.add_node("need_clarify", need_clarify)
    graph.add_node("path_ontology", path_ontology)
    graph.add_node("path_keyword", path_keyword)
    graph.add_node("path_vector", path_vector)
    graph.add_node("compose", compose)
    graph.add_edge(START, "classify")
    graph.add_conditional_edges(
        "classify",
        route_after_classify,
        ["out_of_scope", "need_clarify", "path_ontology", "path_keyword", "path_vector"],
    )
    graph.add_edge("need_clarify", END)
    graph.add_edge(["path_ontology", "path_keyword", "path_vector"], "compose")
    graph.add_edge("out_of_scope", END)
    graph.add_edge("compose", END)
    return graph.compile()


_GRAPH = None


def get_agent_graph():
    """Return the shared compiled graph. Invocation state is not stored."""

    global _GRAPH
    if _GRAPH is None:
        _GRAPH = build_agent_graph()
    return _GRAPH

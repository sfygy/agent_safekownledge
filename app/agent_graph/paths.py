"""The three retrieval paths and the join that assembles the answer.

Search callables and the ontology client come from ``config["configurable"]``.
A search failure is a flag on the state; the exception text stays out of the
answer.
"""

from __future__ import annotations

from typing import Any

from langchain_core.runnables import RunnableConfig

from app.agent_graph.state import AnswerState, _configurable, _empty_ontology, _l1_reporter, _recall_limit
from app.ontology import run_path1
from app.query import MAX_CITATIONS, QueryIntent, _store_failed, answer_from_hits, filter_vector_hits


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
            reporter.on_parallel("keyword", "failed")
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
            reporter.on_parallel("vector", "failed")
        return payload
    if reporter is not None:
        reporter.on_parallel("vector", "done")
    return {"vector_hits": list(hits), "vector_ok": True}


def compose(state: AnswerState, config: RunnableConfig) -> dict[str, Any]:
    """Join the three paths, apply the path 3 citation rule, then assemble the answer."""

    reporter = _l1_reporter(config)
    intent = QueryIntent(
        state.get("scope") or "knowledge_qa",
        state.get("question_type"),
        state.get("suggest_intent"),
    )
    if state.get("keyword_error"):
        return {"result": _store_failed(intent)}
    if reporter is not None:
        reporter.on_step_start("evidence", "证据汇总")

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

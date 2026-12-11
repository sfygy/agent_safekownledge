"""Compile the one-shot answer graph and keep the shared instance."""

from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from app.agent_graph.nodes import classify, need_clarify, out_of_scope, route_after_classify
from app.agent_graph.paths import compose, path_keyword, path_ontology, path_vector
from app.agent_graph.state import AnswerState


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

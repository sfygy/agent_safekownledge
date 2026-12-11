"""One LangGraph for a single answer inside this agent.

The graph classifies one demand, then either returns out of scope, asks for
the equipment, or runs path 1, path 2, and path 3 together. It has no
checkpointer and does not interrupt. Search callables and the ontology client
come from ``config["configurable"]``.

``state`` holds the state and its readers, ``nodes`` the nodes before
retrieval, ``paths`` the three retrieval paths and the join, and ``graph``
the compiled instance. Node names stay importable from ``app.agent_graph``.
"""

from app.agent_graph.graph import _GRAPH, build_agent_graph, get_agent_graph
from app.agent_graph.nodes import classify, need_clarify, out_of_scope, route_after_classify
from app.agent_graph.paths import (
    _keyword_search,
    _vector_search,
    compose,
    path_keyword,
    path_ontology,
    path_vector,
)
from app.agent_graph.state import (
    AnswerState,
    _configurable,
    _empty_ontology,
    _l1_reporter,
    _recall_limit,
)

__all__ = [
    "AnswerState",
    "build_agent_graph",
    "classify",
    "compose",
    "get_agent_graph",
    "need_clarify",
    "out_of_scope",
    "path_keyword",
    "path_ontology",
    "path_vector",
    "route_after_classify",
]

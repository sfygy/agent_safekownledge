"""Entry points into the L1 answer graph.

``_invoke_graph`` runs one demand through the compiled LangGraph.
``_answer_without_l2_plan`` and ``_l1_after_executor_failure`` pick the
compound or the single-question entry. ``_invoke_graph`` and
``_answer_compound`` are resolved on the package at call time, so a caller
can replace either without reaching into this module.
"""

from __future__ import annotations

from typing import Any

from app.query.composer import _store_failed
from app.query.intent import classify_query
from app.query.l2_abort import _raise_if_l2_aborted


def _object_ids(values: list[str] | None) -> tuple[str, ...]:
    if not values:
        return ()
    return tuple(item.strip() for item in values if isinstance(item, str) and item.strip())


def _invoke_graph(
    query: str,
    *,
    limit: int,
    recall: int,
    keyword_search: Any,
    vector_search: Any,
    ontology_client: Any,
    ontology_pack: dict[str, Any] | None,
    object_ids: list[str] | None,
    l1: Any = None,
) -> dict[str, Any]:
    from app.agent_graph import get_agent_graph

    final = get_agent_graph().invoke(
        {
            "query": query,
            "limit": limit,
            "recall": recall,
            "object_ids": list(_object_ids(object_ids)),
        },
        config={
            "configurable": {
                "keyword_search": keyword_search,
                "vector_search": vector_search,
                "ontology_client": ontology_client,
                "ontology_pack": ontology_pack,
                "object_ids": list(_object_ids(object_ids)),
                "l1_reporter": l1,
            }
        },
    )
    result = final["result"]
    return result if isinstance(result, dict) else _store_failed(classify_query(query))


def _answer_without_l2_plan(
    query: str,
    question_plan: Any,
    *,
    limit: int,
    recall: int,
    keyword_search: Any,
    vector_search: Any,
    ontology_client: Any,
    ontology_pack: dict[str, Any] | None,
    object_ids: list[str] | None,
    l1: Any,
) -> dict[str, Any]:
    """Run the existing compound or single-question path with no L2 executor."""

    from app.query import _answer_compound, _invoke_graph

    if question_plan.route == "knowledge" and len(question_plan.demands) > 1:
        return _answer_compound(
            question_plan,
            limit=limit,
            recall=recall,
            keyword_search=keyword_search,
            vector_search=vector_search,
            ontology_client=ontology_client,
            ontology_pack=ontology_pack,
            object_ids=object_ids,
            l1=l1,
        )
    return _invoke_graph(
        query,
        limit=limit,
        recall=recall,
        keyword_search=keyword_search,
        vector_search=vector_search,
        ontology_client=ontology_client,
        ontology_pack=ontology_pack,
        object_ids=object_ids,
        l1=l1,
    )


def _l1_after_executor_failure(
    query: str,
    question_plan: Any,
    *,
    limit: int,
    recall: int,
    keyword_search: Any,
    vector_search: Any,
    ontology_client: Any,
    ontology_pack: dict[str, Any] | None,
    object_ids: list[str] | None,
    l1: Any,
) -> dict[str, Any]:
    """Enter the existing L1 graph after the L2 executor cannot continue."""

    from app.query import _answer_compound, _invoke_graph

    _raise_if_l2_aborted(l1)
    if question_plan is not None and len(question_plan.demands) > 1:
        return _answer_compound(
            question_plan,
            limit=limit,
            recall=recall,
            keyword_search=keyword_search,
            vector_search=vector_search,
            ontology_client=ontology_client,
            ontology_pack=ontology_pack,
            object_ids=object_ids,
            l1=l1,
        )
    return _invoke_graph(
        query,
        limit=limit,
        recall=recall,
        keyword_search=keyword_search,
        vector_search=vector_search,
        ontology_client=ontology_client,
        ontology_pack=ontology_pack,
        object_ids=object_ids,
        l1=l1,
    )

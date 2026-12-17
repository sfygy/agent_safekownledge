"""The answer entry: read the question, pick the L2 or L1 path, finish the answer.

``answer_question`` runs the six reading steps, then searches only the
demands that still need evidence. ``recall_limit`` overrides the internal
keyword/vector recall size. The default keeps ``max(min(limit, 5), _RECALL_FLOOR)``.
Eval scripts pass 8/12/15 explicitly; production callers omit it.
"""

from __future__ import annotations

import logging
from typing import Any

from app.query.composer import _prepend_premise
from app.query.context import contextualize_question
from app.query.graph_bridge import _answer_without_l2_plan
from app.query.intent import classify_query
from app.query.l2_attempts import _answer_knowledge_with_l2_attempts, _l2_planner_enabled
from app.query.mock_qa import load_mock_qa
from app.query.rules import _RECALL_FLOOR, MAX_CITATIONS

logger = logging.getLogger(__name__)


def _resolve_l2_settings(settings: Any) -> Any:
    """Read the process settings once per request instead of once per helper."""

    if settings is not None:
        return settings
    try:
        from app.config import load_settings

        return load_settings()
    except Exception:
        logger.warning("L2 settings could not be loaded", exc_info=True)
        return None


def answer_question(
    query: str,
    *,
    limit: int = 5,
    recall_limit: int | None = None,
    keyword_search: Any = None,
    vector_search: Any = None,
    ontology_client: Any = None,
    ontology_pack: dict[str, Any] | None = None,
    object_ids: list[str] | None = None,
    conclude: Any = None,
    l1: Any = None,
    l2_planner: Any = None,
    l2_settings: Any = None,
    l2_executor: Any = None,
    prior_turn: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run the six reading steps, then search only the demands that still need evidence.

    ``recall_limit`` overrides the internal keyword/vector recall size. The
    default keeps ``max(min(limit, 5), _RECALL_FLOOR)``. Eval scripts pass
    8/12/15 explicitly; production callers omit it.
    """

    demo = load_mock_qa()
    if demo.enabled:
        return demo.answer(query, prior_turn)

    from app.l1.reporter import reporter_or_null
    from app.question_pipeline import understand_question

    if classify_query(query).scope == "knowledge_qa":
        query = contextualize_question(query, prior_turn)
    bounded = max(1, min(limit, MAX_CITATIONS))
    if recall_limit is None:
        recall = max(bounded, _RECALL_FLOOR)
    else:
        recall = max(1, int(recall_limit))
    plan = understand_question(query, object_ids, ontology_pack)
    reporter = reporter_or_null(l1)
    l2_config = _resolve_l2_settings(l2_settings)
    if plan.route == "knowledge" and _l2_planner_enabled(l2_config):
        result = _answer_knowledge_with_l2_attempts(
            query,
            plan,
            limit=bounded,
            recall=recall,
            keyword_search=keyword_search,
            vector_search=vector_search,
            ontology_client=ontology_client,
            ontology_pack=ontology_pack,
            object_ids=object_ids,
            l1=l1,
            reporter=reporter,
            planner=l2_planner,
            settings=l2_config,
            executor=l2_executor,
        )
    else:
        reporter.bind_plan(plan)
        result = _answer_without_l2_plan(
            query,
            plan,
            limit=bounded,
            recall=recall,
            keyword_search=keyword_search,
            vector_search=vector_search,
            ontology_client=ontology_client,
            ontology_pack=ontology_pack,
            object_ids=object_ids,
            l1=l1,
        )
    answer_started = False
    if conclude is not None:
        from app.conclude import attach_conclusion

        result = attach_conclusion(result, query, conclude)
    if (
        l1 is not None
        and plan.route == "knowledge"
        and result.get("status") == "completed"
        and isinstance(result.get("output"), dict)
    ):
        l1.on_step_start("answer", "答案生成")
        answer_started = True
    result = _prepend_premise(result, query)
    if l1 is not None and answer_started:
        l1.on_step_end("answer", "答案生成")
    return result

"""The graph state and the small helpers every node reads from it."""

from __future__ import annotations

from typing import Any

from langchain_core.runnables import RunnableConfig
from typing_extensions import TypedDict

from app.query import MAX_CITATIONS, _RECALL_FLOOR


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


def _configurable(config: RunnableConfig | None) -> dict[str, Any]:
    if not isinstance(config, dict):
        return {}
    raw = config.get("configurable")
    if not isinstance(raw, dict):
        return {}
    return raw


def _l1_reporter(config: RunnableConfig | None) -> Any:
    return _configurable(config).get("l1_reporter")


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

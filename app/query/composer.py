"""Assemble the worker response from hits that already came from KingbaseES.

The speech is composed from the chosen quotes only; ``unquoted_residue``
is the grounding self-check that turns an answer with unquoted text into a
not-found answer. Fixed responses cover out-of-scope, not-found, and
store-failure turns.
"""

from __future__ import annotations

from typing import Any

from app.citations import _citation, compose_speech, find_conflicts, unquoted_residue
from app.query.intent import QueryIntent, _compact, classify_query
from app.query.ranking import merge_hits
from app.query.rules import _OUT_OF_SCOPE_SPEECH
from app.query.selection import get_last_select_diagnostics, select_citations


def _empty_output(question_type: str | None, paths_used: list[str], suggest_intent: str | None) -> dict[str, Any]:
    return {
        "answer_status": "not_found",
        "question_type": question_type,
        "paths_used": paths_used,
        "citations": [],
        "conflicts": [],
        "suggest_intent": suggest_intent,
    }


def _not_found_speech(question_type: str | None) -> str:
    if question_type == "案例经验类":
        return "库中没有对应案例。"
    if question_type == "概念原理类":
        return "库中无定义。"
    return "库中没有找到与该问题对应的现行条款。"


def _completed(speech: str, output: dict[str, Any]) -> dict[str, Any]:
    return {"status": "completed", "speech": speech, "output": output, "cards": []}


def answer_from_hits(
    query: str,
    keyword_hits: list[dict[str, Any]],
    vector_hits: list[dict[str, Any]],
    *,
    limit: int = 5,
    vector_ok: bool = True,
) -> dict[str, Any]:
    """Build the worker response from hits that already came from KingbaseES."""

    intent = classify_query(query)
    if intent.scope != "knowledge_qa":
        return _out_of_scope(intent)

    paths_used = ["keyword"]
    if vector_ok:
        paths_used.append("vector")
    merged = merge_hits(keyword_hits, vector_hits)
    chosen = select_citations(merged, intent.question_type or "条款规定类", limit, query)
    # Copy into the result so callers outside this execution context (LangGraph
    # worker threads, ThreadPoolExecutor) still see the snapshot.
    selection_diagnostics = get_last_select_diagnostics()
    if not chosen:
        output = _empty_output(intent.question_type, paths_used, None)
        output["selection_diagnostics"] = selection_diagnostics
        # Do not claim "no prohibition/exemption" when the pool had no shall_not;
        # empty-pool fallback already restored ordinary leaves when possible.
        speech = _not_found_speech(intent.question_type)
        return _completed(speech, output)

    conflicts = find_conflicts(chosen)
    speech = compose_speech(chosen, conflicts)
    quotes = [hit["text"] for hit in chosen]
    if unquoted_residue(speech, quotes):
        output = _empty_output(intent.question_type, paths_used, None)
        output["selection_diagnostics"] = selection_diagnostics
        return _completed(_not_found_speech(intent.question_type), output)

    output = {
        "answer_status": "conflict" if conflicts else "answered",
        "question_type": intent.question_type,
        "paths_used": paths_used,
        "citations": [_citation(hit) for hit in chosen],
        "conflicts": conflicts,
        "suggest_intent": None,
        "selection_diagnostics": selection_diagnostics,
    }
    return _completed(speech, output)


def out_of_scope_result(query: str) -> dict[str, Any]:
    """Return the fixed out-of-scope response without searching."""

    return _out_of_scope(classify_query(query))


def not_found_result(question_type: str | None) -> dict[str, Any]:
    """Return a fixed not-found response with no citations."""

    output = _empty_output(question_type, [], None)
    return _completed(_not_found_speech(question_type), output)


def _out_of_scope(intent: QueryIntent) -> dict[str, Any]:
    speech = _OUT_OF_SCOPE_SPEECH.get(intent.scope, "本轮问题超出安全知识问答范围。")
    output = _empty_output(None, [], intent.suggest_intent)
    output["answer_status"] = "out_of_scope"
    return _completed(speech, output)


def _store_failed(intent: QueryIntent) -> dict[str, Any]:
    output = _empty_output(intent.question_type, [], None)
    output["error"] = "kingbase_unavailable"
    return {
        "status": "failed",
        "speech": "知识库暂时不可用。",
        "output": output,
        "cards": [],
    }


def _prepend_premise(result: dict[str, Any], query: str) -> dict[str, Any]:
    """Put a missing-premise sentence ahead of the conclusion and the quotes."""

    if result.get("status") != "completed":
        return result
    output = result.get("output")
    if not isinstance(output, dict):
        return result
    citations = output.get("citations")
    if not isinstance(citations, list) or not citations:
        return result
    from app.question_pipeline import special_reading

    reading = special_reading(query)
    if not reading.premise_tokens:
        return result
    quotes = _compact("".join(str(item.get("quote") or "") for item in citations if isinstance(item, dict)))
    missing = [token for token in reading.premise_tokens if token not in quotes]
    if not missing:
        return result
    lines = [f"问句里的「{token}」在现行原文中没有出处。" for token in missing]
    updated = dict(result)
    updated["speech"] = "\n".join(lines) + "\n\n" + str(result.get("speech") or "")
    return updated

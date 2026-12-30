"""A compound question: run each demand on its own, then keep one ordered answer.

``_answer_compound`` searches every demand through the L1 graph and stops at
the first failed part. ``_merge_compound_parts`` applies the citation
allocation in ``parts`` and reports what each demand kept.
"""

from __future__ import annotations

from typing import Any

from app.citation_fields import position
from app.query.composer import _completed
from app.query.parts import _allocate_citations, _citation_rows, _merge_ontology


def _speech_for_kept(part: dict[str, Any], kept_ids: list[str]) -> str:
    output = part.get("output") if isinstance(part.get("output"), dict) else {}
    citations = output.get("citations") if isinstance(output.get("citations"), list) else []
    kept = [item for item in citations if isinstance(item, dict) and item.get("leaf_id") in kept_ids]
    if not kept:
        return ""
    if len(kept) == len(citations):
        return str(part.get("speech") or "")
    blocks = [f"{item.get('quote') or ''}\n出处：《{item.get('doc_name') or ''}》{position(item)}。" for item in kept]
    return "\n\n".join(blocks)


def _answer_compound(
    plan: Any,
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
    """Run each demand on its own, then keep one ordered answer."""

    from app.query import _invoke_graph

    parts: list[dict[str, Any]] = []
    for index, demand in enumerate(plan.demands):
        step_id = f"sub_retrieve:{index}"
        if l1 is not None:
            l1.on_step_start(step_id, f"子问检索 · {demand.text.strip()[:24]}")
        part = _invoke_graph(
            demand.text,
            limit=limit,
            recall=recall,
            keyword_search=keyword_search,
            vector_search=vector_search,
            ontology_client=ontology_client,
            ontology_pack=ontology_pack,
            object_ids=object_ids,
            l1=None,
        )
        if part.get("status") == "failed":
            return part
        parts.append(part)
        if l1 is not None:
            l1.on_step_end(step_id, "子问检索完成")
    return _merge_compound_parts(plan, parts, limit=limit, l1=l1)


def _merge_compound_parts(
    plan: Any,
    parts: list[dict[str, Any]],
    *,
    limit: int,
    l1: Any = None,
) -> dict[str, Any]:
    """Merge ordered Demand results using the existing citation allocation."""

    if l1 is not None:
        l1.on_step_start("merge", "合并证据与答案")

    chosen = _allocate_citations(parts, limit)
    citations = [item for group in chosen for item in group]
    final_ids = {str(item.get("leaf_id")) for item in citations}
    speeches: list[str] = []
    sub_questions: list[dict[str, Any]] = []
    paths: list[str] = []
    for demand, part, kept in zip(plan.demands, parts, chosen):
        output = part.get("output") if isinstance(part.get("output"), dict) else {}
        if part.get("status") == "completed":
            for name in output.get("paths_used") or []:
                if name not in paths:
                    paths.append(name)
        found_ids = [str(item["leaf_id"]) for item in _citation_rows(part)]
        kept_ids = [str(item["leaf_id"]) for item in kept]
        represented = [leaf_id for leaf_id in found_ids if leaf_id in final_ids]
        if output.get("answer_status") == "not_found":
            sub_status = "not_found"
            block = str(part.get("speech") or "")
            cited = kept_ids
        elif kept_ids:
            sub_status = "answered"
            block = _speech_for_kept(part, kept_ids)
            cited = kept_ids
        elif represented:
            sub_status = "answered"
            block = ""
            cited = represented
        elif found_ids:
            sub_status = "truncated"
            block = ""
            cited = []
        else:
            sub_status = "not_found"
            block = str(part.get("speech") or "")
            cited = []
        if block and (not speeches or speeches[-1] != block):
            speeches.append(block)
        sub_questions.append(
            {
                "question": demand.text,
                "question_type": demand.question_type,
                "answer_status": sub_status,
                "citation_leaf_ids": cited,
            }
        )

    conflicts: list[dict[str, Any]] = []
    seen_conflicts: set[tuple[str, ...]] = set()
    for part in parts:
        output = part.get("output") if isinstance(part.get("output"), dict) else {}
        for conflict in output.get("conflicts") or []:
            if not isinstance(conflict, dict):
                continue
            leaf_ids = [str(item) for item in conflict.get("leaf_ids") or []]
            key = tuple(leaf_ids)
            if leaf_ids and set(leaf_ids) <= final_ids and key not in seen_conflicts:
                seen_conflicts.add(key)
                conflicts.append(conflict)
    if conflicts and citations:
        answer_status = "conflict"
    elif citations:
        answer_status = "answered"
    else:
        answer_status = "not_found"
    types = {demand.question_type for demand in plan.demands}
    output = {
        "answer_status": answer_status,
        "question_type": next(iter(types)) if len(types) == 1 else None,
        "paths_used": paths,
        "citations": citations,
        "conflicts": conflicts,
        "suggest_intent": None,
        "sub_questions": sub_questions,
    }
    ontology = _merge_ontology(parts)
    if ontology is not None:
        output["ontology"] = ontology
    if l1 is not None:
        l1.on_step_end("merge", "合并证据与答案")
    return _completed("\n\n".join(speeches), output)

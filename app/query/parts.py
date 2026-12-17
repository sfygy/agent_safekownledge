"""Citation rows, citation allocation, and ontology merge for the parts of a compound answer.

``_allocate_citations`` keeps at most ``limit`` citations, with one slot
reserved per demand that has one. ``_merge_ontology`` joins the per-part
ontology payloads into one.
"""

from __future__ import annotations

from typing import Any


def _citation_rows(part: dict[str, Any]) -> list[dict[str, Any]]:
    output = part.get("output") if isinstance(part.get("output"), dict) else {}
    rows: list[dict[str, Any]] = []
    for item in output.get("citations") or []:
        if isinstance(item, dict) and item.get("leaf_id"):
            rows.append(item)
    return rows


def _allocate_citations(parts: list[dict[str, Any]], limit: int) -> list[list[dict[str, Any]]]:
    """Keep at most ``limit`` citations, with one slot reserved per demand that has one."""

    grouped = [_citation_rows(part) if part.get("status") == "completed" else [] for part in parts]
    chosen: list[list[dict[str, Any]]] = [[] for _ in grouped]
    seen: set[str] = set()

    def total() -> int:
        return sum(len(group) for group in chosen)

    for index, items in enumerate(grouped):
        if total() >= limit:
            break
        for item in items:
            leaf_id = str(item["leaf_id"])
            if leaf_id in seen:
                continue
            seen.add(leaf_id)
            chosen[index].append(item)
            break
    for index, items in enumerate(grouped):
        if total() >= limit:
            break
        for item in items:
            if total() >= limit:
                break
            leaf_id = str(item["leaf_id"])
            if leaf_id in seen:
                continue
            seen.add(leaf_id)
            chosen[index].append(item)
    return chosen


def _merge_ontology(parts: list[dict[str, Any]]) -> dict[str, Any] | None:
    ontologies = []
    for part in parts:
        output = part.get("output")
        if isinstance(output, dict) and isinstance(output.get("ontology"), dict):
            ontologies.append(output["ontology"])
    if not ontologies:
        return None
    leaf_ids: list[str] = []
    aligned: list[dict[str, Any]] = []
    seen_leaves: set[str] = set()
    seen_objects: set[str] = set()
    for item in ontologies:
        for leaf_id in item.get("leaf_ids") or []:
            if leaf_id not in seen_leaves:
                seen_leaves.add(str(leaf_id))
                leaf_ids.append(str(leaf_id))
        for row in item.get("aligned") or []:
            if not isinstance(row, dict):
                continue
            key = str(row.get("object_id") or "")
            if key not in seen_objects:
                seen_objects.add(key)
                aligned.append(row)
    return {
        "adapter": ontologies[0].get("adapter") or "empty",
        "ran": any(bool(item.get("ran")) for item in ontologies),
        "called_remote": any(bool(item.get("called_remote")) for item in ontologies),
        "aligned": aligned,
        "leaf_ids": leaf_ids,
    }

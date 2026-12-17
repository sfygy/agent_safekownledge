"""Path 1 ontology client.

The four read methods match the design's `oal.*` operations. The empty
adapter is the default: it does not call a remote ontology, and it never
returns clause text. A leaf id from this path is not a citation.
"""

from __future__ import annotations

from typing import Any, Protocol


RELATIONS = ("instance_of", "located_in", "applies_to", "duty_of")
MAX_DEPTH = 3
_PACK_KEYS = ("posts", "equipment", "object_ids", "areas", "work_types", "hazards", "leaf_ids")


class OntologyClient(Protocol):
    """The only ontology reads this service is allowed to make."""

    adapter_name: str
    called_remote: bool

    def align_entity(self, mention: str) -> dict[str, Any]:
        """Align a mention to name, tag, then alias. Multiple candidates stay unresolved."""

    def traverse(self, object_id: str, relation: str, depth: int = 1) -> dict[str, Any]:
        """Walk one allowed relation. Depth is at most 3."""

    def get_attrs(self, object_id: str) -> dict[str, Any]:
        """Return name, aliases, area, and whether the object is current."""

    def get_leaf_ref(self, leaf_id: str) -> dict[str, Any] | None:
        """Return the leaf id and document level. The clause text stays in KingbaseES."""


class EmptyOntologyClient:
    """Local adapter with no graph and no network call."""

    adapter_name = "empty"
    called_remote = False

    def align_entity(self, mention: str) -> dict[str, Any]:
        return {"mention": mention, "matches": [], "candidates": []}

    def traverse(self, object_id: str, relation: str, depth: int = 1) -> dict[str, Any]:
        if relation not in RELATIONS:
            raise ValueError(f"unsupported relation {relation}")
        if depth < 1 or depth > MAX_DEPTH:
            raise ValueError("depth must be between 1 and 3")
        return {"object_id": object_id, "relation": relation, "depth": depth, "targets": []}

    def get_attrs(self, object_id: str) -> dict[str, Any]:
        return {"object_id": object_id, "name": None, "aliases": [], "area": None, "valid": None}

    def get_leaf_ref(self, leaf_id: str) -> dict[str, Any] | None:
        return None


def mentions_object(question: str) -> bool:
    """Whether the question names equipment, a post, an area, a work type, or a hazard."""

    from app.question_pipeline import has_scope_entity

    return has_scope_entity(question)


def pack_has_objects(ontology_pack: dict[str, Any] | None) -> bool:
    if not ontology_pack:
        return False
    return any(ontology_pack.get(key) for key in _PACK_KEYS)


def should_run_path1(
    question: str,
    question_type: str | None,
    ontology_pack: dict[str, Any] | None,
    object_ids: list[str] | None = None,
) -> bool:
    """Choose path 1 from the design table. Concepts and comparisons never run it."""

    from app.question_pipeline import path1_should_run

    return path1_should_run(
        question,
        question_type,
        aligned=pack_has_objects(ontology_pack),
        object_ids=object_ids,
    )


def _confirmed_leaf_id(ref: dict[str, Any] | None) -> str | None:
    """Keep the id. Clause text from the ontology client is discarded."""

    if not isinstance(ref, dict):
        return None
    leaf_id = ref.get("leaf_id")
    if not leaf_id:
        return None
    return str(leaf_id)


def run_path1(
    question: str,
    question_type: str | None,
    client: OntologyClient | None = None,
    ontology_pack: dict[str, Any] | None = None,
    object_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Align and traverse. An empty graph yields no leaf ids and no clause text."""

    ontology = client or EmptyOntologyClient()
    ran = should_run_path1(question, question_type, ontology_pack, object_ids)
    result: dict[str, Any] = {
        "adapter": ontology.adapter_name,
        "ran": ran,
        "called_remote": bool(ontology.called_remote),
        "aligned": [],
        "leaf_ids": [],
    }
    if not ran:
        return result

    aligned = ontology.align_entity(question.strip())
    matches = list(aligned.get("matches") or [])
    if aligned.get("candidates") and not matches:
        matches = []
    leaf_ids: list[str] = []
    seen: set[str] = set()
    for match in matches:
        object_id = str(match.get("object_id") or "")
        if not object_id:
            continue
        result["aligned"].append(
            {
                "object_id": object_id,
                "object_type": match.get("object_type"),
                "name": match.get("name"),
            }
        )
        ontology.get_attrs(object_id)
        for relation in RELATIONS:
            found = ontology.traverse(object_id, relation, depth=MAX_DEPTH)
            for target in found.get("targets") or []:
                leaf_id = _confirmed_leaf_id(ontology.get_leaf_ref(str(target.get("leaf_id") or "")))
                if leaf_id and leaf_id not in seen:
                    seen.add(leaf_id)
                    leaf_ids.append(leaf_id)
    result["leaf_ids"] = leaf_ids
    result["called_remote"] = bool(ontology.called_remote)
    return result

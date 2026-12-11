"""Step 5: which retrieval paths run for one demand.

Path choice follows the design table: path 2 and path 3 run for every
knowledge demand, path 1 depends on the question type and on whether the
question names a scope entity.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.question_pipeline.entities import _compact, _find_terms, extract_entities
from app.question_pipeline.rules import _ENV_CONDITIONS, _PATH1_ALWAYS, _PATH1_NEVER, _PATH3_MODE


@dataclass(frozen=True)
class PathDecision:
    path1: bool
    path2: bool
    path3: bool
    path3_mode: str


def path1_should_run(
    question: str,
    question_type: str | None,
    *,
    aligned: bool = False,
    object_ids: list[str] | None = None,
) -> bool:
    """Path 1 rules from the design table. Path 2 and path 3 are not decided here."""

    kind = question_type or "条款规定类"
    if kind in _PATH1_NEVER:
        return False
    if kind in _PATH1_ALWAYS:
        return True
    entities = extract_entities(question, object_ids)
    compact = _compact(question)
    env = _find_terms(compact, _ENV_CONDITIONS)
    scoped = aligned or bool(
        entities.object_ids
        or entities.equipment
        or entities.posts
        or entities.areas
        or entities.work_types
        or entities.hazards
        or entities.tags
    )
    limited = aligned or bool(
        entities.object_ids or entities.equipment or entities.tags or entities.areas or entities.posts or entities.work_types
    )
    instance = aligned or bool(entities.object_ids or entities.tags)
    if kind == "数值参数类":
        return limited
    if kind == "是否判定类":
        return scoped or bool(env)
    if kind == "物料设备属性类":
        return instance
    return scoped


def decide_paths(
    question: str,
    question_type: str | None,
    *,
    aligned: bool = False,
    object_ids: list[str] | None = None,
) -> PathDecision:
    """Path 2 always runs. Path 3 runs by default; its mode selects the evidence rule."""

    kind = question_type or "条款规定类"
    return PathDecision(
        path1=path1_should_run(question, kind, aligned=aligned, object_ids=object_ids),
        path2=True,
        path3=True,
        path3_mode=_PATH3_MODE.get(kind, "required"),
    )

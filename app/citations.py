"""Citation assembly: conflicts, quoted speech, and the grounding check.

Pure functions over already selected leaves. Nothing here reads a database,
a model, or the environment, and nothing imports app.query, so the answer
path can depend on this module without a cycle.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any


_BOILERPLATE = (
    "库中没有找到与该问题对应的现行条款。",
    "库中没有对应案例。",
    "库中无定义。",
    "库中没有该事项的禁止或豁免条款。",
    "这个问题交给应急处置。",
    "这个问题交给实时或统计查询。",
    "现行文件对同一事项说法不一致，请对照原文判断。",
    "另一份文件要求较宽。",
    "知识库暂时不可用。",
    "本轮问题超出安全知识问答范围。",
)
_PREMISE_SENTENCE = re.compile(r"问句里的「[^」]*」在现行原文中没有出处。")

_LOWER_BOUND = re.compile(r"不低于|不小于|大于等于|不少于|以上")
_UPPER_BOUND = re.compile(r"不超过|不高于|不大于|小于等于|以下")


def _as_decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value).replace("%", "").strip())
    except (InvalidOperation, ValueError):
        return None


def _bound_kind(text: str) -> str | None:
    if _LOWER_BOUND.search(text):
        return "lower"
    if _UPPER_BOUND.search(text):
        return "upper"
    return None


def _stricter(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any] | None:
    """Return the stricter leaf when section 7 gives a direction."""

    left_forbid = left.get("obligation") == "shall_not"
    right_forbid = right.get("obligation") == "shall_not"
    if left_forbid != right_forbid:
        return left if left_forbid else right

    kind_left = _bound_kind(left.get("text") or "")
    kind_right = _bound_kind(right.get("text") or "")
    number_left = _as_decimal(left.get("limit_value"))
    number_right = _as_decimal(right.get("limit_value"))
    if kind_left != kind_right or kind_left is None or number_left is None or number_right is None:
        return None
    if kind_left == "lower":
        return left if number_left >= number_right else right
    return left if number_left <= number_right else right


def find_conflicts(hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Detect contradictory limits that share a name and a condition.

    Different conditions are different cases, such as zone 1 and zone 2.
    """

    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for hit in hits:
        name = hit.get("limit_name")
        if not name or hit.get("limit_value") in (None, ""):
            continue
        condition = (hit.get("limit_condition") or "").strip()
        groups.setdefault((str(name), condition), []).append(hit)

    conflicts: list[dict[str, Any]] = []
    for (name, _condition), group in groups.items():
        values = {str(hit.get("limit_value")) for hit in group}
        if len(values) < 2:
            continue
        levels = {hit.get("level") for hit in group}
        selected: dict[str, Any] | None = None
        if len(levels) > 1:
            selected = group[0]
            for other in group[1:]:
                chosen = _stricter(selected, other)
                if chosen is None:
                    selected = None
                    break
                selected = chosen
        note = (
            "采用更严的一条，并引用较宽的一条"
            if selected is not None
            else "同一层级或无法判断更严的一条，并列引用"
        )
        conflicts.append(
            {
                "limit_name": name,
                "leaf_ids": [hit["leaf_id"] for hit in group],
                "selected_leaf_id": None if selected is None else selected["leaf_id"],
                "note": note,
            }
        )
    return conflicts


def _quote_block(hit: dict[str, Any]) -> str:
    return f"{hit['text']}\n出处：《{hit['doc_name']}》{hit['locator']}。"


def _order_for_speech(hits: list[dict[str, Any]], conflicts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not conflicts:
        return hits
    conflict = conflicts[0]
    grouped_ids = set(conflict["leaf_ids"])
    by_id = {hit["leaf_id"]: hit for hit in hits}
    group = [by_id[leaf_id] for leaf_id in conflict["leaf_ids"] if leaf_id in by_id]
    selected_id = conflict["selected_leaf_id"]
    if selected_id:
        group.sort(key=lambda hit: 0 if hit["leaf_id"] == selected_id else 1)
    others = [hit for hit in hits if hit["leaf_id"] not in grouped_ids]
    return group + others


def compose_speech(hits: list[dict[str, Any]], conflicts: list[dict[str, Any]]) -> str:
    """Place each cited sentence before its source line."""

    ordered = _order_for_speech(hits, conflicts)
    primary = conflicts[0] if conflicts else None
    blocks: list[str] = []
    marked_looser = False
    for hit in ordered:
        looser = (
            primary is not None
            and primary["selected_leaf_id"]
            and hit["leaf_id"] in primary["leaf_ids"]
            and hit["leaf_id"] != primary["selected_leaf_id"]
        )
        if looser and not marked_looser:
            blocks.append("另一份文件要求较宽。")
            marked_looser = True
        blocks.append(_quote_block(hit))
    speech = "\n\n".join(blocks)
    if primary is not None and not primary["selected_leaf_id"]:
        speech = "现行文件对同一事项说法不一致，请对照原文判断。\n\n" + speech
    return speech


def answer_notices(speech: str) -> list[str]:
    """Keep worker warnings when the UI renders evidence separately."""
    return [
        line for line in speech.splitlines()
        if line in _BOILERPLATE or _PREMISE_SENTENCE.fullmatch(line)
    ]


def unquoted_residue(speech: str, quotes: list[str]) -> str:
    """Return any speech text that is not a quote, a source line, or boilerplate."""

    kept = [line for line in speech.splitlines() if not line.startswith("出处：")]
    body = _PREMISE_SENTENCE.sub("", "\n".join(kept))
    for sentence in _BOILERPLATE:
        body = body.replace(sentence, "")
    for quote in sorted(quotes, key=len, reverse=True):
        body = body.replace(quote, "", 1)
    return "".join(body.split())


def _citation(hit: dict[str, Any]) -> dict[str, str]:
    return {
        "leaf_id": hit["leaf_id"],
        "doc_name": hit["doc_name"],
        "title_name": str(hit.get("title_name") or ""),
        "locator": hit["locator"],
        "quote": hit["text"],
        "level": hit["level"],
    }

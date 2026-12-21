"""Compact, question-only recall. Never forward a stored answer to a worker."""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import asdict
from typing import Any

from app.conclude import conclusion_supported
from app.config import MAX_QUESTION_LENGTH
from app.query.intent import _compact
from app.query.rules import _REALTIME_MARKERS
from app.question_pipeline.entities import extract_entities

SessionKey = tuple[str, str]
# A model may only select one of the supplied subjects, never generate facts.
SubjectSelector = Callable[[str, tuple[str, ...]], str | None]
_REFERENCE = re.compile(
    r"^(?:那[，, ]*)?(该设备|这台设备|那台设备|该作业|这个设备|那个设备|上述设备|它|这台|那台|上上轮的设备|"
    r"(?:这个|那个|上述)(?=呢|的|如何|怎么|多久|有什么|是否|[？?]|$))"
)
_SWITCH = re.compile(r"换个|换题|另外|另一个|改问|不谈|不说|换成|不是|《")
_FOLLOW = re.compile(r"^那?(?:还有呢|检查周期呢|审批流程呢|监护人职责呢|如何维护|多久检查一次|有什么要求)[？?]?$")


def compact_turn(raw: str, question: str, worker: dict) -> dict[str, Any]:
    output = worker.get("output") or {}
    status = worker["status"]
    if status == "completed":
        status = output.get("answer_status") or "unknown"
    citations = (output.get("citations") or []) if status == "answered" else []
    conclusion = output.get("conclusion") or ""
    checked = citations and conclusion_supported(conclusion, citations)
    return {
        "raw_question": raw,
        "rewritten_question": question,
        "status": status,
        "entities": asdict(extract_entities(question)),
        "short_conclusion": conclusion if checked else "",
        "sources": [{key: item.get(key) for key in ("doc_name", "locator")} for item in citations],
        "leaf_ids": [item["leaf_id"] for item in citations if item.get("leaf_id")],
    }


def rewrite(question: str, history: tuple[dict, ...], selector: SubjectSelector | None = None) -> str:
    text = question.strip()
    match = _REFERENCE.match(text)
    if _SWITCH.search(text) or not (match or _FOLLOW.match(text)):
        return question
    compact = _compact(text)
    if any(marker in compact for marker in _REALTIME_MARKERS):
        return question
    current = extract_entities(text)
    if current.equipment or current.work_types or current.tags or current.areas:
        return question
    index = 1 if match and match[1] == "上上轮的设备" else 0
    if len(history) <= index or history[index]["status"] != "answered":
        return question
    slots = history[index]["entities"]
    if match and match[1] == "该作业":
        subjects = slots["work_types"]
    elif match and ("设备" in match[1] or "台" in match[1]):
        subjects = slots["equipment"]
    else:
        subjects = slots["equipment"] or slots["work_types"] or slots["areas"] or slots["hazards"]
    if len(slots["tags"]) > 1 or not subjects:
        return question
    if len(subjects) == 1:
        subject = "".join(slots["tags"]) + subjects[0]
    elif selector:
        try:
            subject = selector(text, tuple(subjects))
        except Exception:
            return question
        if subject not in subjects:
            return question
    else:
        return question
    suffix = text[match.end():] if match else text.removeprefix("那")
    result = subject + suffix
    return result if len(result) <= MAX_QUESTION_LENGTH else question

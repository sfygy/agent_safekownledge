"""Scope split: emergency, realtime, device control, or knowledge Q&A.

Emergency and realtime markers are checked first, then the control patterns.
A control pattern that also carries a knowledge cue stays a knowledge
question. Only then does the ten-type rule run.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.query.question_types import question_type_for
from app.query.rules import _EMERGENCY_MARKERS, _KNOWLEDGE_CUES, _REALTIME_CONTEXT, _REALTIME_MARKERS

_CONTROL_PATTERNS = (
    re.compile(
        r"(?:请|帮|立即|马上|远程|遥控|把|将).{0,24}"
        r"(?:关闭|打开|开启|关停|关掉|启动|停止|停运|切断).{0,24}"
        r"(?:阀门|机泵|压缩机|设备|泵|阀|DCS|SIS|PLC)"
    ),
    re.compile(
        r"(?:请|帮|立即|马上|远程|遥控|把|将).{0,16}"
        r"(?:阀门|机泵|压缩机|设备|泵|阀).{0,8}"
        r"(?:关闭|打开|开启|关停|关掉|启动|停止|停运|切断)"
    ),
    re.compile(
        r"(?:启动|停止|关停|停运|打开|关闭|开启|关掉)(?:掉|一下)?.{0,8}"
        r"(?:机泵|泵|阀门|阀|压缩机|设备)"
    ),
    re.compile(r"(?:远程|遥控)(?:控制|操作).{0,16}(?:阀门|机泵|压缩机|设备|泵|阀|DCS|SIS|PLC)"),
    re.compile(r"(?:操作|写入).{0,4}(?:DCS|SIS|PLC)"),
    re.compile(r"(?:DCS|SIS|PLC).{0,8}(?:写操作|置位|置数|强制|旁路)"),
    re.compile(r"(?:写操作|置位|置数|强制|旁路).{0,8}(?:DCS|SIS|PLC)"),
    re.compile(r"(?:执行|下发)指令"),
    re.compile(r"(?:机泵|泵|阀门|阀|压缩机)启停|启停(?:机泵|泵|阀门|阀|压缩机)"),
    re.compile(r"设备控制|控制现场设备|写操作"),
)


@dataclass(frozen=True)
class QueryIntent:
    scope: str
    question_type: str | None
    suggest_intent: str | None


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _folded_latin(text: str) -> str:
    return "".join(char.upper() if "a" <= char <= "z" else char for char in text)


def _is_equipment_control(compact: str) -> bool:
    """Remote device control and control-system writes are outside this agent."""

    folded = _folded_latin(compact)
    if not any(pattern.search(folded) for pattern in _CONTROL_PATTERNS):
        return False
    # A statistics exception must not let a combined device command through.
    if any(marker in compact for marker in _REALTIME_CONTEXT):
        return True
    return not any(cue in compact for cue in _KNOWLEDGE_CUES)


def _is_realtime(compact: str) -> bool:
    for marker in _REALTIME_MARKERS:
        if marker not in compact:
            continue
        context = _REALTIME_CONTEXT.get(marker)
        if context is None or any(cue in compact for cue in context.data):
            return True
        if not any(cue in compact for cue in context.knowledge):
            return True
    return False


def classify_query(query: str) -> QueryIntent:
    """Split emergency, realtime, and control commands from the ten knowledge types."""

    compact = _compact(query.strip())
    if any(marker in compact for marker in _EMERGENCY_MARKERS):
        return QueryIntent("emergency", None, "emergency")
    if _is_realtime(compact):
        return QueryIntent("realtime_query", None, "realtime_query")
    if _is_equipment_control(compact):
        return QueryIntent("equipment_control", None, "equipment_control")
    return QueryIntent("knowledge_qa", question_type_for(compact), None)

"""Six reading steps for one knowledge question.

The steps stay in this order: parse, split independent demands, assign one of
the ten types to each demand, then mark negation, false premises, conditions,
and anaphora without turning those marks into an eleventh type. Path choice
follows the design table. Evidence checks live with citation assembly.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


_COMPOUND_CUES = ("什么时候", "什么", "谁", "何时", "要记", "由谁", "哪些", "怎么", "如何")
_FALSE_NEGATION = ("能不能", "可不可以", "能否")
_NEGATIVE_MARKERS = ("可以不", "不可以", "不能", "什么情况下不")
_ASKS_FOR_CONDITIONS = ("什么情况下", "哪些情况", "何种情况", "哪些条件下")
_PREMISE_CUE = ("是不是", "可以了吧")
_PREMISE_TOKEN = re.compile(
    r"\d+(?:\.\d+)?(?:小时|天|次|级)?|[一二三四五六七八九十百]+(?:小时|天|次|级)?|每年|每月|每周|每天|一次"
)
_VAGUE_REFERENCE = re.compile(r"(那台|这台|这个|那个)([\u4e00-\u9fffA-Za-z0-9]{1,8})")
_EQUIPMENT_TAG = re.compile(r"(?:[A-Za-z]{1,8}-\d+|\d+号|[一二三四五六七八九十]+号)")
_PROCEDURE_CUES = ("怎么办", "怎么处理", "如何处理", "如何", "怎么", "步骤", "处置")
_CLARIFY_EQUIPMENT = ("流量计", "换热器", "仪表", "管道", "机组")
_VENTILATION_ABSENT = ("没有强制通风设施", "不具有强制通风设施")
_VENTILATION_PRESENT = "具有强制通风设施"

_WORK_TYPES = (
    "临时用电",
    "受限空间",
    "盲板抽堵",
    "热工票",
    "动火",
    "盲板",
    "吊装",
    "高处",
    "动土",
    "断路",
)
_EQUIPMENT = (
    "LNG储罐",
    "卸料臂",
    "气化器",
    "压缩机",
    "流量计",
    "换热器",
    "机泵",
    "储罐",
    "阀门",
    "仪表",
    "管道",
    "法兰",
    "机组",
    "泵",
    "阀",
    "罐",
)
_HAZARDS = ("中毒", "窒息", "泄漏", "火灾", "翻滚")
_POSTS = ("作业批准人", "基层管理单元", "审批人", "值班领导", "运行岗", "站长")
_AREAS = ("储罐区", "工艺区", "装车区", "罐顶", "阀室", "码头")
_ENV_CONDITIONS = (
    "不具有强制通风设施",
    "没有强制通风设施",
    "具有强制通风设施",
    "运行压力高于历史最大操作压力",
    "设备维修后重新投用",
    "新安装设备启用",
    "雷雨季节",
    "特殊工况",
    "升压结束",
    "平稳运行",
    "雷雨",
    "大风",
    "大雨",
    "夜间",
    "高温",
    "低温",
    "大雾",
    "台风",
    "雨天",
    "雪天",
    "风力",
    "露天",
)

# id is an equipment type, never an instance object id.
_EQUIPMENT_CATALOG = (
    ("equipment-type:lng-tank", "LNG储罐", ("LNG储罐", "储罐")),
    ("equipment-type:unloading-arm", "卸料臂", ("卸料臂",)),
    ("equipment-type:vaporizer", "气化器", ("气化器",)),
    ("equipment-type:compressor", "压缩机", ("压缩机",)),
    ("equipment-type:pump", "泵", ("机泵", "泵")),
    ("equipment-type:valve", "阀门", ("阀门",)),
    ("equipment-type:flange", "法兰", ("法兰",)),
)
_UNSPECIFIED_CARD = {"id": "equipment-type:unspecified", "label": "请补充位号或设备类型"}

# Path 3 still runs for every knowledge type: the design runs path 2 and path 3
# by default. recall_only is an evidence rule. optional means a vector miss
# does not by itself fail the answer.
_PATH3_MODE = {
    "条款规定类": "recall_only",
    "数值参数类": "recall_only",
    "流程步骤类": "required",
    "职责归属类": "optional",
    "是否判定类": "optional",
    "概念原理类": "required",
    "比较差异类": "required",
    "查找定位类": "optional",
    "物料设备属性类": "recall_only",
    "案例经验类": "required",
}
_PATH1_NEVER = frozenset({"概念原理类", "比较差异类"})
_PATH1_ALWAYS = frozenset({"职责归属类", "案例经验类"})


@dataclass(frozen=True)
class Entities:
    object_ids: tuple[str, ...] = ()
    equipment: tuple[str, ...] = ()
    posts: tuple[str, ...] = ()
    areas: tuple[str, ...] = ()
    work_types: tuple[str, ...] = ()
    hazards: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class PathDecision:
    path1: bool
    path2: bool
    path3: bool
    path3_mode: str


@dataclass(frozen=True)
class Demand:
    text: str
    question_type: str
    negation_topic: str = ""
    premise_tokens: tuple[str, ...] = ()
    constraints: tuple[str, ...] = ()
    paths: PathDecision | None = None


@dataclass(frozen=True)
class QuestionPlan:
    """Reading of one turn. ``route`` is emergency, realtime_query, clarify, or knowledge."""

    route: str
    demands: tuple[Demand, ...] = ()
    context_relation: str = ""


@dataclass(frozen=True)
class SpecialReading:
    negation_topic: str = ""
    premise_tokens: tuple[str, ...] = ()
    constraints: tuple[str, ...] = ()


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _clean_ids(values: list[str] | None) -> tuple[str, ...]:
    if not values:
        return ()
    return tuple(item.strip() for item in values if isinstance(item, str) and item.strip())


def _find_terms(compact: str, terms: tuple[str, ...]) -> tuple[str, ...]:
    found: list[str] = []
    for term in sorted(terms, key=len, reverse=True):
        if term in compact and not any(term in earlier for earlier in found):
            found.append(term)
    return tuple(found)


def extract_entities(question: str, object_ids: list[str] | None = None) -> Entities:
    """Names, tags, and already aligned object ids. This does not call the ontology."""

    compact = _compact(question)
    tags: list[str] = []
    for match in _EQUIPMENT_TAG.finditer(compact):
        tag = match.group(0)
        if tag not in tags:
            tags.append(tag)
    return Entities(
        object_ids=_clean_ids(object_ids),
        equipment=_find_terms(compact, _EQUIPMENT),
        posts=_find_terms(compact, _POSTS),
        areas=_find_terms(compact, _AREAS),
        work_types=_find_terms(compact, _WORK_TYPES),
        hazards=_find_terms(compact, _HAZARDS),
        tags=tuple(tags),
    )


def has_scope_entity(question: str, object_ids: list[str] | None = None) -> bool:
    entities = extract_entities(question, object_ids)
    return bool(
        entities.object_ids
        or entities.equipment
        or entities.posts
        or entities.areas
        or entities.work_types
        or entities.hazards
        or entities.tags
    )


def _alias_at_start(tail: str) -> str:
    best = ""
    for _card_id, _label, aliases in _EQUIPMENT_CATALOG:
        for alias in aliases:
            if tail.startswith(alias) and len(alias) > len(best):
                best = alias
    return best


def _equipment_at_start(tail: str) -> str:
    best = ""
    for term in _CLARIFY_EQUIPMENT:
        if tail.startswith(term) and len(term) > len(best):
            best = term
    return best


def anaphora_mention(question: str) -> str:
    """Equipment word after a demonstrative. Empty when the tail names no equipment."""

    match = _VAGUE_REFERENCE.search(_compact(question))
    if match is None:
        return ""
    tail = match.group(2)
    return _alias_at_start(tail) or _equipment_at_start(tail)


def _needs_clarify(compact: str, object_ids: tuple[str, ...]) -> bool:
    if object_ids or _EQUIPMENT_TAG.search(compact):
        return False
    match = _VAGUE_REFERENCE.search(compact)
    if match is None:
        return False
    pronoun, tail = match.group(1), match.group(2)
    if pronoun in {"那台", "这台"}:
        return True
    return _alias_at_start(tail) != "" or _equipment_at_start(tail) != ""


def _context_relation(compact: str, object_ids: tuple[str, ...], unresolved: bool) -> str:
    if _VAGUE_REFERENCE.search(compact) is None:
        return ""
    if unresolved:
        return "unresolved_anaphora"
    if object_ids:
        return "object_ids_resolve_anaphora"
    if _EQUIPMENT_TAG.search(compact):
        return "tag_resolves_anaphora"
    return ""


def negation_topic(compact: str) -> str:
    """Prohibition or exemption topic. Yes/no frames such as 能不能 are not negation."""

    shielded = compact
    for phrase in _FALSE_NEGATION:
        shielded = shielded.replace(phrase, "\u0000")
    for marker in _NEGATIVE_MARKERS:
        if marker not in shielded:
            continue
        topic = shielded.split(marker, 1)[1].replace("\u0000", "").strip("？?。的了吗")
        if marker == "不能" and any(cue in topic for cue in _PROCEDURE_CUES):
            return ""
        if len(topic) >= 2:
            return topic
    return ""


def premise_tokens(compact: str) -> tuple[str, ...]:
    confirmed = any(cue in compact for cue in _PREMISE_CUE) or ("不是" in compact and "吗" in compact)
    if not confirmed:
        return ()
    found: list[str] = []
    for token in _PREMISE_TOKEN.findall(compact):
        if token and token not in found:
            found.append(token)
    return tuple(found)


def evidence_constraints(compact: str) -> tuple[str, ...]:
    """Conditions the question already states. An open “什么情况下” asks for them instead."""

    found = list(_find_terms(compact, _ENV_CONDITIONS + _AREAS))
    if any(phrase in compact for phrase in _ASKS_FOR_CONDITIONS):
        return tuple(found)
    for term in _find_terms(compact, _WORK_TYPES):
        if term not in found:
            found.append(term)
    return tuple(found)


def special_reading(question: str) -> SpecialReading:
    compact = _compact(question)
    return SpecialReading(
        negation_topic=negation_topic(compact),
        premise_tokens=premise_tokens(compact),
        constraints=evidence_constraints(compact),
    )


def _constraint_present(token: str, haystack: str) -> bool:
    """Match a stated condition. A positive phrase does not match its 不/没 form."""

    if not token or not haystack:
        return False
    if token in _VENTILATION_ABSENT:
        return any(form in haystack for form in _VENTILATION_ABSENT)
    if token == _VENTILATION_PRESENT:
        start = 0
        while True:
            index = haystack.find(token, start)
            if index < 0:
                return False
            if index == 0 or haystack[index - 1] not in "不没":
                return True
            start = index + len(token)
    index = haystack.find(token)
    if index < 0:
        return False
    return index == 0 or haystack[index - 1] not in "不没"


def leaf_matches_constraints(hit: dict[str, Any], constraints: tuple[str, ...]) -> bool:
    """A leaf with no condition is generic. A stated condition must meet the question."""

    if not constraints:
        return True
    condition = _compact(str(hit.get("limit_condition") or ""))
    if not condition:
        return True
    text = _compact(str(hit.get("text") or ""))
    return any(_constraint_present(token, condition) or _constraint_present(token, text) for token in constraints)


def _subject(first: str) -> str:
    indexes = [first.find(cue) for cue in _COMPOUND_CUES if first.find(cue) > 0]
    if not indexes:
        return ""
    subject = first[: min(indexes)].strip("的")
    if len(subject) < 2:
        return ""
    return subject


def split_demands(question: str) -> tuple[str, ...]:
    """Split on enumeration only when at least two pieces each ask something."""

    parts = [part.strip(" ？?。！!") for part in re.split(r"[、；;]", question)]
    parts = [part for part in parts if part]
    if len(parts) < 2:
        return (question.strip(),)
    cued = [part for part in parts if any(cue in part for cue in _COMPOUND_CUES)]
    if len(cued) < 2:
        return (question.strip(),)
    subject = _subject(parts[0])
    if not subject:
        return tuple(parts)
    restored = [parts[0]]
    for part in parts[1:]:
        elided = part.startswith(_COMPOUND_CUES) and subject not in part
        restored.append(subject + part if elided else part)
    return tuple(restored)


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


def _demand(text: str, object_ids: tuple[str, ...], aligned: bool) -> Demand:
    from app.query import classify_query

    intent = classify_query(text)
    kind = intent.question_type if intent.scope == "knowledge_qa" and intent.question_type else "条款规定类"
    reading = special_reading(text)
    return Demand(
        text=text,
        question_type=kind,
        negation_topic=reading.negation_topic,
        premise_tokens=reading.premise_tokens,
        constraints=reading.constraints,
        paths=decide_paths(text, kind, aligned=aligned, object_ids=list(object_ids)),
    )


def understand_question(
    question: str,
    object_ids: list[str] | None = None,
    ontology_pack: dict[str, Any] | None = None,
) -> QuestionPlan:
    """Parse, split, classify, then attach special semantics. Retrieval is later."""

    from app.ontology import pack_has_objects
    from app.query import classify_query

    ids = _clean_ids(object_ids)
    intent = classify_query(question)
    if intent.scope != "knowledge_qa":
        return QuestionPlan(intent.scope)
    compact = _compact(question)
    aligned = pack_has_objects(ontology_pack)
    demands = tuple(_demand(part, ids, aligned) for part in split_demands(question))
    unresolved = any(_needs_clarify(_compact(item.text), ids) for item in demands)
    return QuestionPlan(
        "clarify" if unresolved else "knowledge",
        demands,
        _context_relation(compact, ids, unresolved),
    )


def cards_for_mention(
    mention: str,
    catalog: tuple[tuple[str, str, tuple[str, ...]], ...] | None = None,
) -> list[dict[str, str]]:
    """Type cards only. The id is never written as an equipment instance."""

    rows = _EQUIPMENT_CATALOG if catalog is None else catalog
    if not rows:
        return [dict(_UNSPECIFIED_CARD)]
    best: tuple[int, str, str] | None = None
    for card_id, label, aliases in rows:
        for alias in aliases:
            if mention and (mention == alias or mention.startswith(alias) or alias.startswith(mention)):
                if best is None or len(alias) > best[0]:
                    best = (len(alias), card_id, label)
    if best is None:
        return [dict(_UNSPECIFIED_CARD)]
    return [{"id": best[1], "label": best[2]}]


def clarify_result(question: str) -> dict[str, Any]:
    """Ask which equipment is meant. No path runs and no clause is guessed."""

    from app.query import classify_query

    intent = classify_query(question)
    mention = anaphora_mention(question)
    if mention:
        speech = f"无法确定所指的{mention}，请补充位号或设备类型。"
    else:
        speech = "无法确定所指设备，请补充位号或设备类型。"
    return {
        "status": "need_clarify",
        "speech": speech,
        "output": {
            "answer_status": "need_clarify",
            "question_type": intent.question_type,
            "paths_used": [],
            "citations": [],
            "conflicts": [],
            "suggest_intent": None,
        },
        "cards": cards_for_mention(mention),
    }

"""Answer one question from the internal graph.

A question is parsed, split into independent demands, classified into one of
the ten types, then marked for negation, false premises, conditions, and
anaphora. Path 2 and path 3 run for a knowledge question. Path 1 follows the
design table. Quotes stay inside KingbaseES leaf text.
"""

from __future__ import annotations

import inspect
import logging
import os
import re
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from app.config import (
    DEFAULT_CONCEPT_EXCLUSIVE_MODE,
    DEFAULT_FUSION_KEYWORD_WEIGHT,
    DEFAULT_FUSION_KEEP_RATIO,
    DEFAULT_FUSION_MODE,
    DEFAULT_FUSION_PRIORITY_WEIGHT,
    DEFAULT_FUSION_RRF_K,
    DEFAULT_FUSION_VECTOR_WEIGHT,
    DEFAULT_VECTOR_GATE_MODE,
    DEFAULT_VECTOR_MIN_SCORE,
)
from app.citations import (
    _BOILERPLATE,
    _LOWER_BOUND,
    _PREMISE_SENTENCE,
    _UPPER_BOUND,
    _as_decimal,
    _bound_kind,
    _citation,
    _order_for_speech,
    _quote_block,
    _stricter,
    compose_speech,
    find_conflicts,
    unquoted_residue,
)
from app.fusion import fusion_scores, rank_positions, rows_by_rank


logger = logging.getLogger(__name__)

MAX_CITATIONS = 5
# Path 2 adds 15 when the whole question occurs in the leaf text, and 20
# when it occurs in the title or locator. Anything below that is character
# overlap, so path 3 is allowed to rank those hits.
_STRONG_KEYWORD_SCORE = 15
_RECALL_FLOOR = 8
_CHINESE_DIGITS = {
    "零": 0,
    "一": 1,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}
_ARTICLE_NUMBER = re.compile(r"第([0-9一二三四五六七八九十百零]+)条")
_ITEM_NUMBER = re.compile(r"（([0-9一二三四五六七八九十]+)）")
_METHOD_NUMBER = re.compile(r"方法(\d+)")

_EMERGENCY_MARKERS = ("这边漏了", "闻到", "着火", "起火", "爆炸了", "有人受伤", "紧急停")
_REALTIME_MARKERS = ("现在", "本月", "这个月", "今天", "多少吨", "实时", "未关闭", "统计")
# A how-to, a limit, or a rule question can name a valve or DCS and still stay
# inside knowledge Q&A. These cues outrank a matched control pattern. A bare
# “应” is not a cue: it also matches 响应, 对应 and 供应. 泄漏, 应急, 检查 and
# 确认 occur inside imperatives, so they do not by themselves keep a command.
_KNOWLEDGE_CUES = (
    "如何",
    "怎么",
    "怎样",
    "要求",
    "规范",
    "规定",
    "规程",
    "标准",
    "是什么",
    "什么是",
    "哪些",
    "什么",
    "注意",
    "步骤",
    "流程",
    "设计",
    "校验",
    "周期",
    "频次",
    "多久",
    "多少",
    "能不能",
    "是否",
    "能否",
    "职责",
    "案例",
    "定义",
    "含义",
    "区别",
    "差异",
    "措施",
    "应当",
    "必须",
    "严禁",
    "不得",
    "禁止",
    "吗",
)
_OPENING_QUESTION_CUES = (
    "谁",
    "什么",
    "哪些",
    "怎么",
    "如何",
    "怎样",
    "哪一",
    "是否",
    "为什么",
)
_EQUIPMENT_HINTS = (
    "LNG储罐",
    "储罐",
    "机泵",
    "压缩机",
    "气化器",
    "卸料臂",
    "流量计",
    "换热器",
    "阀门",
    "法兰",
    "管道",
    "仪表",
    "机组",
    "泵",
    "阀",
    "罐",
)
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
_FULL_QUESTION_CUES = (
    "？",
    "?",
    "如何",
    "怎么",
    "怎样",
    "多少",
    "多久",
    "是否",
    "什么",
    "哪些",
    "谁",
    "哪一",
    "要求",
    "规范",
    "规定",
)
_OUT_OF_SCOPE_SPEECH = {
    "emergency": "这个问题交给应急处置。",
    "realtime_query": "这个问题交给实时或统计查询。",
    "equipment_control": "本轮问题超出安全知识问答范围。",
}

# First match wins. Scope is decided before these rules.
_QUESTION_TYPE_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("案例经验类", ("案例", "事故通报", "曾经发生")),
    ("比较差异类", ("区别", "差异", "不同点", "比较")),
    ("查找定位类", ("哪一条", "第几条", "在哪一", "哪个文件")),
    ("职责归属类", ("谁负责", "谁审批", "职责", "由谁", "哪个岗位", "谁来做", "责任主体")),
    ("是否判定类", ("能不能", "可不可以", "是否可以", "能否", "允许", "禁止")),
    ("数值参数类", ("多少", "几个", "几级", "范围", "限值", "不低于", "不超过", "浓度", "多久", "多长", "周期", "频次")),
    ("流程步骤类", ("怎么", "如何", "步骤", "流程", "处置", "怎么办", "哪些措施", "哪些处理", "怎么处理", "如何处理")),
    ("物料设备属性类", ("材质", "属性", "规格", "型号", "用什么材料")),
    ("概念原理类", ("什么是", "是什么", "什么意思", "含义", "定义", "指的是", "指什么", "属于什么")),
)

_EXCLUSIVE_LEAF_TYPES = {
    "概念原理类": frozenset({"definition"}),
    "案例经验类": frozenset({"case"}),
}
_BOOST_LEAF_TYPES = {
    "流程步骤类": frozenset({"step"}),
    "职责归属类": frozenset({"responsibility"}),
    "数值参数类": frozenset({"limit"}),
    "物料设备属性类": frozenset({"limit"}),
    "是否判定类": frozenset({"clause", "limit"}),
}
# Path 3 still runs for these types, but a vector leaf can be merged only when
# path 2 returned the same leaf. The other seven knowledge types may cite a
# vector leaf after its KingbaseES lookup has succeeded.
_VECTOR_RECALL_ONLY = frozenset({"条款规定类", "数值参数类", "物料设备属性类"})


def _env_choice(name: str, default: str, allowed: set[str]) -> str:
    raw = os.getenv(name, default).strip().lower()
    return raw if raw in allowed else default


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def concept_exclusive_mode() -> str:
    """`exclusive` keeps the definition-only pool, `prefer` keeps every candidate."""

    return _env_choice(
        "LNG_CONCEPT_EXCLUSIVE_MODE",
        DEFAULT_CONCEPT_EXCLUSIVE_MODE,
        {"exclusive", "prefer"},
    )


def fusion_mode() -> str:
    """`legacy` is the 15-point keyword cutoff, `rrf` is reciprocal rank fusion."""

    return _env_choice("LNG_FUSION_MODE", DEFAULT_FUSION_MODE, {"legacy", "rrf"})


def vector_gate_mode() -> str:
    """`strict` keeps a vector leaf only when path 2 found it too."""

    return _env_choice(
        "LNG_VECTOR_GATE_MODE",
        DEFAULT_VECTOR_GATE_MODE,
        {"strict", "threshold"},
    )


def vector_min_score() -> float:
    """Cosine floor a vector-only leaf must reach in `threshold` gate mode."""

    return _env_float("LNG_VECTOR_MIN_SCORE", DEFAULT_VECTOR_MIN_SCORE)


def _exclusive_leaf_types(question_type: str) -> frozenset[str] | None:
    """Leaf types a question type narrows to, or None when it narrows nothing."""

    if question_type == "概念原理类" and concept_exclusive_mode() == "prefer":
        return None
    return _EXCLUSIVE_LEAF_TYPES.get(question_type)


def _priority_leaf_types(question_type: str) -> frozenset[str]:
    """Leaf types that sort first without removing any candidate."""

    if question_type == "概念原理类" and concept_exclusive_mode() == "prefer":
        return frozenset({"definition"})
    return frozenset()

# Chinese frequency / proportion expressions used by numeric-pool admission.
# Bound-word branches require at least one Chinese digit (``+``), so bare
# 「至少应当…」「最长停工…」 do not count as numeric expressions.
_CN_NUMERIC_CHARS = "零一二三四五六七八九十百千万亿两点"
_CN_NUMERIC = re.compile(
    rf"每(?:天|日|周|月|季|年|小时|班|次|旬|半年|两年)"
    rf"|百分之[{_CN_NUMERIC_CHARS}]+"
    rf"|[{_CN_NUMERIC_CHARS}]+成"
    rf"|(?:至少|不少于|不低于|不超过|不高于|不大于|不小于|不得少于|不得超过|不多于|最少|最多|最长|最短)"
    rf"(?:[{_CN_NUMERIC_CHARS}]|\d)+"
    rf"|[{_CN_NUMERIC_CHARS}]+(?:年|月|日|天|周|小时|分钟|次|级|批|船|倍|万元|元)"
)
_ARABIC_DIGIT = re.compile(r"\d")

# Per-context snapshot written by ``select_citations`` for funnel logs.
# A fresh dict is stored each call so concurrent threads cannot clear/update a
# shared mutable module dict.
_SELECT_DIAGNOSTICS: ContextVar[dict[str, Any] | None] = ContextVar(
    "lng_select_diagnostics",
    default=None,
)


def get_last_select_diagnostics() -> dict[str, Any]:
    """Return a shallow copy of the current context's selection diagnostics."""

    snapshot = _SELECT_DIAGNOSTICS.get()
    if not snapshot:
        return {}
    copied = dict(snapshot)
    fired = copied.get("fallback_fired")
    if isinstance(fired, list):
        copied["fallback_fired"] = list(fired)
    chosen = copied.get("chosen_leaf_ids")
    if isinstance(chosen, list):
        copied["chosen_leaf_ids"] = list(chosen)
    return copied


def has_numeric_expression(text: str) -> bool:
    """True when the leaf text carries Arabic digits or a Chinese numeric phrase."""

    body = text or ""
    return bool(_ARABIC_DIGIT.search(body) or _CN_NUMERIC.search(body))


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
    return not any(cue in compact for cue in _KNOWLEDGE_CUES)


def classify_query(query: str) -> QueryIntent:
    """Split emergency, realtime, and control commands from the ten knowledge types."""

    compact = _compact(query.strip())
    if any(marker in compact for marker in _EMERGENCY_MARKERS):
        return QueryIntent("emergency", None, "emergency")
    if any(marker in compact for marker in _REALTIME_MARKERS):
        return QueryIntent("realtime_query", None, "realtime_query")
    if _is_equipment_control(compact):
        return QueryIntent("equipment_control", None, "equipment_control")
    for question_type, markers in _QUESTION_TYPE_RULES:
        if any(marker in compact for marker in markers):
            return QueryIntent("knowledge_qa", question_type, None)
    return QueryIntent("knowledge_qa", "条款规定类", None)


@dataclass(frozen=True)
class SemanticQuery:
    """Deterministic semantic reading used before any retrieval call."""

    query: str
    intent: QueryIntent
    question_type: str | None
    entities: tuple[str, ...] = ()
    conditions: tuple[str, ...] = ()
    negations: tuple[str, ...] = ()
    references: tuple[str, ...] = ()
    context_relations: tuple[str, ...] = ()
    premise_tokens: tuple[str, ...] = ()
    topic: str = ""


@dataclass(frozen=True)
class RetrievalPlan:
    """The path choices for one knowledge sub-question."""

    question_type: str
    path1: bool
    path2: bool = True
    path3: bool = True
    vector_is_recall_only: bool = False


@dataclass(frozen=True)
class Preflight:
    """One local reading of a question before any search.

    ``route`` is emergency, realtime_query, clarify, or knowledge. Negative
    and false-premise flags can sit on a knowledge question, including one
    piece of a compound question. They do not outrank clarify.
    """

    route: str
    compound: bool = False
    negative: bool = False
    false_premise: bool = False
    sub_questions: tuple[str, ...] = ()
    topic: str = ""
    premise_tokens: tuple[str, ...] = ()
    question_type: str | None = None
    entities: tuple[str, ...] = ()
    conditions: tuple[str, ...] = ()
    negations: tuple[str, ...] = ()
    references: tuple[str, ...] = ()
    context_relations: tuple[str, ...] = ()
    semantic: SemanticQuery | None = None
    retrieval: RetrievalPlan | None = None


def _object_ids(values: list[str] | None) -> tuple[str, ...]:
    if not values:
        return ()
    return tuple(item.strip() for item in values if isinstance(item, str) and item.strip())


def _flat_entities(question: str, object_ids: list[str] | None) -> tuple[str, ...]:
    from app.question_pipeline import extract_entities

    entities = extract_entities(question, object_ids)
    found: list[str] = []
    for group in (
        entities.object_ids,
        entities.tags,
        entities.equipment,
        entities.posts,
        entities.areas,
        entities.work_types,
        entities.hazards,
    ):
        for item in group:
            if item not in found:
                found.append(item)
    return tuple(found)


def _semantic_from_plan(query: str, plan: Any, object_ids: list[str] | None) -> SemanticQuery:
    """Step 1 view. The ten-type is filled only when every demand shares one type."""

    from app.question_pipeline import anaphora_mention, special_reading

    intent = classify_query(query)
    reading = special_reading(query)
    topic = next((item.negation_topic for item in plan.demands if item.negation_topic), reading.negation_topic)
    tokens = next((item.premise_tokens for item in plan.demands if item.premise_tokens), reading.premise_tokens)
    constraints = next((item.constraints for item in plan.demands if item.constraints), reading.constraints)
    types = {item.question_type for item in plan.demands}
    question_type = next(iter(types)) if len(types) == 1 else None
    mention = anaphora_mention(query)
    return SemanticQuery(
        query=query,
        intent=intent,
        question_type=question_type,
        entities=_flat_entities(query, object_ids),
        conditions=constraints,
        negations=(topic,) if topic else (),
        references=(mention,) if mention else (),
        context_relations=(plan.context_relation,) if plan.context_relation else (),
        premise_tokens=tokens,
        topic=topic,
    )


def parse_semantics(
    query: str,
    object_ids: list[str] | None = None,
    ontology_pack: dict[str, Any] | None = None,
) -> SemanticQuery:
    """Step 1. Intent, entities, conditions, negation, anaphora, and context."""

    from app.question_pipeline import understand_question

    plan = understand_question(query, object_ids, ontology_pack)
    return _semantic_from_plan(query, plan, object_ids)


semantic_parse = parse_semantics


def retrieval_plan(
    query: str,
    *,
    object_ids: list[str] | None = None,
    ontology_pack: dict[str, Any] | None = None,
    semantic: SemanticQuery | None = None,
) -> RetrievalPlan | None:
    """Step 5 for one demand. A compound question has no single plan."""

    from app.question_pipeline import understand_question

    if semantic is not None and semantic.query:
        query = semantic.query
    plan = understand_question(query, object_ids, ontology_pack)
    if plan.route != "knowledge" or len(plan.demands) != 1 or plan.demands[0].paths is None:
        return None
    demand = plan.demands[0]
    paths = demand.paths
    assert paths is not None
    return RetrievalPlan(
        question_type=demand.question_type,
        path1=paths.path1,
        path2=paths.path2,
        path3=paths.path3,
        vector_is_recall_only=paths.path3_mode == "recall_only",
    )


def preflight_query(
    query: str,
    object_ids: list[str] | None = None,
    ontology_pack: dict[str, Any] | None = None,
) -> Preflight:
    """Read one turn before search. The model is not asked."""

    from app.question_pipeline import understand_question

    plan = understand_question(query, object_ids, ontology_pack)
    semantic = _semantic_from_plan(query, plan, object_ids)
    if plan.route != "knowledge":
        return Preflight(
            plan.route,
            topic=semantic.topic,
            premise_tokens=semantic.premise_tokens,
            question_type=semantic.question_type,
            entities=semantic.entities,
            conditions=semantic.conditions,
            negations=semantic.negations,
            references=semantic.references,
            context_relations=semantic.context_relations,
            semantic=semantic,
        )
    retrieval = None
    if len(plan.demands) == 1 and plan.demands[0].paths is not None:
        paths = plan.demands[0].paths
        retrieval = RetrievalPlan(
            question_type=plan.demands[0].question_type,
            path1=paths.path1,
            path2=paths.path2,
            path3=paths.path3,
            vector_is_recall_only=paths.path3_mode == "recall_only",
        )
    return Preflight(
        "knowledge",
        compound=len(plan.demands) > 1,
        negative=any(item.negation_topic for item in plan.demands),
        false_premise=any(item.premise_tokens for item in plan.demands),
        sub_questions=tuple(item.text for item in plan.demands) if len(plan.demands) > 1 else (),
        topic=semantic.topic,
        premise_tokens=semantic.premise_tokens,
        question_type=semantic.question_type,
        entities=semantic.entities,
        conditions=semantic.conditions,
        negations=semantic.negations,
        references=semantic.references,
        context_relations=semantic.context_relations,
        semantic=semantic,
        retrieval=retrieval,
    )


def filter_vector_hits(
    question_type: str | None,
    keyword_hits: list[dict[str, Any]],
    vector_hits: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Drop vector-only leaves for the three recall-only question types.

    Clause, numeric, and material questions keep a vector leaf only when its
    ``leaf_id`` is also in the keyword hits. The other seven types keep every
    vector leaf that was already resolved to a KingbaseES row.
    """

    kind = question_type or "条款规定类"
    if kind not in _VECTOR_RECALL_ONLY:
        return list(vector_hits)
    keyword_ids = {hit.get("leaf_id") for hit in keyword_hits if hit.get("leaf_id")}
    if vector_gate_mode() == "strict":
        return [hit for hit in vector_hits if hit.get("leaf_id") in keyword_ids]
    floor = vector_min_score()
    return [
        hit
        for hit in vector_hits
        if hit.get("leaf_id") in keyword_ids or float(hit.get("score") or 0.0) >= floor
    ]


def merge_hits(
    keyword_hits: list[dict[str, Any]],
    vector_hits: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Keep one row per leaf id and record which paths found it.

    ``vector_rank`` is the position inside the ``vector_hits`` list this call
    receives. The callers that gate path 3 (``agent_graph.compose``,
    ``PlanExecutor._merge_result``, ``EvidenceObserver.observe``) pass the
    admitted leaves from ``filter_vector_hits`` first, so there ``vector_rank``
    is the rank after the gate and a dropped vector leaf takes no position.
    Nothing after this call reorders a path.
    """

    merged: dict[str, dict[str, Any]] = {}
    for hit in keyword_hits:
        row = dict(hit)
        row["paths"] = ["keyword"]
        row["keyword_score"] = float(hit.get("score") or 0)
        row["vector_score"] = None
        merged[hit["leaf_id"]] = row
    for hit in vector_hits:
        existing = merged.get(hit["leaf_id"])
        if existing is None:
            row = dict(hit)
            row["paths"] = ["vector"]
            row["keyword_score"] = None
            row["vector_score"] = float(hit.get("score") or 0)
            merged[hit["leaf_id"]] = row
            continue
        if "vector" not in existing["paths"]:
            existing["paths"].append("vector")
        existing["vector_score"] = float(hit.get("score") or 0)
    # Positions are a property of the list each path passed in, not of the
    # merged pool, so the pool filters inside select_citations cannot distort
    # them. A vector gate applied before this call is part of the list: its
    # admitted leaves are ranked 1..n and the dropped ones hold no position.
    keyword_positions = rank_positions(keyword_hits)
    vector_positions = rank_positions(vector_hits)
    for leaf_id, row in merged.items():
        row["keyword_rank"] = keyword_positions.get(leaf_id)
        row["vector_rank"] = vector_positions.get(leaf_id)
    return list(merged.values())


def _complete_limit(hit: dict[str, Any]) -> bool:
    return all(hit.get(name) not in (None, "") for name in ("limit_value", "limit_unit", "limit_condition"))


def _focus_text(query: str) -> str:
    compact = _compact(query)
    for marker in ("什么是", "什么意思", "指的是", "的含义", "含义", "的定义", "定义"):
        compact = compact.replace(marker, "")
    return compact


def select_citations(
    hits: list[dict[str, Any]],
    question_type: str,
    limit: int,
    query: str = "",
) -> list[dict[str, Any]]:
    """Choose leaves whose original text can be cited.

    Exclusive definition/case pools, numeric expression pools, and negation
    pools fall back when empty: constraints restore the pre-filter set;
    negation prefers named ``shall_not``, then any ``shall_not``, then topic
    mentions, then all candidates; exclusive types prefer definition/case,
    then ``clause``, then all; numeric prefers complete limit fields, then
    leaves with a numeric expression, then all.
    """

    from app.question_pipeline import leaf_matches_constraints, special_reading

    reading = special_reading(query) if query else None
    incoming = list(hits)
    fallback_fired: list[str] = []
    if reading is not None and reading.constraints:
        constrained = [hit for hit in incoming if leaf_matches_constraints(hit, reading.constraints)]
        if constrained:
            incoming = constrained
        else:
            fallback_fired.append("constraint")

    if reading is not None and reading.negation_topic:
        topic = reading.negation_topic
        forbid = [hit for hit in incoming if hit.get("obligation") == "shall_not"]
        named = [hit for hit in forbid if topic in _compact(str(hit.get("text") or ""))]
        named_any = [hit for hit in incoming if topic in _compact(str(hit.get("text") or ""))]
        if named:
            pool = named
        elif forbid:
            pool = forbid
            fallback_fired.append("negation_shall_not")
        elif named_any:
            pool = named_any
            fallback_fired.append("negation_topic")
        else:
            pool = incoming
            fallback_fired.append("negation_all")
    else:
        exclusive = _exclusive_leaf_types(question_type)
        if exclusive is not None:
            preferred = [hit for hit in incoming if hit.get("leaf_type") in exclusive]
            focus = _focus_text(query)
            if preferred:
                pool = preferred
                if question_type == "概念原理类" and len(focus) >= 2:
                    named = [hit for hit in preferred if focus in _compact(hit.get("text") or "")]
                    if named:
                        pool = named
            else:
                related = [hit for hit in incoming if hit.get("leaf_type") == "clause"]
                if related:
                    pool = related
                    fallback_fired.append("exclusive_clause")
                else:
                    pool = incoming
                    fallback_fired.append("exclusive_all")
        elif question_type == "数值参数类":
            complete = [hit for hit in incoming if _complete_limit(hit)]
            numbered = [hit for hit in incoming if has_numeric_expression(str(hit.get("text") or ""))]
            if complete:
                pool = complete
            elif numbered:
                pool = numbered
            else:
                pool = incoming
                fallback_fired.append("numeric_all")
        else:
            pool = incoming

    boost = _BOOST_LEAF_TYPES.get(question_type, frozenset())
    priority = _priority_leaf_types(question_type)
    mode = fusion_mode()
    pool.sort(key=lambda hit: _locator_key(str(hit.get("locator") or "")))
    if mode == "rrf":
        scores = _fused_scores(hits, boost, priority)
        pool.sort(key=lambda hit: -scores.get(str(hit.get("leaf_id") or ""), 0.0))
        ranked = _competitive(pool, scores)
        strong_truncated = False
    else:
        pool.sort(key=lambda hit: _rank_key(hit, boost, priority), reverse=True)
        strong = [hit for hit in pool if float(hit.get("keyword_score") or 0) >= _STRONG_KEYWORD_SCORE]
        ranked = strong or pool
        strong_truncated = bool(strong) and len(strong) < len(pool)
    chosen = ranked[: max(1, min(limit, MAX_CITATIONS))]
    _SELECT_DIAGNOSTICS.set(
        {
            "fallback_fired": list(fallback_fired),
            "pool_size_after": len(pool),
            "strong_hit_truncated": strong_truncated,
            "fusion_mode": mode,
            "concept_exclusive_mode": concept_exclusive_mode(),
            "chosen_leaf_ids": [str(hit.get("leaf_id") or "") for hit in chosen],
        }
    )
    return chosen


def _chinese_number(value: str) -> int:
    if value.isdigit():
        return int(value)
    if value == "十":
        return 10
    if "十" in value:
        left, _, right = value.partition("十")
        tens = _CHINESE_DIGITS.get(left, 1) if left else 1
        ones = _CHINESE_DIGITS.get(right, 0) if right else 0
        return tens * 10 + ones
    result = 0
    for char in value:
        result = result * 10 + _CHINESE_DIGITS.get(char, 0)
    return result


def _locator_key(locator: str) -> tuple[int, int, int, int, str]:
    article = _ARTICLE_NUMBER.search(locator)
    item = _ITEM_NUMBER.search(locator)
    method = _METHOD_NUMBER.search(locator)
    return (
        1 if locator.startswith("附件") else 0,
        _chinese_number(article.group(1)) if article else 10_000,
        _chinese_number(item.group(1)) if item else 0,
        int(method.group(1)) if method else 0,
        locator,
    )


def _rank_key(
    hit: dict[str, Any],
    boost: frozenset[str],
    priority: frozenset[str] = frozenset(),
) -> tuple[int, int, float, float, int]:
    """Legacy ordering: strong keyword first, then vector recall, then boost.

    `priority` adds a leading tier that keeps every candidate in the pool.
    An empty priority keeps the previous order exactly.
    """

    keyword = float(hit.get("keyword_score") or 0)
    vector = float(hit.get("vector_score") or 0)
    strong = keyword >= _STRONG_KEYWORD_SCORE
    paths = set(hit.get("paths") or [])
    both = {"keyword", "vector"} <= paths
    semantic = 0.0 if strong else vector + (0.05 if both else 0.0)
    return (
        1 if hit.get("leaf_type") in priority else 0,
        1 if strong else 0,
        keyword if strong else 0.0,
        semantic,
        1 if hit.get("leaf_type") in boost else 0,
    )


def _competitive(pool: list[dict[str, Any]], scores: dict[str, float]) -> list[dict[str, Any]]:
    """Drop candidates that are far behind the best fused score.

    The ratio is relative to the best candidate, so it does not depend on
    either scorer's scale. A ratio of 0 keeps every candidate.
    """

    ratio = _env_float("LNG_FUSION_KEEP_RATIO", DEFAULT_FUSION_KEEP_RATIO)
    if ratio <= 0 or not pool:
        return pool
    best = max(scores.get(str(hit.get("leaf_id") or ""), 0.0) for hit in pool)
    if best <= 0:
        return pool
    return [
        hit
        for hit in pool
        if scores.get(str(hit.get("leaf_id") or ""), 0.0) >= best * ratio
    ]


def _fusion_rrf_k() -> int:
    """Read `LNG_FUSION_RRF_K`, keeping it at 1 or more.

    A misconfigured value must not raise out of the answer path: `fusion_scores`
    rejects a k below 1, so 0 and negatives fall back to 1 and a value that is
    not a finite number falls back to the default.
    """

    raw = _env_float("LNG_FUSION_RRF_K", DEFAULT_FUSION_RRF_K)
    try:
        k = int(raw)
    except (OverflowError, ValueError):
        logger.warning("LNG_FUSION_RRF_K=%s is not a whole number, using %s", raw, DEFAULT_FUSION_RRF_K)
        return int(DEFAULT_FUSION_RRF_K)
    if k < 1:
        logger.warning("LNG_FUSION_RRF_K=%s is below 1, using 1", raw)
        return 1
    return k


def _fused_scores(
    hits: list[dict[str, Any]],
    boost: frozenset[str],
    priority: frozenset[str],
) -> dict[str, float]:
    """Reciprocal rank fusion score per leaf id, from the stored path ranks."""

    keyword_rows = rows_by_rank(hits, "keyword_rank")
    vector_rows = rows_by_rank(hits, "vector_rank")
    if not keyword_rows and not vector_rows:
        # A caller passed raw rows that never went through merge_hits.
        keyword_rows = list(hits)
    wanted = boost | priority
    priority_ids = [
        str(hit.get("leaf_id") or "")
        for hit in hits
        if hit.get("leaf_id") and hit.get("leaf_type") in wanted
    ]
    scores, _order = fusion_scores(
        keyword_rows,
        vector_rows,
        k=_fusion_rrf_k(),
        keyword_weight=_env_float("LNG_FUSION_KEYWORD_WEIGHT", DEFAULT_FUSION_KEYWORD_WEIGHT),
        vector_weight=_env_float("LNG_FUSION_VECTOR_WEIGHT", DEFAULT_FUSION_VECTOR_WEIGHT),
        priority_ids=priority_ids,
        priority_weight=_env_float("LNG_FUSION_PRIORITY_WEIGHT", DEFAULT_FUSION_PRIORITY_WEIGHT),
    )
    return scores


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


def _invoke_graph(
    query: str,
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
    from app.agent_graph import get_agent_graph

    final = get_agent_graph().invoke(
        {
            "query": query,
            "limit": limit,
            "recall": recall,
            "object_ids": list(_object_ids(object_ids)),
        },
        config={
            "configurable": {
                "keyword_search": keyword_search,
                "vector_search": vector_search,
                "ontology_client": ontology_client,
                "ontology_pack": ontology_pack,
                "object_ids": list(_object_ids(object_ids)),
                "l1_reporter": l1,
            }
        },
    )
    result = final["result"]
    return result if isinstance(result, dict) else _store_failed(classify_query(query))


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


def _speech_for_kept(part: dict[str, Any], kept_ids: list[str]) -> str:
    output = part.get("output") if isinstance(part.get("output"), dict) else {}
    citations = output.get("citations") if isinstance(output.get("citations"), list) else []
    kept = [item for item in citations if isinstance(item, dict) and item.get("leaf_id") in kept_ids]
    if not kept:
        return ""
    if len(kept) == len(citations):
        return str(part.get("speech") or "")
    blocks = [f"{item.get('quote') or ''}\n出处：《{item.get('doc_name') or ''}》{item.get('locator') or ''}。" for item in kept]
    return "\n\n".join(blocks)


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


def _prior_user_texts(prior_turn: dict[str, Any]) -> list[str]:
    raw = prior_turn.get("user_texts")
    texts: list[str] = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, str) and item.strip():
                texts.append(item.strip())
    if texts:
        return texts
    question = prior_turn.get("question")
    if isinstance(question, str) and question.strip():
        return [question.strip()]
    return []


def _is_full_question(text: str) -> bool:
    compact = _compact(text)
    if any(compact.startswith(cue) for cue in _OPENING_QUESTION_CUES):
        return True
    return len(compact) >= 8 and any(cue in compact for cue in _FULL_QUESTION_CUES)


def _apply_supplement(base: str, supplement: str) -> str:
    """Attach a short reply such as an equipment name to the earlier question."""

    display = supplement.strip()
    compact_extra = _compact(display)
    if not compact_extra:
        return base
    base = re.sub(r"那台|这台|这个|那个", "", base, count=1)
    compact_base = _compact(base)
    if compact_extra in compact_base:
        return base
    best = ""
    for hint in _EQUIPMENT_HINTS:
        if (
            len(hint) > len(best)
            and hint != compact_extra
            and hint in compact_extra
            and hint in compact_base
            and hint in base
        ):
            best = hint
    if best:
        return base.replace(best, display, 1)
    if "设备" in base:
        return base.replace("设备", display, 1)
    return f"{display}{base.strip()}"


def _merge_prior_piece(base: str, extra: str) -> str:
    extra = extra.strip()
    if not extra:
        return base
    if _is_full_question(extra):
        return extra
    return _apply_supplement(base, extra)


def contextualize_question(query: str, prior_turn: dict[str, Any] | None = None) -> str:
    """Use the earlier question when this turn only adds a short supplement.

    A self-contained new question is kept as written. An empty ``prior_turn``
    leaves the first turn unchanged.
    """

    if not isinstance(prior_turn, dict):
        return query
    texts = _prior_user_texts(prior_turn)
    if not texts:
        return query
    merged = texts[0]
    for extra in texts[1:]:
        merged = _merge_prior_piece(merged, extra)
    return _merge_prior_piece(merged, query)


def answer_question(
    query: str,
    *,
    limit: int = 5,
    recall_limit: int | None = None,
    keyword_search: Any = None,
    vector_search: Any = None,
    ontology_client: Any = None,
    ontology_pack: dict[str, Any] | None = None,
    object_ids: list[str] | None = None,
    conclude: Any = None,
    l1: Any = None,
    l2_planner: Any = None,
    l2_settings: Any = None,
    l2_executor: Any = None,
    prior_turn: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run the six reading steps, then search only the demands that still need evidence.

    ``recall_limit`` overrides the internal keyword/vector recall size. The
    default keeps ``max(min(limit, 5), _RECALL_FLOOR)``. Eval scripts pass
    8/12/15 explicitly; production callers omit it.
    """

    from app.l1.reporter import reporter_or_null
    from app.question_pipeline import understand_question

    if classify_query(query).scope == "knowledge_qa":
        query = contextualize_question(query, prior_turn)
    bounded = max(1, min(limit, MAX_CITATIONS))
    if recall_limit is None:
        recall = max(bounded, _RECALL_FLOOR)
    else:
        recall = max(1, int(recall_limit))
    plan = understand_question(query, object_ids, ontology_pack)
    reporter = reporter_or_null(l1)
    l2_config = _resolve_l2_settings(l2_settings)
    if plan.route == "knowledge" and _l2_planner_enabled(l2_config):
        result = _answer_knowledge_with_l2_attempts(
            query,
            plan,
            limit=bounded,
            recall=recall,
            keyword_search=keyword_search,
            vector_search=vector_search,
            ontology_client=ontology_client,
            ontology_pack=ontology_pack,
            object_ids=object_ids,
            l1=l1,
            reporter=reporter,
            planner=l2_planner,
            settings=l2_config,
            executor=l2_executor,
        )
    else:
        reporter.bind_plan(plan)
        result = _answer_without_l2_plan(
            query,
            plan,
            limit=bounded,
            recall=recall,
            keyword_search=keyword_search,
            vector_search=vector_search,
            ontology_client=ontology_client,
            ontology_pack=ontology_pack,
            object_ids=object_ids,
            l1=l1,
        )
    answer_started = False
    if conclude is not None:
        from app.conclude import attach_conclusion

        result = attach_conclusion(result, query, conclude)
    if (
        l1 is not None
        and plan.route == "knowledge"
        and result.get("status") == "completed"
        and isinstance(result.get("output"), dict)
    ):
        l1.on_step_start("answer", "答案生成")
        answer_started = True
    result = _prepend_premise(result, query)
    if l1 is not None and answer_started:
        l1.on_step_end("answer", "答案生成")
    return result


def _resolve_l2_settings(settings: Any) -> Any:
    """Read the process settings once per request instead of once per helper."""

    if settings is not None:
        return settings
    try:
        from app.config import load_settings

        return load_settings()
    except Exception:
        logger.warning("L2 settings could not be loaded", exc_info=True)
        return None


class L2AttemptAborted(RuntimeError):
    """The task left WORKING, so this attempt must not retry or degrade."""


class RetryableL2Execution(RuntimeError):
    """The executor failed in a way that can spend one remaining L2 attempt."""


def _l2_planner_enabled(settings: Any) -> bool:
    return settings is not None and bool(getattr(settings, "l2_planner_enabled", False))


def _l2_attempt_budget(settings: Any) -> int:
    """Total L2 tries for one knowledge question.

    ``L2_PLANNER_ATTEMPTS`` defaults to 2: the first try, plus one retry after
    a retryable planner or executor failure. It is not ``L2_REPLAN_BUDGET``.
    """

    return max(1, int(getattr(settings, "planner_attempts", 2) or 1))


def _l2_aborted(reporter: Any) -> bool:
    abort = getattr(reporter, "l2_abort", None)
    return callable(abort) and bool(abort())


def _raise_if_l2_aborted(reporter: Any) -> None:
    if _l2_aborted(reporter):
        raise L2AttemptAborted("task is no longer working")


def _answer_without_l2_plan(
    query: str,
    question_plan: Any,
    *,
    limit: int,
    recall: int,
    keyword_search: Any,
    vector_search: Any,
    ontology_client: Any,
    ontology_pack: dict[str, Any] | None,
    object_ids: list[str] | None,
    l1: Any,
) -> dict[str, Any]:
    """Run the existing compound or single-question path with no L2 executor."""

    if question_plan.route == "knowledge" and len(question_plan.demands) > 1:
        return _answer_compound(
            question_plan,
            limit=limit,
            recall=recall,
            keyword_search=keyword_search,
            vector_search=vector_search,
            ontology_client=ontology_client,
            ontology_pack=ontology_pack,
            object_ids=object_ids,
            l1=l1,
        )
    return _invoke_graph(
        query,
        limit=limit,
        recall=recall,
        keyword_search=keyword_search,
        vector_search=vector_search,
        ontology_client=ontology_client,
        ontology_pack=ontology_pack,
        object_ids=object_ids,
        l1=l1,
    )


def _answer_knowledge_with_l2_attempts(
    query: str,
    question_plan: Any,
    *,
    limit: int,
    recall: int,
    keyword_search: Any,
    vector_search: Any,
    ontology_client: Any,
    ontology_pack: dict[str, Any] | None,
    object_ids: list[str] | None,
    l1: Any,
    reporter: Any,
    planner: Any,
    settings: Any,
    executor: Any,
) -> dict[str, Any]:
    """Try L2 up to the configured budget, then keep the existing degrade paths.

    A successful first try publishes one final answer. A retryable failure
    spends one more L2 try and still publishes only that later answer. After
    the budget is gone, a planning failure keeps the rule plan and an
    unrecoverable executor failure enters the existing L1 graph.
    """

    remaining = _l2_attempt_budget(settings)
    path_bound = False
    while remaining > 0:
        _raise_if_l2_aborted(reporter)
        try:
            planned = _take_l2_plan(
                query,
                question_plan,
                object_ids=object_ids,
                ontology_pack=ontology_pack,
                planner=planner,
                settings=settings,
                attempt_limit=remaining,
                reporter=reporter,
            )
        except L2AttemptAborted:
            raise
        except Exception:
            logger.warning(
                "L2 planning or plan publication failed, continuing with the L1 answer path",
                exc_info=True,
            )
            planned = None
        if planned is None:
            break
        task_plan, preflight, used = planned
        remaining = max(0, remaining - max(1, int(used)))
        try:
            _publish_l2_plan(reporter, task_plan)
            if not path_bound:
                reporter.bind_plan(question_plan)
                path_bound = True
        except L2AttemptAborted:
            raise
        except Exception:
            logger.warning(
                "L2 planning or plan publication failed, continuing with the L1 answer path",
                exc_info=True,
            )
            break
        compound_l2_available = executor is None or callable(getattr(executor, "run_task", None))
        if not _l2_executor_enabled(settings) or (
            len(question_plan.demands) > 1 and not compound_l2_available
        ):
            return _answer_without_l2_plan(
                query,
                question_plan,
                limit=limit,
                recall=recall,
                keyword_search=keyword_search,
                vector_search=vector_search,
                ontology_client=ontology_client,
                ontology_pack=ontology_pack,
                object_ids=object_ids,
                l1=l1,
            )
        try:
            _raise_if_l2_aborted(reporter)
            return _execute_l2_plan(
                query,
                task_plan,
                question_plan=question_plan,
                planner=planner,
                preflight=preflight,
                settings=settings,
                question_type=question_plan.demands[0].question_type if question_plan.demands else None,
                limit=limit,
                recall=recall,
                keyword_search=keyword_search,
                vector_search=vector_search,
                ontology_client=ontology_client,
                ontology_pack=ontology_pack,
                object_ids=object_ids,
                l1=l1,
                executor=executor,
            )
        except RetryableL2Execution:
            _raise_if_l2_aborted(reporter)
            if remaining <= 0:
                return _l1_after_executor_failure(
                    query,
                    question_plan,
                    limit=limit,
                    recall=recall,
                    keyword_search=keyword_search,
                    vector_search=vector_search,
                    ontology_client=ontology_client,
                    ontology_pack=ontology_pack,
                    object_ids=object_ids,
                    l1=l1,
                )
            continue
    if not path_bound:
        reporter.bind_plan(question_plan)
    return _answer_without_l2_plan(
        query,
        question_plan,
        limit=limit,
        recall=recall,
        keyword_search=keyword_search,
        vector_search=vector_search,
        ontology_client=ontology_client,
        ontology_pack=ontology_pack,
        object_ids=object_ids,
        l1=l1,
    )


def _publish_l2_plan(reporter: Any, plan: Any) -> None:
    """Publish one executable plan. Failed tries call this only for the plan they keep."""

    bind = getattr(reporter, "bind_l2_plan", None)
    if callable(bind):
        bind(plan)


def _provider_owns_attempt_budget(provider: Any) -> bool:
    return _plan_accepts(provider, "attempt_limit")


def _plan_accepts(provider: Any, name: str) -> bool:
    target = getattr(provider, "plan", None)
    if not callable(target):
        return False
    try:
        parameter = inspect.signature(target).parameters.get(name)
    except (TypeError, ValueError):
        return False
    if parameter is None:
        return False
    return parameter.kind in {
        inspect.Parameter.POSITIONAL_OR_KEYWORD,
        inspect.Parameter.KEYWORD_ONLY,
    }


def _call_planner(
    provider: Any,
    query: str,
    question_plan: Any,
    preflight: Any,
    ontology_pack: dict[str, Any] | None,
    attempt_limit: int | None,
    abort: Any = None,
) -> Any:
    if hasattr(provider, "plan"):
        kwargs: dict[str, Any] = {"ontology_pack": ontology_pack}
        if attempt_limit is not None and _provider_owns_attempt_budget(provider):
            kwargs["attempt_limit"] = attempt_limit
        if abort is not None and _plan_accepts(provider, "abort"):
            kwargs["abort"] = abort
        return provider.plan(query, question_plan, preflight, **kwargs)
    return provider(query, question_plan, preflight)


def _rule_plan_or_none(question_plan: Any, settings: Any, query: str, reason: str) -> Any:
    try:
        return _build_l2_fallback(question_plan, settings, query, reason)
    except Exception:
        logger.warning("L2 rule plan could not be built", exc_info=True)
        return None


def _take_l2_plan(
    query: str,
    question_plan: Any,
    *,
    object_ids: list[str] | None,
    ontology_pack: dict[str, Any] | None,
    planner: Any,
    settings: Any,
    attempt_limit: int,
    reporter: Any,
) -> tuple[Any, Any, int] | None:
    """Return one executable plan and how many tries it consumed.

    The built-in planner spends ``attempt_limit`` inside one call and checks
    cancellation before each provider call. An injected double is called once
    per try. Nothing is published until the caller accepts the plan, so a
    failed try does not become another final result.
    """

    from app.l2.planner import L2Planner, PlannerAborted

    preflight = preflight_query(query, object_ids, ontology_pack)
    provider = planner or L2Planner(settings=settings)
    if _provider_owns_attempt_budget(provider):
        try:
            result = _call_planner(
                provider,
                query,
                question_plan,
                preflight,
                ontology_pack,
                attempt_limit,
                abort=lambda: _l2_aborted(reporter),
            )
        except PlannerAborted:
            raise L2AttemptAborted("task is no longer working") from None
        except Exception:
            logger.warning("L2 Planner call failed, using the rule fallback", exc_info=True)
            plan = _rule_plan_or_none(question_plan, settings, query, "planner_unavailable")
            if plan is None:
                return None
            return plan, preflight, attempt_limit
        used = max(1, int(getattr(result, "attempts_used", 1) or 1))
        plan, reason = _coerce_l2_plan(result, question_plan, settings)
        if plan is None:
            plan = _rule_plan_or_none(question_plan, settings, query, reason)
            if plan is None:
                return None
            return plan, preflight, attempt_limit
        return plan, preflight, min(used, attempt_limit)

    used = 0
    last_reason = "planner_unavailable"
    while used < attempt_limit:
        _raise_if_l2_aborted(reporter)
        try:
            result = _call_planner(
                provider,
                query,
                question_plan,
                preflight,
                ontology_pack,
                None,
            )
        except Exception:
            logger.warning("L2 Planner call failed, using the rule fallback", exc_info=True)
            used += 1
            last_reason = "planner_unavailable"
            continue
        used += max(1, int(getattr(result, "attempts_used", 1) or 1))
        plan, reason = _coerce_l2_plan(result, question_plan, settings)
        if plan is None:
            last_reason = reason
            continue
        return plan, preflight, min(used, attempt_limit)
    plan = _rule_plan_or_none(question_plan, settings, query, last_reason)
    if plan is None:
        return None
    return plan, preflight, attempt_limit


def _l2_executor_enabled(settings: Any) -> bool:
    """Whether a published plan should drive retrieval instead of the L1 graph."""

    if settings is None:
        return False
    return bool(getattr(settings, "l2_executor_enabled", False))


def _execute_l2_plan(
    query: str,
    task_plan: Any,
    *,
    question_plan: Any = None,
    planner: Any = None,
    preflight: Any = None,
    settings: Any = None,
    question_type: str | None,
    limit: int,
    recall: int,
    keyword_search: Any,
    vector_search: Any,
    ontology_client: Any,
    ontology_pack: dict[str, Any] | None,
    object_ids: list[str] | None,
    l1: Any,
    executor: Any = None,
) -> dict[str, Any]:
    """Run the validated plan, falling back once to the L1 graph on failure."""

    try:
        from app.l2.executor import PlanExecutor

        runner = executor
        if runner is None:
            runner = PlanExecutor(
                keyword_search=keyword_search,
                vector_search=vector_search,
                ontology_client=ontology_client,
                ontology_pack=ontology_pack,
                reporter=l1,
                step_timeout_seconds=getattr(settings, "l2_step_timeout_seconds", None),
            )
        if planner is None and settings is not None:
            from app.l2.planner import L2Planner

            planner = L2Planner(settings=settings)
        kwargs = {
            "query": query,
            "limit": limit,
            "recall": recall,
            "question_type": question_type,
            "object_ids": object_ids,
        }
        if callable(getattr(runner, "run_task", None)):
            outcome = runner.run_task(
                task_plan,
                question_plan=question_plan,
                planner=planner,
                preflight=preflight,
                **kwargs,
            )
        elif hasattr(runner, "run"):
            outcome = runner.run(task_plan, **kwargs)
        else:
            outcome = runner(task_plan, **kwargs)
        result = getattr(outcome, "result", outcome)
        if isinstance(result, dict):
            return result
        logger.warning("L2 executor returned no result")
        raise RetryableL2Execution("executor returned no result")
    except (RetryableL2Execution, L2AttemptAborted):
        raise
    except Exception as exc:
        if _l2_aborted(l1):
            raise L2AttemptAborted("task is no longer working") from exc
        if _execution_failure_is_retryable(exc):
            logger.warning("L2 executor failed with a retryable error", exc_info=True)
            raise RetryableL2Execution(str(exc)) from exc
        logger.warning("L2 executor failed, falling back to the L1 graph", exc_info=True)

    return _l1_after_executor_failure(
        query,
        question_plan,
        limit=limit,
        recall=recall,
        keyword_search=keyword_search,
        vector_search=vector_search,
        ontology_client=ontology_client,
        ontology_pack=ontology_pack,
        object_ids=object_ids,
        l1=l1,
    )


def _execution_failure_is_retryable(exc: BaseException) -> bool:
    """Retry timeouts and explicit transient executor failures.

    ``PlanExecutionError`` means the plan cannot be run as written. That stays
    on the existing L1 graph and does not spend another L2 attempt.
    """

    from app.l2.executor import PlanExecutionError, RetryableExecutionError

    if isinstance(exc, RetryableExecutionError):
        return True
    if isinstance(exc, PlanExecutionError):
        return False
    return isinstance(exc, (TimeoutError, OSError))


def _l1_after_executor_failure(
    query: str,
    question_plan: Any,
    *,
    limit: int,
    recall: int,
    keyword_search: Any,
    vector_search: Any,
    ontology_client: Any,
    ontology_pack: dict[str, Any] | None,
    object_ids: list[str] | None,
    l1: Any,
) -> dict[str, Any]:
    """Enter the existing L1 graph after the L2 executor cannot continue."""

    _raise_if_l2_aborted(l1)
    if question_plan is not None and len(question_plan.demands) > 1:
        return _answer_compound(
            question_plan,
            limit=limit,
            recall=recall,
            keyword_search=keyword_search,
            vector_search=vector_search,
            ontology_client=ontology_client,
            ontology_pack=ontology_pack,
            object_ids=object_ids,
            l1=l1,
        )
    return _invoke_graph(
        query,
        limit=limit,
        recall=recall,
        keyword_search=keyword_search,
        vector_search=vector_search,
        ontology_client=ontology_client,
        ontology_pack=ontology_pack,
        object_ids=object_ids,
        l1=l1,
    )


def _coerce_l2_plan(result: Any, question_plan: Any, settings: Any) -> tuple[Any, str]:
    """Accept a validated PlannerResult or a small injected provider double."""

    from app.l2.models import TaskPlan

    if isinstance(result, (TaskPlan, str, dict)):
        candidate = result
    else:
        candidate = getattr(result, "plan", None)
    if not isinstance(candidate, (TaskPlan, str, dict)):
        return None, str(getattr(result, "fallback_reason", None) or "planner_unavailable")
    from app.l2.validator import parse_task_plan

    try:
        plan = parse_task_plan(
            candidate,
            question_plan=question_plan,
            max_steps_per_demand=int(getattr(settings, "l2_max_steps_per_demand", 8)),
            max_steps_per_task=int(getattr(settings, "l2_max_steps_per_task", 16)),
            replan_budget=int(getattr(settings, "l2_replan_budget", 1)),
            retrieve_parallelism=int(getattr(settings, "l2_retrieve_parallelism", 2)),
            planner_attempts=max(1, int(getattr(settings, "planner_attempts", 2))),
        )
        return plan, "planner_unavailable"
    except Exception as exc:
        code = getattr(exc, "code", "")
        reasons = {
            "invalid_json": "planner_invalid_json",
            "schema_missing": "planner_invalid_json",
            "required_path_missing": "required_path_missing",
            "illegal_action": "unsupported_capability",
            "path_not_allowed": "unsupported_capability",
            "unsupported_capability": "unsupported_capability",
        }
        return None, reasons.get(code, "plan_validation_failed")


def _build_l2_fallback(question_plan: Any, settings: Any, query: str, reason: str) -> Any:
    from app.l2.validator import build_rule_fallback_plan

    return build_rule_fallback_plan(
        question_plan,
        fallback_reason=reason,
        goal=query,
        max_steps_per_demand=int(getattr(settings, "l2_max_steps_per_demand", 8)),
        max_steps_per_task=int(getattr(settings, "l2_max_steps_per_task", 16)),
        replan_budget=int(getattr(settings, "l2_replan_budget", 1)),
        retrieve_parallelism=int(getattr(settings, "l2_retrieve_parallelism", 2)),
        planner_attempts=max(1, int(getattr(settings, "planner_attempts", 2))),
    )

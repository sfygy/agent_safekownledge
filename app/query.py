"""Answer one question from the internal graph.

Path 1, path 2, and path 3 run together for a knowledge question. The spoken
answer is assembled from KingbaseES leaf text. Numbers and obligation words
stay inside those sentences; this module does not paraphrase them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any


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

_BOILERPLATE = (
    "库中没有找到与该问题对应的现行条款。",
    "库中没有对应案例。",
    "库中无定义。",
    "这个问题交给应急处置。",
    "这个问题交给实时或统计查询。",
    "现行文件对同一事项说法不一致，请对照原文判断。",
    "另一份文件要求较宽。",
    "知识库暂时不可用。",
)

_EMERGENCY_MARKERS = ("这边漏了", "闻到", "着火", "起火", "爆炸了", "有人受伤", "紧急停")
_REALTIME_MARKERS = ("现在", "本月", "这个月", "今天", "多少吨", "实时", "未关闭", "统计")

# First match wins. Scope is decided before these rules.
_QUESTION_TYPE_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("案例经验类", ("案例", "事故通报", "曾经发生")),
    ("比较差异类", ("区别", "差异", "不同点", "比较")),
    ("查找定位类", ("哪一条", "第几条", "在哪一", "哪个文件")),
    ("职责归属类", ("谁负责", "谁审批", "职责", "由谁", "哪个岗位")),
    ("是否判定类", ("能不能", "可不可以", "是否可以", "能否", "允许", "禁止")),
    ("数值参数类", ("多少", "几级", "范围", "限值", "不低于", "不超过", "浓度")),
    ("流程步骤类", ("怎么", "如何", "步骤", "流程", "处置", "怎么办")),
    ("概念原理类", ("什么是", "什么意思", "含义", "定义", "指的是")),
    ("物料设备属性类", ("材质", "属性", "规格")),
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

_LOWER_BOUND = re.compile(r"不低于|不小于|大于等于|不少于|以上")
_UPPER_BOUND = re.compile(r"不超过|不高于|不大于|小于等于|以下")


@dataclass(frozen=True)
class QueryIntent:
    scope: str
    question_type: str | None
    suggest_intent: str | None


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", text)


def classify_query(query: str) -> QueryIntent:
    """Split emergency and realtime questions from the ten knowledge types."""

    compact = _compact(query.strip())
    if any(marker in compact for marker in _EMERGENCY_MARKERS):
        return QueryIntent("emergency", None, "emergency")
    if any(marker in compact for marker in _REALTIME_MARKERS):
        return QueryIntent("realtime_query", None, "realtime_query")
    for question_type, markers in _QUESTION_TYPE_RULES:
        if any(marker in compact for marker in markers):
            return QueryIntent("knowledge_qa", question_type, None)
    return QueryIntent("knowledge_qa", "条款规定类", None)


_VAGUE_REFERENCE = re.compile(r"(那台|这个|那个)([\u4e00-\u9fff]{1,8})")
_EQUIPMENT_TAG = re.compile(r"(?:[A-Za-z]{1,8}-?\d+|\d+号|[一二三四五六七八九十]+号)")
_COMPOUND_CUES = ("什么时候", "什么", "谁", "何时", "要记", "由谁")
_NEGATIVE_MARKERS = ("可以不", "不可以", "不能", "什么情况下不")
_PREMISE_TOKEN = re.compile(
    r"\d+(?:\.\d+)?(?:小时|天|次|级)?|[一二三四五六七八九十百]+(?:小时|天|次|级)?|每年|每月|每周|每天|一次"
)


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


def _object_ids(values: list[str] | None) -> tuple[str, ...]:
    if not values:
        return ()
    return tuple(item.strip() for item in values if isinstance(item, str) and item.strip())


def _compound_parts(query: str) -> tuple[str, ...]:
    parts = [part.strip(" ？?。") for part in query.split("、")]
    parts = [part for part in parts if part]
    if len(parts) < 2:
        return ()
    if all(any(cue in part for cue in _COMPOUND_CUES) for part in parts):
        return tuple(parts)
    return ()


def _negative_topic(compact: str) -> str:
    for marker in _NEGATIVE_MARKERS:
        if marker not in compact:
            continue
        topic = compact.split(marker, 1)[1].strip("？?。的")
        if len(topic) >= 2:
            return topic
    return ""


def _premise_tokens(compact: str) -> tuple[str, ...]:
    confirmed = "是不是" in compact or ("不是" in compact and "吗" in compact) or "可以了吧" in compact
    if not confirmed:
        return ()
    found: list[str] = []
    for token in _PREMISE_TOKEN.findall(compact):
        if token and token not in found:
            found.append(token)
    return tuple(found)


def _needs_clarify(compact: str, object_ids: tuple[str, ...]) -> bool:
    if object_ids or _EQUIPMENT_TAG.search(compact):
        return False
    return _VAGUE_REFERENCE.search(compact) is not None


def preflight_query(query: str, object_ids: list[str] | None = None) -> Preflight:
    """Classify one turn before search. The model is not asked."""

    intent = classify_query(query)
    ids = _object_ids(object_ids)
    if intent.scope != "knowledge_qa":
        return Preflight(intent.scope)
    compact = _compact(query)
    if _needs_clarify(compact, ids):
        return Preflight("clarify")
    topic = _negative_topic(compact)
    tokens = _premise_tokens(compact)
    parts = _compound_parts(query)
    return Preflight(
        "knowledge",
        compound=bool(parts),
        negative=bool(topic),
        false_premise=bool(tokens),
        sub_questions=parts,
        topic=topic,
        premise_tokens=tokens,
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
    return [hit for hit in vector_hits if hit.get("leaf_id") in keyword_ids]


def merge_hits(
    keyword_hits: list[dict[str, Any]],
    vector_hits: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Keep one row per leaf id and record which paths found it."""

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

    Definitions and cases do not fall back to other leaf types. Numeric
    questions prefer leaves that already carry value, unit, and condition.
    """

    exclusive = _EXCLUSIVE_LEAF_TYPES.get(question_type)
    if exclusive is not None:
        pool = [hit for hit in hits if hit.get("leaf_type") in exclusive]
        focus = _focus_text(query)
        if question_type == "概念原理类" and len(focus) >= 2:
            named = [hit for hit in pool if focus in _compact(hit.get("text") or "")]
            if named:
                pool = named
    elif question_type == "数值参数类":
        complete = [hit for hit in hits if _complete_limit(hit)]
        numbered = [hit for hit in hits if re.search(r"\d", hit.get("text") or "")]
        pool = complete or numbered
    else:
        pool = list(hits)

    boost = _BOOST_LEAF_TYPES.get(question_type, frozenset())
    pool.sort(key=lambda hit: _locator_key(str(hit.get("locator") or "")))
    pool.sort(key=lambda hit: _rank_key(hit, boost), reverse=True)
    strong = [hit for hit in pool if float(hit.get("keyword_score") or 0) >= _STRONG_KEYWORD_SCORE]
    ranked = strong or pool
    return ranked[: max(1, min(limit, MAX_CITATIONS))]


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


def _rank_key(hit: dict[str, Any], boost: frozenset[str]) -> tuple[int, float, float, int]:
    keyword = float(hit.get("keyword_score") or 0)
    vector = float(hit.get("vector_score") or 0)
    strong = keyword >= _STRONG_KEYWORD_SCORE
    paths = set(hit.get("paths") or [])
    both = {"keyword", "vector"} <= paths
    semantic = 0.0 if strong else vector + (0.05 if both else 0.0)
    return (
        1 if strong else 0,
        keyword if strong else 0.0,
        semantic,
        1 if hit.get("leaf_type") in boost else 0,
    )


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


def unquoted_residue(speech: str, quotes: list[str]) -> str:
    """Return any speech text that is not a quote, a source line, or boilerplate."""

    kept = [line for line in speech.splitlines() if not line.startswith("出处：")]
    body = "\n".join(kept)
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
    if not chosen:
        output = _empty_output(intent.question_type, paths_used, None)
        return _completed(_not_found_speech(intent.question_type), output)

    conflicts = find_conflicts(chosen)
    speech = compose_speech(chosen, conflicts)
    quotes = [hit["text"] for hit in chosen]
    if unquoted_residue(speech, quotes):
        output = _empty_output(intent.question_type, paths_used, None)
        return _completed(_not_found_speech(intent.question_type), output)

    output = {
        "answer_status": "conflict" if conflicts else "answered",
        "question_type": intent.question_type,
        "paths_used": paths_used,
        "citations": [_citation(hit) for hit in chosen],
        "conflicts": conflicts,
        "suggest_intent": None,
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
    speech = "这个问题交给应急处置。" if intent.scope == "emergency" else "这个问题交给实时或统计查询。"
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


def answer_question(
    query: str,
    *,
    limit: int = 5,
    keyword_search: Any = None,
    vector_search: Any = None,
    ontology_client: Any = None,
    ontology_pack: dict[str, Any] | None = None,
    object_ids: list[str] | None = None,
    conclude: Any = None,
) -> dict[str, Any]:
    """Classify locally and invoke the internal graph for this one question.

    The graph runs path 1, path 2, and path 3 together. Path 1 may record leaf
    ids. Those ids are not citations. Quotes still come from keyword hits and
    from vector hits that pass the question-type rule.
    """

    from app.agent_graph import get_agent_graph

    bounded = max(1, min(limit, MAX_CITATIONS))
    recall = max(bounded, _RECALL_FLOOR)
    reading = preflight_query(query, object_ids)
    final = get_agent_graph().invoke(
        {
            "query": query,
            "limit": bounded,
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
                "preflight": reading,
            }
        },
    )
    result = final["result"]
    if conclude is not None:
        from app.conclude import attach_conclusion

        result = attach_conclusion(result, query, conclude)
    return result

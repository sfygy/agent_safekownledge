"""Leaf classification, tag extraction, and limit extraction rules."""

from __future__ import annotations

import hashlib
import re

from app.leaf_splitter.domain_data import CHAPTER_RANGES, OBLIGATION_TERMS, SECTION_RANGES
from app.leaf_splitter.patterns import _chinese_number
from app.leaf_splitter.pdf_reader import _normalize_text
from app.leaf_splitter.section_parser import RawLeaf

_OBLIGATION_PATTERNS = tuple(
    (name, re.compile("|".join(re.escape(term) for term in terms)))
    for name, terms in OBLIGATION_TERMS
)


def _ordered_terms(text: str, terms: tuple[str, ...]) -> list[str]:
    compact_text = text.replace(" ", "")
    matches: list[tuple[int, int, str]] = []
    for order, term in enumerate(terms):
        index = compact_text.find(term.replace(" ", ""))
        if index >= 0:
            matches.append((index, order, term))
    return [term for _, _, term in sorted(matches)]


def _infer_obligation(text: str) -> str:
    for name, pattern in _OBLIGATION_PATTERNS:
        if pattern.search(text):
            return name
    return ""


def _article_number(locator: str) -> int | None:
    match = re.search(r"第([一二三四五六七八九十百零]+)条", locator)
    return _chinese_number(match.group(1)) if match else None


def _classify_locator(locator: str) -> tuple[str, str]:
    if locator.startswith("附件1/"):
        return "第六章 附件", "附件1 泄漏风险等级表"
    if locator.startswith("附件2/"):
        return "第六章 附件", "附件2 泄漏检测常用方法"
    article_number = _article_number(locator)
    if article_number is None:
        return "", ""
    chapter = next(
        (title for start, end, title in CHAPTER_RANGES if start <= article_number <= end),
        "",
    )
    section = next(
        (title for start, end, title in SECTION_RANGES if start <= article_number <= end),
        "",
    )
    return chapter, section


def _title_name(locator: str) -> str:
    chapter, section = _classify_locator(locator)
    return f"{chapter}{section}" if section else chapter


def _subitem_number(locator: str) -> str | None:
    match = re.search(r"条（([一二三四五六七八九十百零]+)）", locator)
    return match.group(1) if match else None


def _subitem_condition(text: str, subitem: str) -> str:
    marker = f"（{subitem}）"
    content = text.split(marker, 1)[1] if marker in text else text
    condition = content.split("：", 1)[1] if "：" in content else content
    return _normalize_text(condition)


def _extract_limit(raw_leaf: RawLeaf) -> dict[str, str] | None:
    if raw_leaf.split_rule == "attachment1_matrix":
        match = re.fullmatch(r"附件1/区域([123]区)/位置([一二三四]级)", raw_leaf.locator)
        value_match = re.search(r"泄漏风险等级为([IV]+)", raw_leaf.text)
        if match and value_match:
            return {
                "limit_name": "泄漏风险等级",
                "limit_value": value_match.group(1),
                "limit_unit": "级",
                "limit_condition": f"区域级别为{match.group(1)}且密封点位置级别为{match.group(2)}",
            }
        return None

    article_number = _article_number(raw_leaf.locator)
    subitem = _subitem_number(raw_leaf.locator)
    if article_number == 13 and subitem in {"一", "二", "三"}:
        value = {"一": "1", "二": "2", "三": "3"}[subitem]
        return {
            "limit_name": "所在区域级别",
            "limit_value": value,
            "limit_unit": "区",
            "limit_condition": _subitem_condition(raw_leaf.text, subitem),
        }
    if article_number == 14 and subitem in {"一", "二", "三", "四"}:
        value = {"一": "1", "二": "2", "三": "3", "四": "4"}[subitem]
        return {
            "limit_name": "密封点位置级别",
            "limit_value": value,
            "limit_unit": "级",
            "limit_condition": _subitem_condition(raw_leaf.text, subitem),
        }
    if article_number == 19 and "48" in raw_leaf.text and "小时" in raw_leaf.text:
        return {
            "limit_name": "平稳运行后加密巡检持续时间",
            "limit_value": "48",
            "limit_unit": "小时",
            "limit_condition": "升压结束且平稳运行后",
        }
    return None


def _classify_leaf_type(raw_leaf: RawLeaf, limit: dict[str, str] | None) -> str:
    if raw_leaf.split_rule == "attachment2_method":
        return "step"
    if limit is not None:
        return "limit"
    article_number = _article_number(raw_leaf.locator)
    if article_number == 3:
        return "definition"
    if article_number in {4, 5, 6, 7, 30, 31, 32}:
        return "responsibility"
    return "clause"


def _question_types(leaf_type: str, text: str) -> list[str]:
    if leaf_type == "definition":
        result = ["概念原理类"]
    elif leaf_type == "responsibility":
        result = ["职责归属类", "条款规定类"]
    elif leaf_type == "limit":
        result = ["数值参数类", "物料设备属性类"]
    elif leaf_type == "step":
        result = ["流程步骤类"]
    else:
        result = ["条款规定类"]
    if "是否" in text and "是否判定类" not in result:
        result.append("是否判定类")
    return result


def _stable_leaf_id(doc_id: str, locator: str) -> str:
    """Build an ID from the document version and source locator.

    Keeping the text out of the key lets a reviewer correct transcription or
    tags without changing the identity of an already located leaf.
    """

    payload = f"{doc_id}\n{locator}".encode("utf-8")
    digest = hashlib.sha256(payload).hexdigest()[:12]
    return f"kb-safety-2026-{digest}"

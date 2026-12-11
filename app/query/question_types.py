"""The ten question types and the Chinese numeric / locator reading.

``question_type_for`` runs after the scope split: the first rule whose cue
word occurs in the compacted question wins, and a question with no cue word
is a clause question. The numeric and locator readers support pool admission
and document order.
"""

from __future__ import annotations

import re

from app.query.rules import _QUESTION_TYPE_RULES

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


def question_type_for(compact: str) -> str:
    """Return the first matching knowledge type, or the clause type."""

    for question_type, markers in _QUESTION_TYPE_RULES:
        if any(marker in compact for marker in markers):
            return question_type
    return "条款规定类"


def has_numeric_expression(text: str) -> bool:
    """True when the leaf text carries Arabic digits or a Chinese numeric phrase."""

    body = text or ""
    return bool(_ARABIC_DIGIT.search(body) or _CN_NUMERIC.search(body))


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

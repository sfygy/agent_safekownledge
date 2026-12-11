"""Source-line patterns and Chinese numerals shared by the splitter stages."""

from __future__ import annotations

import re


ARTICLE_PATTERN = re.compile(r"^(第[一二三四五六七八九十百零]+条)(.*)$")
SUBITEM_PATTERN = re.compile(r"（([一二三四五六七八九十百零]+)）")
NESTED_NUMBER_PATTERN = re.compile(r"(?<![A-Za-z0-9])([0-9]+)\.")
METHOD_PATTERN = re.compile(r"^([0-9]+)\.(.*)$")
CHINESE_DIGITS = {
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


def _chinese_number(value: str) -> int:
    if value.isdigit():
        return int(value)
    if value == "十":
        return 10
    if "十" in value:
        left, _, right = value.partition("十")
        tens = CHINESE_DIGITS.get(left, 1) if left else 1
        ones = CHINESE_DIGITS.get(right, 0) if right else 0
        return tens * 10 + ones
    result = 0
    for char in value:
        result = result * 10 + CHINESE_DIGITS.get(char, 0)
    return result

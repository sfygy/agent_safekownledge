"""Attachment parsing: the risk-level matrix and the leak-detection methods."""

from __future__ import annotations

import re

from app.leaf_splitter.patterns import METHOD_PATTERN
from app.leaf_splitter.pdf_reader import SourceLine, _normalize_text
from app.leaf_splitter.section_parser import RawLeaf


def _attachment_lines(lines: list[SourceLine], attachment: str) -> list[SourceLine]:
    start = next((index for index, line in enumerate(lines) if line.text == attachment), None)
    if start is None:
        return []
    next_start = next(
        (index for index in range(start + 1, len(lines)) if lines[index].text in {"附件1", "附件2"}),
        len(lines),
    )
    return lines[start:next_start]


def _parse_attachment_one(lines: list[SourceLine]) -> list[RawLeaf]:
    attachment_lines = _attachment_lines(lines, "附件1")
    if not attachment_lines:
        return []
    areas = [
        _normalize_text(line.text).replace(" ", "")
        for line in attachment_lines
        if re.fullmatch(r"[123]\s*区", line.text)
    ]
    leaves: list[RawLeaf] = []
    for index, line in enumerate(attachment_lines):
        row_match = re.fullmatch(r"([一二三四]级)", line.text)
        if not row_match:
            continue
        values = [
            _normalize_text(value.text)
            for value in attachment_lines[index + 1 : index + 4]
        ]
        if len(values) != 3 or any(value not in {"I", "II", "III"} for value in values):
            continue
        for area, value in zip(areas, values):
            locator = f"附件1/区域{area}/位置{row_match.group(1)}"
            text = (
                f"附件1泄漏风险等级表：区域级别为{area}、密封点位置级别为{row_match.group(1)}时，"
                f"泄漏风险等级为{value}。"
            )
            leaves.append(
                RawLeaf(
                    locator=locator,
                    text=text,
                    page_start=line.page,
                    page_end=line.page,
                    split_rule="attachment1_matrix",
                )
            )
    return leaves


def _parse_attachment_two(lines: list[SourceLine]) -> list[RawLeaf]:
    attachment_lines = _attachment_lines(lines, "附件2")
    if not attachment_lines:
        return []
    methods: list[tuple[str, int, str]] = []
    current_number: str | None = None
    current_page: int | None = None
    current_parts: list[str] = []
    for line in attachment_lines:
        match = METHOD_PATTERN.match(line.text)
        if match:
            if current_number is not None and current_page is not None:
                methods.append((current_number, current_page, _normalize_text("".join(current_parts))))
            current_number = match.group(1)
            current_page = line.page
            current_parts = [match.group(2)]
        elif current_number is not None:
            current_parts.append(line.text)
    if current_number is not None and current_page is not None:
        methods.append((current_number, current_page, _normalize_text("".join(current_parts))))

    return [
        RawLeaf(
            locator=f"附件2/方法{number}",
            text=f"泄漏检测常用方法。{method}",
            page_start=page,
            page_end=page,
            split_rule="attachment2_method",
        )
        for number, page, method in methods
    ]

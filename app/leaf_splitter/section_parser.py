"""Article and sub-clause parsing for the leakage-management source."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.leaf_splitter.patterns import (
    ARTICLE_PATTERN,
    NESTED_NUMBER_PATTERN,
    SUBITEM_PATTERN,
    _chinese_number,
)
from app.leaf_splitter.pdf_reader import SourceLine, _join_lines, _normalize_text


@dataclass(frozen=True)
class RawLeaf:
    locator: str
    text: str
    page_start: int
    page_end: int
    split_rule: str


def _parse_articles(lines: list[SourceLine]) -> list[dict[str, Any]]:
    articles: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for line in lines:
        if line.text == "附件1" or line.text == "附件2" or line.text.startswith("附件：1."):
            break
        match = ARTICLE_PATTERN.match(line.text)
        if match:
            if current is not None:
                current["page_end"] = current["lines"][-1].page
                articles.append(current)
            article_marker = match.group(1)
            current = {
                "marker": article_marker,
                "number": _chinese_number(article_marker[1:-1]),
                "page_start": line.page,
                "page_end": line.page,
                "lines": [SourceLine(page=line.page, text=match.group(2))]
                if match.group(2)
                else [],
            }
            continue
        if current is not None:
            current["lines"].append(line)
    if current is not None:
        current["page_end"] = current["lines"][-1].page if current["lines"] else current["page_start"]
        articles.append(current)
    return articles


def _context_prefix(prefix: str) -> str:
    # Article titles are source text and carry the semantic context needed by
    # each child leaf. Keep them in the leaf text instead of treating them as
    # disposable formatting.
    return _normalize_text(prefix)


def _compose_text(context: str, marker: str, content: str) -> str:
    content = _normalize_text(content)
    parts = [part for part in (context, marker + content) if part]
    return _normalize_text("".join(parts))


def _split_article(article: dict[str, Any]) -> list[RawLeaf]:
    body = _join_lines(article["lines"])
    if not body:
        return []
    subitems = list(SUBITEM_PATTERN.finditer(body))
    if not subitems:
        return [
            RawLeaf(
                locator=article["marker"],
                text=body,
                page_start=article["page_start"],
                page_end=article["page_end"],
                split_rule="article",
            )
        ]

    context = _context_prefix(body[: subitems[0].start()])
    leaves: list[RawLeaf] = []
    for index, subitem in enumerate(subitems):
        content_start = subitem.end()
        content_end = subitems[index + 1].start() if index + 1 < len(subitems) else len(body)
        content = body[content_start:content_end]
        marker = subitem.group(0)
        nested = list(NESTED_NUMBER_PATTERN.finditer(content))
        if nested:
            parent_prefix = content[: nested[0].start()]
            for nested_index, number in enumerate(nested):
                nested_end = nested[nested_index + 1].start() if nested_index + 1 < len(nested) else len(content)
                nested_text = content[number.start() : nested_end]
                full_text = _compose_text(context, marker, parent_prefix + nested_text)
                leaves.append(
                    RawLeaf(
                        locator=f"{article['marker']}{marker}{number.group(1)}.",
                        text=full_text,
                        page_start=article["page_start"],
                        page_end=article["page_end"],
                        split_rule="nested_number",
                    )
                )
            continue

        leaves.append(
            RawLeaf(
                locator=f"{article['marker']}{marker}",
                text=_compose_text(context, marker, content),
                page_start=article["page_start"],
                page_end=article["page_end"],
                split_rule="subclause",
            )
        )
    return leaves

"""Format citation labels without modifying retrieval or evaluation keys."""

import re

from app.citation_fields import position


class InvalidCitation(ValueError):
    """Public diagnostic containing only a citation index and field name."""


_STANDARD_NAME = re.compile(
    r"(HG_T|SYㄍT|Q_GGW|HG/T|SY/T|Q/GGW)\s+(\d+(?:\.\d+)*[-—]\d{4})\s*(.+)"
)


def _display_document(name: str) -> str:
    standard = _STANDARD_NAME.fullmatch(name)
    if standard:
        prefix, number, title = standard.groups()
        prefix = prefix.replace("_", "/").replace("ㄍ", "/")
        title = title.replace("(LNG)", "（LNG）")
        return f"《{title}》（{prefix} {number}）"

    # Only this known export has a redundant trailing file suffix.
    if name == "深圳LNG接收站资产完整性管理方案-2025年度-V3版-1":
        return "《深圳LNG接收站资产完整性管理方案》（2025年度，V3版）"

    version = re.fullmatch(r"(.+)_v(\d{4})", name)
    if version and version[2] in version[1]:
        name = version[1]
    title, _, alias = name.partition("_")
    short_title, marker, version_text = alias.partition("（")
    if short_title and title.endswith(short_title):
        name = title + marker + version_text
    revision = re.fullmatch(r"(.+)(（\d{4}(?:修正|修订)）)", name)
    if revision:
        return f"《{revision[1]}》{revision[2]}"
    return f"《{name}》"


_CHINESE_LEVEL = re.compile(r"第[一二三四五六七八九十百千万零〇两0-9]+[编章节条款项]")
_NUMBER = re.compile(r"(?<!\S)\d+(?:\.\d+)*(?=\s|$)")


def _chapter_path(title: str, article: str) -> list[str]:
    """Use the locator as the authority if a title names another article."""
    path = []
    levels = list(_CHINESE_LEVEL.finditer(title))
    for index, level in enumerate(levels):
        end = levels[index + 1].start() if index + 1 < len(levels) else len(title)
        heading = title[level.start():end].strip()
        if level.group() == article:
            return [*path, heading]
        if level.group().endswith(("条", "款", "项")):
            break
        if not path or path[-1] != heading:
            path.append(heading)
    return [*path, article]


def _numbered_path(title: str, number: str, standard: bool) -> list[str]:
    """Keep only named ancestors of the exact clause, e.g. 6 and 6.2 for 6.2.1."""
    levels = list(_NUMBER.finditer(title))
    parents = []
    caption = ""
    for index, level in enumerate(levels):
        code = level.group()
        end = levels[index + 1].start() if index + 1 < len(levels) else len(title)
        label = title[level.end():end].strip()
        if code == number:
            caption = label
            break
        if label and number.startswith(code + ".") and f"{code} {label}" not in parents:
            parents.append(f"{code} {label}")
    if standard:
        unit = "章" if number.isdigit() else "条"
        number = f"第{number}{unit}"
    return [*parents, f"{number} {caption}".rstrip()]


def citation_line(item):
    if item.get("has_v4_map"):
        return f"出处：{_display_document(item['doc_name'])}{position(item)}"
    return source_line(item["doc_name"], item["locator"], item.get("title_name") or "")


def source_line(name: str, locator: str, title_name: str = "") -> str:
    """Enrich a short locator and preserve already complete paths and disambiguators."""
    parts: list[str] = []
    for segment in locator.removeprefix(name + "·").split("·"):
        segment = segment.strip()
        if segment and (not parts or segment != parts[-1]):
            parts.append(segment)
    if not parts:
        raise InvalidCitation("引用缺少有效条款定位。")
    if len(parts) > 1 and len(parts[0]) >= 4 and name.endswith(parts[0]):
        parts.pop(0)

    title = re.sub(r"\s*(?:>|·)\s*", " ", title_name).strip()
    first = parts[0]
    if _CHINESE_LEVEL.fullmatch(first):
        parts[:1] = _chapter_path(title, first)
    elif _NUMBER.fullmatch(first):
        parts[:1] = _numbered_path(title, first, bool(_STANDARD_NAME.fullmatch(name)))
    elif first.startswith("附录") and first in title:
        table = title.partition(first)[2].strip()
        if len(parts) > 1:
            table = table.removesuffix(parts[-1]).strip()
        if table.startswith("表") and table not in parts:
            parts.insert(1, table)
    position = " · ".join(parts)
    return f"出处：{_display_document(name)}{position}"

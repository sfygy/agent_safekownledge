"""Deterministic business-level leaf splitting for the leakage-management PDF."""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pymupdf

from app.leaf_schema import LEAF_FIELDS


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

DOC_NAME = "国家管网集团站场设备设施泄漏管理细则"
DOC_LEVEL = "集团级"
DOC_VALID = "现行"

KEYWORD_TERMS = (
    "突发性泄漏检查、排查的重点内容",
    "密封点确定原则",
    "防腐蚀防泄漏技术",
    "日常泄漏检查",
    "设计建造阶段",
    "运行维护阶段",
    "特殊工况泄漏检查",
    "术语与定义",
    "站场设备设施",
    "LNG接收站",
    "油气管道站场",
    "集团公司生产部",
    "基层管理单元",
    "集团公司总部其他部门",
    "自动化控制系统",
    "可燃及有毒气体泄漏检测报警系统",
    "安全联锁",
    "紧急停车系统",
    "密封点泄漏风险等级",
    "泄漏风险等级",
    "密封点位置级别",
    "密封点",
    "静密封",
    "动密封",
    "逸散性泄漏",
    "突发性泄漏",
    "泄漏",
    "风险分级",
    "风险评估",
    "泄漏检测",
    "泄漏检查",
    "泄漏排查",
    "泄漏处置",
    "密封点台账",
    "台账",
    "阀门",
    "法兰",
    "盲板",
    "机械端盖",
    "容器",
    "储罐",
    "仪表",
    "流量计",
    "压缩机组",
    "输油泵机组",
    "加热炉",
    "ESD阀",
    "换热器",
    "冷却器",
    "金属软管",
    "补偿器",
    "管道",
    "管线",
    "可燃气体检测仪",
    "激光甲烷检漏仪",
    "检漏液",
    "泡沫检测法",
    "液膜检查",
    "目视观察",
    "腐蚀",
    "防腐蚀",
    "防爆",
    "应急预案",
    "现场处置方案",
    "警戒区",
    "能量隔离",
    "锁定管理",
    "运行压力",
    "运行温度",
    "油气",
    "天然气",
    "易燃易爆",
    "火灾",
    "爆炸",
    "中毒窒息",
)

WORK_TYPES = (
    "盲板抽堵",
    "受限空间",
    "临时用电",
    "动火",
    "吊装",
    "高处",
    "动土",
    "断路",
)

POST_TERMS = (
    "集团公司生产部",
    "集团公司总部其他部门",
    "所属单位二级单位",
    "基层管理单元",
    "管理和操作人员",
    "操作人员",
    "设备泄漏检测和设备维修的员工",
    "相关人员",
    "所属单位",
    "员工",
)

EQUIPMENT_TERMS = (
    "可燃及有毒气体泄漏检测报警系统",
    "自动化控制系统",
    "紧急停车系统",
    "压缩机组",
    "输油泵机组",
    "可燃气体检测仪",
    "激光甲烷检漏仪",
    "ESD阀",
    "换热器",
    "冷却器",
    "金属软管",
    "补偿器",
    "流量计",
    "加热炉",
    "储罐",
    "阀门",
    "法兰",
    "盲板",
    "仪表",
    "容器",
    "管道",
    "管线",
    "阀室",
    "油库",
    "储气库",
    "LNG接收站",
)

AREA_TERMS = (
    "密闭空间",
    "半密闭空间",
    "受限空间",
    "露天区域",
    "储罐区",
    "罐区",
    "工艺区域",
    "工艺区",
    "电缆沟",
    "地下雨水管网",
    "1区",
    "2区",
    "3区",
)

HAZARD_TERMS = (
    "中毒窒息",
    "火灾",
    "爆炸",
    "泄漏",
    "腐蚀",
)

CHAPTER_RANGES = (
    (1, 3, "第一章 总则"),
    (4, 7, "第二章 机构与职责"),
    (8, 29, "第三章 管理内容"),
    (30, 31, "第四章 责任与监督"),
    (32, 34, "第五章 附则"),
)

SECTION_RANGES = (
    (8, 12, "第一节 密封点管理"),
    (13, 15, "第二节 泄漏风险分级"),
    (16, 21, "第三节 泄漏识别、检查、检测与排查"),
    (22, 26, "第四节 泄漏处置"),
    (27, 29, "第五节 泄漏与腐蚀防控"),
)

ARTICLE_CONTEXT_HEADINGS = (
    "所在区域级别划分",
    "密封点位置级别划分",
    "特殊工况泄漏检查",
    "突发性泄漏检查、排查的重点内容",
    "术语与定义",
    "密封点确定原则",
    "日常泄漏检查",
    "设计建造阶段",
    "运行维护阶段",
    "防腐蚀防泄漏技术",
)


@dataclass(frozen=True)
class SourceLine:
    page: int
    text: str


@dataclass(frozen=True)
class RawLeaf:
    locator: str
    text: str
    page_start: int
    page_end: int
    split_rule: str


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _clean_line(text: str) -> str:
    text = text.replace("\u00a0", " ").strip()
    return re.sub(r"\s+", " ", text)


def _normalize_text(text: str) -> str:
    text = _clean_line(text)
    text = re.sub(r"\s+([，。；：、）】》])", r"\1", text)
    text = re.sub(r"([（【《])\s+", r"\1", text)
    return text.strip()


def _is_page_marker(text: str) -> bool:
    return bool(re.fullmatch(r"[—-]\s*[0-9]+\s*[—-]", text))


def _is_structural_heading(text: str) -> bool:
    if re.fullmatch(r"第[一二三四五六七八九十百零]+章", text):
        return True
    if re.fullmatch(r"第[一二三四五六七八九十百零]+节.*", text):
        return True
    return text in {"总则", "机构与职责", "管理内容", "责任与监督", "附则", "附件"}


def extract_source_lines(pdf_path: Path) -> list[SourceLine]:
    """Extract text lines while dropping page numbers and chapter headings."""

    lines: list[SourceLine] = []
    document = pymupdf.open(pdf_path)
    try:
        for page_number, page in enumerate(document, start=1):
            for raw_line in page.get_text("text").splitlines():
                text = _clean_line(raw_line)
                if not text or _is_page_marker(text) or _is_structural_heading(text):
                    continue
                lines.append(SourceLine(page=page_number, text=text))
    finally:
        document.close()
    return lines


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


def _join_lines(lines: list[SourceLine]) -> str:
    return _normalize_text("".join(line.text for line in lines))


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


def _ordered_terms(text: str, terms: tuple[str, ...]) -> list[str]:
    compact_text = text.replace(" ", "")
    matches: list[tuple[int, int, str]] = []
    for order, term in enumerate(terms):
        index = compact_text.find(term.replace(" ", ""))
        if index >= 0:
            matches.append((index, order, term))
    return [term for _, _, term in sorted(matches)]


def _infer_obligation(text: str) -> str:
    if re.search(r"严禁|禁止|不得", text):
        return "shall_not"
    if re.search(r"应当|必须|负责|应|须|需", text):
        return "shall"
    if re.search(r"宜|可以|可|鼓励|参照", text):
        return "may"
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


def build_leaf(raw_leaf: RawLeaf, doc_id: str) -> dict[str, Any]:
    text = _normalize_text(raw_leaf.text)
    limit = _extract_limit(raw_leaf)
    leaf_type = _classify_leaf_type(raw_leaf, limit)
    keywords = _ordered_terms(text, KEYWORD_TERMS)
    if limit and limit["limit_name"] not in keywords:
        keywords.append(limit["limit_name"])
    return {
        "leaf_id": _stable_leaf_id(doc_id, raw_leaf.locator),
        "doc_id": doc_id,
        "doc_name": DOC_NAME,
        "title_name": _title_name(raw_leaf.locator),
        "locator": raw_leaf.locator,
        "leaf_type": leaf_type,
        "question_types": _question_types(leaf_type, text),
        "text": text,
        "keywords": keywords,
        "obligation": _infer_obligation(text),
        "limit_name": limit["limit_name"] if limit else None,
        "limit_value": limit["limit_value"] if limit else None,
        "limit_unit": limit["limit_unit"] if limit else None,
        "limit_condition": limit["limit_condition"] if limit else None,
        "work_type": _ordered_terms(text, WORK_TYPES),
        "post": _ordered_terms(text, POST_TERMS),
        "equipment_type": _ordered_terms(text, EQUIPMENT_TERMS),
        "area": _ordered_terms(text, AREA_TERMS),
        "hazard": _ordered_terms(text, HAZARD_TERMS),
        # The supplied repository has no approved safety-topic dictionary.
        # Leave this field empty until that dictionary is provided.
        "safety_topic": [],
        "level": DOC_LEVEL,
        "valid": DOC_VALID,
        "ontology_refs": [],
    }


def split_pdf(pdf_path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Split the source PDF and return leaves, review rows, and a manifest."""

    source_lines = extract_source_lines(pdf_path)
    articles = _parse_articles(source_lines)
    raw_leaves: list[RawLeaf] = []
    for article in articles:
        raw_leaves.extend(_split_article(article))
    raw_leaves.extend(_parse_attachment_one(source_lines))
    raw_leaves.extend(_parse_attachment_two(source_lines))

    digest = sha256(pdf_path)
    doc_id = f"doc-{digest[:16]}"
    leaves = [build_leaf(raw_leaf, doc_id) for raw_leaf in raw_leaves]
    review_rows = [
        {
            "leaf_id": leaf["leaf_id"],
            "title_name": leaf["title_name"],
            "locator": leaf["locator"],
            "page_start": raw_leaf.page_start,
            "page_end": raw_leaf.page_end,
            "split_rule": raw_leaf.split_rule,
            "leaf_type": leaf["leaf_type"],
            "question_types": leaf["question_types"],
            "limit_complete": all(
                leaf[field] not in (None, "")
                for field in ("limit_name", "limit_value", "limit_unit", "limit_condition")
            ),
            "safety_topic_status": "待安全主题字典确认",
            "ontology_status": "未提供本体对象映射，保持空数组",
        }
        for raw_leaf, leaf in zip(raw_leaves, leaves)
    ]
    manifest = {
        "phase": "phase2",
        "source_pdf": {
            "path": str(pdf_path),
            "sha256": digest,
            "doc_id": doc_id,
            "doc_name": DOC_NAME,
            "level": DOC_LEVEL,
            "valid": DOC_VALID,
            "pages": len({line.page for line in source_lines}),
        },
        "split_rules": {
            "article": "管理细则按条款切分",
            "subclause": "（一）等子条款独立成叶子，并保留条款标题上下文",
            "nested_number": "子条款下的 1.、2. 等编号继续独立成叶子",
            "attachment1_matrix": "附件1按区域级别和密封点位置级别的矩阵单元切分",
            "attachment2_method": "附件2按泄漏检测方法切分",
        },
        "counts": {
            "article_count": len(articles),
            "body_leaf_count": sum(1 for raw in raw_leaves if raw.split_rule in {"article", "subclause", "nested_number"}),
            "attachment1_leaf_count": sum(1 for raw in raw_leaves if raw.split_rule == "attachment1_matrix"),
            "attachment2_leaf_count": sum(1 for raw in raw_leaves if raw.split_rule == "attachment2_method"),
            "total_leaf_count": len(leaves),
        },
        "counts_by_leaf_type": dict(Counter(leaf["leaf_type"] for leaf in leaves)),
        "counts_by_split_rule": dict(Counter(raw.split_rule for raw in raw_leaves)),
        "counts_by_title_name": dict(Counter(leaf["title_name"] for leaf in leaves)),
        "leaf_schema": {
            "field_count": len(LEAF_FIELDS),
            "fields": list(LEAF_FIELDS),
        },
        "review_notes": [
            "safety_topic 字段因仓库未提供安全主题字典而保持空数组",
            "ontology_refs 字段因未提供本体对象 ID 映射而保持空数组",
            "条款标题作为同一条款子叶子的上下文保留在 text 和 keywords 中",
            "title_name 写入正式叶子：有节时拼接为章标题加节标题，例如“第三章 管理内容第一节 密封点管理”；没有节时只写章标题",
            "文档第34条说明暂行细则同时废止，本次文档按现行版本处理",
        ],
    }
    return leaves, review_rows, manifest


def leaf_field_order(record: dict[str, Any]) -> dict[str, Any]:
    """Return a leaf mapping in the design document's field order."""

    return {field: record[field] for field in LEAF_FIELDS}


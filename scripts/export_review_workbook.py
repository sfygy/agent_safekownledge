"""Export phase-two leaves and source locators to an Excel review workbook."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.table import Table, TableStyleInfo

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEFAULT_LEAVES = ROOT / "artifacts" / "phase2" / "leaves.jsonl"
DEFAULT_REVIEW = ROOT / "artifacts" / "phase2" / "leaf_review.jsonl"
DEFAULT_OUTPUT = ROOT / "artifacts" / "phase2" / "leaf_review.xlsx"

REVIEW_HEADERS = [
    "序号",
    "leaf_id",
    "doc_id",
    "doc_name",
    "title_name",
    "locator",
    "页码起",
    "页码止",
    "切分规则",
    "leaf_type",
    "question_types",
    "text",
    "keywords",
    "obligation",
    "limit_name",
    "limit_value",
    "limit_unit",
    "limit_condition",
    "work_type",
    "post",
    "equipment_type",
    "area",
    "hazard",
    "safety_topic",
    "level",
    "valid",
    "ontology_refs",
    "限值字段完整",
    "安全主题状态",
    "本体映射状态",
    "复核状态",
    "切分结论",
    "字段修订",
    "复核人",
    "复核日期",
]


def _resolve(path: Path) -> Path:
    return path if path.is_absolute() else ROOT / path


def _read_jsonl(path: Path) -> list[dict[str, object]]:
    with path.open("r", encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def _display(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        if not value:
            return ""
        return "、".join(str(item) for item in value)
    return str(value)


def _style_review_sheet(sheet, rows: int) -> None:
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = f"A1:AI{rows + 1}"
    widths = {
        "A": 8,
        "B": 24,
        "C": 22,
        "D": 28,
        "E": 42,
        "F": 25,
        "G": 9,
        "H": 9,
        "I": 18,
        "J": 16,
        "K": 22,
        "L": 75,
        "M": 32,
        "N": 14,
        "O": 24,
        "P": 14,
        "Q": 12,
        "R": 38,
        "S": 24,
        "T": 24,
        "U": 35,
        "V": 24,
        "W": 20,
        "X": 22,
        "Y": 14,
        "Z": 12,
        "AA": 30,
        "AB": 14,
        "AC": 24,
        "AD": 30,
        "AE": 14,
        "AF": 22,
        "AG": 28,
        "AH": 16,
        "AI": 14,
    }
    for column, width in widths.items():
        sheet.column_dimensions[column].width = width
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F4E78")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for row in sheet.iter_rows(min_row=2, max_row=rows + 1):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
    sheet.row_dimensions[1].height = 30

    status_validation = DataValidation(type="list", formula1='"待复核,通过,需修改,无适用"', allow_blank=False)
    status_validation.error = "请选择待复核、通过、需修改或无适用"
    status_validation.errorTitle = "复核状态不合法"
    sheet.add_data_validation(status_validation)
    status_validation.add(f"AE2:AE{rows + 1}")
    sheet.conditional_formatting.add(
        f"AE2:AE{rows + 1}",
        FormulaRule(formula=['AE2="需修改"'], fill=PatternFill("solid", fgColor="F4CCCC")),
    )
    sheet.conditional_formatting.add(
        f"AE2:AE{rows + 1}",
        FormulaRule(formula=['AE2="通过"'], fill=PatternFill("solid", fgColor="D9EAD3")),
    )

    table = Table(displayName="LeafReview", ref=f"A1:AI{rows + 1}")
    table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True, showColumnStripes=False)
    sheet.add_table(table)


def _write_instructions(workbook: Workbook, leaves: list[dict[str, object]], review: list[dict[str, object]]) -> None:
    sheet = workbook.create_sheet("复核说明")
    sheet.column_dimensions["A"].width = 22
    sheet.column_dimensions["B"].width = 105
    sheet["A1"] = "项目"
    sheet["B1"] = "说明"
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F4E78")
    instructions = [
        ("复核目标", "逐条确认切分边界、定位、正文和标签可以回到 PDF 原文。"),
        ("操作顺序", "先按页码和 locator 对照 PDF，再检查 leaf_type、question_types、keywords、obligation 和限值四字段，最后填写复核状态。"),
        ("通过", "正文与来源一致，定位准确，字段有原文依据，限值字段满足成组规则。"),
        ("需修改", "发现切分边界、正文转录、类型、问题类型、关键词、义务词或限值字段错误，在字段修订栏写明修改内容。"),
        ("限值字段", "只有 limit_name、limit_value、limit_unit、limit_condition 四项同时有值时才保留为限值叶子。非限值叶子的“限值字段完整”为否属于正常状态。"),
        ("安全主题", "当前仓库没有安全主题字典，safety_topic 为空属于待确认项。拿到字典后按字典值复核。"),
        ("本体映射", "当前没有本体对象 ID 映射，ontology_refs 为空属于待确认项。不要凭经验补写对象 ID。"),
        ("章节分类", "title_name 保存章节标题。有节时写为章标题加节标题，例如“第三章 管理内容第一节 密封点管理”；没有节时只写章标题。"),
        ("ID 规则", "leaf_id 使用文档版本和 locator 生成。复核时保持 locator 不变，正文或标签修订不会改变同一叶子的 ID。"),
        ("复核完成", "完成后汇总“通过”和“需修改”行。重新导出工作簿时按 leaf_id 保留已填写的复核状态、切分结论、字段修订、复核人和复核日期。"),
        ("数据规模", f"当前叶子 {len(leaves)} 条，复核索引 {len(review)} 条。"),
    ]
    for row_index, (topic, detail) in enumerate(instructions, start=2):
        sheet.cell(row_index, 1, topic)
        sheet.cell(row_index, 2, detail)
        sheet.cell(row_index, 1).font = Font(bold=True)
        sheet.cell(row_index, 2).alignment = Alignment(wrap_text=True, vertical="top")
        sheet.row_dimensions[row_index].height = 36
    sheet.freeze_panes = "A2"


def _write_summary(workbook: Workbook, leaves: list[dict[str, object]], review: list[dict[str, object]]) -> None:
    sheet = workbook.create_sheet("分组统计")
    sheet.append(["维度", "值", "数量"])
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F4E78")
    split_counts = Counter(row["split_rule"] for row in review)
    for key, value in split_counts.items():
        sheet.append(["切分规则", key, value])
    for key, value in Counter(row["leaf_type"] for row in leaves).items():
        sheet.append(["leaf_type", key, value])
    for key, value in Counter(row["valid"] for row in leaves).items():
        sheet.append(["valid", key, value])
    for key, value in Counter(row["title_name"] for row in leaves).items():
        sheet.append(["title_name", key, value])
    sheet.append(["总叶子数", "", len(leaves)])
    sheet.column_dimensions["A"].width = 18
    sheet.column_dimensions["B"].width = 48
    sheet.column_dimensions["C"].width = 12


def _existing_review_conclusions(path: Path) -> dict[str, dict[str, object]]:
    """Keep human review columns when the workbook is exported again."""

    if not path.exists():
        return {}
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        if "复核清单" not in workbook.sheetnames:
            return {}
        rows = workbook["复核清单"].iter_rows(values_only=True)
        header = next(rows, None)
        if not header or "leaf_id" not in header:
            return {}
        header_names = [str(value) if value is not None else "" for value in header]
        id_index = header_names.index("leaf_id")
        conclusion_names = ("复核状态", "切分结论", "字段修订", "复核人", "复核日期")
        indexes = {name: header_names.index(name) for name in conclusion_names if name in header_names}
        saved: dict[str, dict[str, object]] = {}
        for row in rows:
            if not row or row[id_index] in (None, ""):
                continue
            saved[str(row[id_index])] = {
                name: "" if row[index] is None else row[index]
                for name, index in indexes.items()
            }
        return saved
    finally:
        workbook.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--leaves", type=Path, default=DEFAULT_LEAVES)
    parser.add_argument("--review", type=Path, default=DEFAULT_REVIEW)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    leaves_path = _resolve(args.leaves)
    review_path = _resolve(args.review)
    output_path = _resolve(args.output)
    if not leaves_path.exists() or not review_path.exists():
        raise SystemExit("leaves.jsonl and leaf_review.jsonl are required")

    leaves = _read_jsonl(leaves_path)
    review_rows = _read_jsonl(review_path)
    review_by_id = {row["leaf_id"]: row for row in review_rows}
    previous_conclusions = _existing_review_conclusions(output_path)

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "复核清单"
    sheet.append(REVIEW_HEADERS)
    for index, leaf in enumerate(leaves, start=1):
        review = review_by_id[leaf["leaf_id"]]
        conclusion = previous_conclusions.get(leaf["leaf_id"], {})
        row = [
            index,
            leaf["leaf_id"],
            leaf["doc_id"],
            leaf["doc_name"],
            leaf["title_name"],
            leaf["locator"],
            review["page_start"],
            review["page_end"],
            review["split_rule"],
            leaf["leaf_type"],
            _display(leaf["question_types"]),
            leaf["text"],
            _display(leaf["keywords"]),
            leaf["obligation"],
            leaf["limit_name"],
            leaf["limit_value"],
            leaf["limit_unit"],
            leaf["limit_condition"],
            _display(leaf["work_type"]),
            _display(leaf["post"]),
            _display(leaf["equipment_type"]),
            _display(leaf["area"]),
            _display(leaf["hazard"]),
            _display(leaf["safety_topic"]),
            leaf["level"],
            leaf["valid"],
            _display(leaf["ontology_refs"]),
            "是" if review["limit_complete"] else "否",
            review["safety_topic_status"],
            review["ontology_status"],
            conclusion.get("复核状态", "待复核"),
            conclusion.get("切分结论", ""),
            conclusion.get("字段修订", ""),
            conclusion.get("复核人", ""),
            conclusion.get("复核日期", ""),
        ]
        sheet.append(row)
    _style_review_sheet(sheet, len(leaves))
    _write_instructions(workbook, leaves, review_rows)
    _write_summary(workbook, leaves, review_rows)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(output_path)
    manifest_path = output_path.parent / "leaf_manifest.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest.setdefault("outputs", {})["review_workbook"] = str(output_path)
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(output_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


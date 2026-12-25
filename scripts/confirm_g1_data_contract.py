"""Gate G1.0 data contract checks for leaves, manifest, and eval questions."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.leaf_schema import LEAF_FIELDS, validate_leaf_record
from scripts.g1_eval_ground_truth import (
    build_leaf_indexes as _build_leaf_indexes,
    classify_question_mapping as _classify_question_mapping,
    contract_exit_code,
    ground_truth_tokens as _ground_truth_tokens,
    split_answer_tokens as _split_answer_tokens,
    uses_legacy_expected_citations as _uses_legacy_expected_citations,
)

DEFAULT_LEAVES = ROOT / "artifacts" / "phase2" / "leaves.jsonl"
DEFAULT_MANIFEST = ROOT / "artifacts" / "phase2" / "leaf_manifest.json"
DEFAULT_QUESTIONS = ROOT / "处理文件lng_kb" / "泄漏细则测试用例.jsonl"
# Keep the tracked placeholder usable in a checkout without the local data move.
LEGACY_QUESTIONS = ROOT / "处理文件" / DEFAULT_QUESTIONS.name
if not DEFAULT_QUESTIONS.is_file() and LEGACY_QUESTIONS.is_file():
    DEFAULT_QUESTIONS = LEGACY_QUESTIONS
DEFAULT_DOC = ROOT / "docs" / "modules" / "评测" / "Gate1数据契约与MVP" / "gate1_G1.0_数据契约确认.md"

MANIFEST_SOURCE_KEYS = ("doc_id", "doc_name", "level", "valid", "sha256", "pages")

QUESTION_JSONL_BASE_REQUIRED = (
    "case_id",
    "question",
    "question_type",
    "doc_name",
)

QUESTION_JSONL_OPTIONAL_ANSWER = ("correct_leaf_ids", "correct_locators", "expected_citations")

EVAL_EXCEL_COLUMNS = (
    "question_id",
    "question",
    "correct_leaf_ids",
    "correct_locators",
    "doc_name",
    "question_type",
    "notes",
)

EVAL_ANSWER_SEPARATORS = (";", ",")

EXAMPLE_DEFAULT_PATHS = (DEFAULT_LEAVES, DEFAULT_MANIFEST, DEFAULT_QUESTIONS)

# 占位问题 JSONL → 演练用 Excel 行；正式交付以团队 Excel 为准（可同时含 correct_leaf_ids）
JSONL_TO_EVAL = {
    "case_id": "question_id",
    "question": "question",
    "expected_citations": "correct_locators",
    "doc_name": "doc_name",
    "question_type": "question_type",
    "note": "notes",
}

EXCEL_ONLY_COLUMNS = ("correct_leaf_ids",)


def _is_example_placeholder(
    leaves_path: Path,
    manifest_path: Path,
    questions_path: Path,
) -> bool:
    try:
        return (
            leaves_path.resolve() == DEFAULT_LEAVES.resolve()
            and manifest_path.resolve() == DEFAULT_MANIFEST.resolve()
            and questions_path.resolve() in (DEFAULT_QUESTIONS.resolve(), LEGACY_QUESTIONS.resolve())
        )
    except OSError:
        return False

def _read_leaves(path: Path) -> list[dict[str, object]]:
    records: list[dict[str, object]] = []
    errors: list[str] = []
    with path.open("r", encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            record = json.loads(line)
            row_errors = validate_leaf_record(record, line_number=line_number)
            if row_errors:
                errors.extend(row_errors)
            records.append(record)
    if errors:
        raise SystemExit("\n".join(errors))
    return records


def _read_questions_excel(path: Path) -> list[dict[str, object]]:
    from openpyxl import load_workbook

    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = workbook.active
        rows = sheet.iter_rows(values_only=True)
        try:
            header = [str(cell).strip() if cell is not None else "" for cell in next(rows)]
        except StopIteration:
            return []

        index = {name: idx for idx, name in enumerate(header) if name}
        required = ("question_id", "question")
        missing = [name for name in required if name not in index]
        if missing:
            raise SystemExit(f"Excel 缺少必要列 {missing}；表头={header}")
        answer_columns = ("correct_leaf_ids", "correct_locators")
        if not any(name in index for name in answer_columns):
            raise SystemExit(
                "Excel 缺少标准答案列；至少需要 correct_leaf_ids 或 correct_locators"
            )

        records: list[dict[str, object]] = []
        for line_number, cells in enumerate(rows, start=2):
            if not cells or all(cell is None or str(cell).strip() == "" for cell in cells):
                continue

            def value(column: str) -> str:
                column_index = index.get(column)
                if column_index is None or column_index >= len(cells):
                    return ""
                cell = cells[column_index]
                return "" if cell is None else str(cell).strip()

            question_id = value("question_id")
            question = value("question")
            if not question_id or not question:
                raise SystemExit(
                    f"Excel 第 {line_number} 行 question_id/question 不能为空"
                )
            records.append(
                {
                    "case_id": question_id,
                    "question": question,
                    "correct_leaf_ids": value("correct_leaf_ids"),
                    "correct_locators": value("correct_locators"),
                    "doc_name": value("doc_name"),
                    "question_type": value("question_type"),
                    "note": value("notes"),
                }
            )
        return records
    finally:
        workbook.close()


def _read_questions(path: Path) -> list[dict[str, object]]:
    if path.suffix.lower() in {".xlsx", ".xlsm"}:
        return _read_questions_excel(path)

    records: list[dict[str, object]] = []
    with path.open("r", encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            record = json.loads(line)
            missing = [field for field in QUESTION_JSONL_BASE_REQUIRED if field not in record]
            if missing:
                raise SystemExit(f"questions line {line_number}: missing fields {missing}")

            records.append(record)
    return records


def _report_path(path: Path) -> str:
    resolved = path.resolve()
    try:
        return str(resolved.relative_to(ROOT.resolve()))
    except ValueError:
        return str(resolved)


def _manifest_doc_id(manifest: dict[str, object]) -> str:
    source = manifest.get("source_pdf")
    if not isinstance(source, dict):
        raise SystemExit("manifest missing source_pdf object")
    for key in MANIFEST_SOURCE_KEYS:
        if key not in source:
            raise SystemExit(f"manifest.source_pdf missing {key}")
    return str(source["doc_id"])


def _map_question_row(record: dict[str, object]) -> dict[str, object]:
    leaf_raw = record.get("correct_leaf_ids", "") if "correct_leaf_ids" in record else ""
    if "correct_locators" in record:
        loc_raw = record.get("correct_locators")
    elif _uses_legacy_expected_citations(record):
        loc_raw = record.get("expected_citations")
    else:
        loc_raw = None
    correct_leaf_ids = ";".join(_split_answer_tokens(leaf_raw))
    correct_locators = ";".join(_split_answer_tokens(loc_raw))
    return {
        "question_id": record["case_id"],
        "question": record["question"],
        "correct_leaf_ids": correct_leaf_ids,
        "correct_locators": correct_locators,
        "doc_name": record["doc_name"],
        "question_type": record["question_type"],
        "notes": record.get("note", ""),
    }


def validate_contract(
    *,
    leaves_path: Path,
    manifest_path: Path,
    questions_path: Path,
) -> tuple[dict[str, object], int]:
    leaves = _read_leaves(leaves_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest_doc_id = _manifest_doc_id(manifest)

    doc_ids = {str(record["doc_id"]) for record in leaves}
    if len(doc_ids) != 1:
        raise SystemExit(f"leaves JSONL must contain exactly one doc_id, found: {sorted(doc_ids)}")
    only_doc_id = next(iter(doc_ids))
    if only_doc_id != manifest_doc_id:
        raise SystemExit(
            f"manifest doc_id {manifest_doc_id!r} does not match leaves doc_id {only_doc_id!r}"
        )

    mismatched = [
        str(record["leaf_id"])
        for record in leaves
        if str(record["doc_id"]) != manifest_doc_id
    ]
    if mismatched:
        raise SystemExit(f"{len(mismatched)} leaves have doc_id != manifest doc_id")

    leaf_by_id, locator_to_ids = _build_leaf_indexes(leaves)
    locator_to_id = {loc: ids[0] for loc, ids in locator_to_ids.items()}

    questions = _read_questions(questions_path)
    eval_rows = [_map_question_row(record) for record in questions]
    question_ids = [str(row["question_id"]) for row in eval_rows]
    if len(question_ids) != len(set(question_ids)):
        dupes = [item for item, count in Counter(question_ids).items() if count > 1]
        raise SystemExit(f"duplicate question_id in questions JSONL: {dupes}")

    mapped_ok: list[str] = []
    unmapped_empty: list[str] = []
    unmapped_locator: list[dict[str, object]] = []
    not_current: list[dict[str, object]] = []

    for record in questions:
        qid = str(record["case_id"])
        status, _leaf_ids, failures = _classify_question_mapping(
            record,
            leaf_by_id=leaf_by_id,
            locator_to_id=locator_to_id,
        )
        if status == "ok":
            mapped_ok.append(qid)
        elif status == "unmapped_empty":
            unmapped_empty.append(qid)
        elif status == "not_current":
            not_current.append(
                {
                    "question_id": qid,
                    "ground_truth_tokens": _ground_truth_tokens(record),
                    "non_current_leaf_ids": failures,
                }
            )
        else:
            unmapped_locator.append(
                {
                    "question_id": qid,
                    "ground_truth_tokens": _ground_truth_tokens(record),
                    "failed_tokens": failures,
                }
            )

    example = _is_example_placeholder(leaves_path, manifest_path, questions_path)
    exit_code = contract_exit_code(
        is_example_placeholder=example,
        unmapped_empty=unmapped_empty,
        unmapped_locator=unmapped_locator,
        not_current=not_current,
    )

    report = {
        "leaves_role": "baseline_reference",
        "inputs_are_example_placeholder": example,
        "counts_for_official_accuracy": False if example else None,
        "leaves_path": _report_path(leaves_path),
        "manifest_path": _report_path(manifest_path),
        "questions_path": _report_path(questions_path),
        "questions_role": "eval_placeholder_until_team_deliverable",
        "doc_id": manifest_doc_id,
        "leaf_count": len(leaves),
        "question_count": len(questions),
        "ground_truth_mapping_ok": len(mapped_ok),
        "ground_truth_unmapped_empty": len(unmapped_empty),
        "ground_truth_unmapped_locator": len(unmapped_locator),
        "ground_truth_not_current": len(not_current),
        "questions_mapped_ok": mapped_ok,
        "questions_unmapped_empty": unmapped_empty,
        "questions_unmapped_locator": unmapped_locator,
        "questions_ground_truth_not_current": not_current,
        "valid_questions_estimated": len(mapped_ok),
        "leaf_fields": list(LEAF_FIELDS),
        "manifest_source_pdf_keys": list(MANIFEST_SOURCE_KEYS),
        "question_jsonl_required": list(QUESTION_JSONL_BASE_REQUIRED),
        "question_jsonl_optional_answer": list(QUESTION_JSONL_OPTIONAL_ANSWER),
        "eval_columns": list(EVAL_EXCEL_COLUMNS),
        "eval_answer_separators": list(EVAL_ANSWER_SEPARATORS),
        "eval_rule_at_least_one_answer_column": "correct_leaf_ids | correct_locators",
        "jsonl_to_eval_mapping": JSONL_TO_EVAL,
        "sample_eval_row": eval_rows[0] if eval_rows else {},
        "contract_exit_code": exit_code,
    }
    return report, exit_code


def render_doc(report: dict[str, object]) -> str:
    mapping_lines = "\n".join(
        f"| `{src}` | `{dst}` |" for src, dst in JSONL_TO_EVAL.items()
    )
    sample = json.dumps(report.get("sample_eval_row", {}), ensure_ascii=False, indent=2)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")
    example = bool(report.get("inputs_are_example_placeholder"))

    mismatch_lines = ""
    for row in report.get("questions_unmapped_locator", []):
        if not isinstance(row, dict):
            continue
        qid = row.get("question_id", "")
        cites = row.get("ground_truth_tokens", row.get("expected_citations", []))
        failed = row.get("failed_tokens", [])
        mismatch_lines += f"- `{qid}`：引用 {cites!r}，无法映射 token {failed!r}\n"
    if not mismatch_lines:
        mismatch_lines = "- （无 locator 级 unmapped）\n"

    empty_ids = report.get("questions_unmapped_empty", [])
    empty_note = (
        "整题记 `unmapped_ground_truth`，不进入正式评测有效题分母；"
        "**不**按「系统正确 not_found」计分。交付时可用 `correct_leaf_ids` 或留空两列，由脚本按 §3.4 整题裁决。"
    )

    example_banner = ""
    if example:
        example_banner = """
## G1.0 占位阶段声明

当前默认路径三份文件均为**示例数据**：

- **不计入正式检索准确率**；
- 不写入 Kingbase / Milvus；
- 同事交付正式切片与问题 Excel 后，仅替换 `--jsonl` / `--manifest` / `--questions`（或正式 Excel）路径，**不重写**评测脚本。

G1.0 本阶段完成标准：**三种输入格式已定**、与后续评测 Excel 契约一致、示例已标记。下表 locator 对账为**示例演练**，退出码 1 仅表示示例引用未与 baseline `locator` 对齐，**不表示正式 Gate 开评已通过**。

"""

    official_note = (
        "正式团队批次：存在 unmapped / not_current 时脚本仍退出 0；评测时逐题移出有效分母，其余题照常计准确率。"
        if not example
        else "正式开评前须替换示例文件；正式批次对账报告中的 unmapped 与 not_current 仅作分母排除清单。"
    )

    leaf_fields = report.get("leaf_fields", list(LEAF_FIELDS))
    leaf_fields_line = ", ".join(f"`{name}`" for name in leaf_fields)

    return f"""# Gate 1 G1.0 数据契约确认

生成时间（UTC）：{now}
{example_banner}
## 三种输入文件格式（与评测脚本契约）

### 1. 叶子 JSONL（团队切片 / 当前示例 baseline）

每行一个 JSON 对象，字段集合与 `app.leaf_schema.LEAF_FIELDS` **完全一致**（不能多、不能少），并通过 `validate_leaf_record()`：

{leaf_fields_line}

额外：同一批次仅允许一个 `doc_id`，且须与 manifest 中 `source_pdf.doc_id` 一致。

### 2. Manifest JSON

`manifest["source_pdf"]` 必须包含以下 6 个键：

| 键 | 说明 |
| --- | --- |
| `doc_id` | 文档 ID |
| `doc_name` | 文档名称 |
| `level` | 如集团级 |
| `valid` | 如现行 |
| `sha256` | 源 PDF 摘要 |
| `pages` | 页数 |

### 3. 问题 JSONL（可选中间格式；正式交付可为 Excel）

每行**必填**字段：`{", ".join(f"`{name}`" for name in QUESTION_JSONL_BASE_REQUIRED)}`

标准答案字段（与评测 Excel 对齐，**至少一种**）：

| 字段 | 何时使用 |
| --- | --- |
| `correct_leaf_ids` / `correct_locators` | **正式交付**；至少填一列，可多值 `;` 或 `,` |
| `expected_citations` | **仅占位旧 JSONL**；仅当该行**不含** `correct_leaf_ids`、`correct_locators` 键时才读取，并映射到 `correct_locators` |

正式数据若已含 `correct_leaf_ids` 或 `correct_locators`，**不再**合并 `expected_citations`，避免新旧字段冲突导致误 unmapped。

## 正式评测 Excel 列契约（`run_retrieval_eval_mvp` 输入）

列（顺序建议如下）：`{", ".join(EVAL_EXCEL_COLUMNS)}`

| 规则 | 说明 |
| --- | --- |
| 标准答案列 | `correct_leaf_ids` 与 `correct_locators` **至少填一列**，可同时填写 |
| 多值分隔 | 两列均支持 `;` 或 `,` 分隔多个 token |
| 映射裁决 | 合并 token 后按 Gate §3.4 映射；任一失败则整题 `unmapped_ground_truth`（无单独 `unmapped` 列） |
| `correct_leaf_ids` | 交付时由团队填写；占位泄漏细则 JSONL 无此字段，演练行留空 |

### 占位问题 JSONL → Excel 列（仅示例）

| 问题 JSONL 字段 | 评测 Excel 列 |
| --- | --- |
{mapping_lines}

`expected_citations` 在示例中填入 `correct_locators`；`correct_leaf_ids` 留空。

### 示例 Excel 首行样例

```json
{sample}
```

## 当前文件路径与角色

| 输入 | 路径 | 角色 |
| --- | --- | --- |
| 叶子 JSONL | `{report["leaves_path"]}` | {"**示例：baseline 105 条结构样例**" if example else "团队评测切片"} |
| Manifest | `{report["manifest_path"]}` | {"与示例 baseline 配套" if example else "团队 manifest"} |
| 问题 | `{report["questions_path"]}` | {"**示例：泄漏细则 76 题（不计正式准确率）**" if example else "团队问题集"} |

| 项 | 值 |
| --- | --- |
| `doc_id` | `{report["doc_id"]}` |
| 叶子条数 | {report["leaf_count"]} |
| 问题条数 | {report["question_count"]} |

## 示例 locator 对账（相对 baseline `locator`）

**{'仅示例演练；不计入正式准确率。' if example else '正式批次对账。'}**

| 口径 | 题数 |
| --- | --- |
| 整题映射成功 | {report["ground_truth_mapping_ok"]} |
| 无标准答案 token → 整题 unmapped | {report["ground_truth_unmapped_empty"]} |
| 引用与 `locator` 不一致 → 整题 unmapped | {report["ground_truth_unmapped_locator"]} |
| 合计 | {report["question_count"]} |

### 空引用示例题（{report["ground_truth_unmapped_empty"]} 道）

{empty_note}

`question_id`：{", ".join(f"`{q}`" for q in empty_ids) if empty_ids else "（无）"}

### 标准答案非 `现行`（{report.get("ground_truth_not_current", 0)} 道）

整题记 `ground_truth_not_current`，不进入有效题分母。

### locator 未对齐示例题（{report["ground_truth_unmapped_locator"]} 道）

典型原因：叶子 `locator` 已切到条、款（如 `第十九条（一）`），示例仍写 `第十九条`、`附件 1` 等。

{mismatch_lines}

**退出码**：示例默认路径且存在 unmapped/not_current → **1**；正式批次格式合法 → **0**（unmapped 写入报告）。{official_note}

### 与 G1.4 开评关系

- **不要求** `ground_truth_mapping_ok == question_count` 才能跑检索评测或生成 G1.4 报告。
- 对账阶段的 unmapped / not_current 题在 `run_retrieval_eval_mvp.py` 中同样逐题移出有效分母；**其余题照常计准确率**。
- 仅当叶子 JSONL、manifest、问题文件**结构不合法**（缺字段、多 `doc_id` 等）时，契约脚本才应以非 0 退出。

本文件由 `scripts/confirm_g1_data_contract.py --write-doc` 生成。
"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jsonl", type=Path, default=DEFAULT_LEAVES)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--questions", type=Path, default=DEFAULT_QUESTIONS)
    parser.add_argument(
        "--write-doc",
        type=Path,
        nargs="?",
        const=DEFAULT_DOC,
        help="写入 G1.0 确认 Markdown（默认 docs/modules/评测/Gate1数据契约与MVP/gate1_G1.0_数据契约确认.md）",
    )
    args = parser.parse_args()

    leaves_path = args.jsonl if args.jsonl.is_absolute() else ROOT / args.jsonl
    manifest_path = args.manifest if args.manifest.is_absolute() else ROOT / args.manifest
    questions_path = args.questions if args.questions.is_absolute() else ROOT / args.questions

    report, exit_code = validate_contract(
        leaves_path=leaves_path,
        manifest_path=manifest_path,
        questions_path=questions_path,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))

    if exit_code != 0:
        print(
            json.dumps(
                {
                    "error": "example_placeholder_mapping_incomplete",
                    "unmapped_empty": report["questions_unmapped_empty"],
                    "unmapped_locator": report["questions_unmapped_locator"],
                },
                ensure_ascii=False,
                indent=2,
            ),
            file=sys.stderr,
        )

    if args.write_doc is not None:
        doc_path = args.write_doc if args.write_doc.is_absolute() else ROOT / args.write_doc
        doc_path.parent.mkdir(parents=True, exist_ok=True)
        doc_path.write_text(render_doc(report), encoding="utf-8")
        print(json.dumps({"wrote_doc": str(doc_path.relative_to(ROOT))}, ensure_ascii=False))

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())

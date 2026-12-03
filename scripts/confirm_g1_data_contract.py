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

from app.leaf_schema import validate_leaf_record

DEFAULT_LEAVES = ROOT / "artifacts" / "phase2" / "leaves.jsonl"
DEFAULT_MANIFEST = ROOT / "artifacts" / "phase2" / "leaf_manifest.json"
DEFAULT_QUESTIONS = ROOT / "处理文件" / "泄漏细则测试用例.jsonl"
DEFAULT_DOC = ROOT / "docs" / "评测脚本" / "gate1_G1.0_数据契约确认.md"

MANIFEST_SOURCE_KEYS = ("doc_id", "doc_name", "level", "valid", "sha256", "pages")

QUESTION_JSONL_REQUIRED = (
    "case_id",
    "question",
    "question_type",
    "expected_citations",
    "doc_name",
)

EVAL_EXCEL_COLUMNS = (
    "question_id",
    "question",
    "correct_locators",
    "doc_name",
    "question_type",
    "notes",
)

JSONL_TO_EVAL = {
    "case_id": "question_id",
    "question": "question",
    "expected_citations": "correct_locators",
    "doc_name": "doc_name",
    "question_type": "question_type",
    "note": "notes",
}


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


def _read_questions(path: Path) -> list[dict[str, object]]:
    records: list[dict[str, object]] = []
    with path.open("r", encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            record = json.loads(line)
            missing = [field for field in QUESTION_JSONL_REQUIRED if field not in record]
            if missing:
                raise SystemExit(f"questions line {line_number}: missing fields {missing}")
            records.append(record)
    return records


def _manifest_doc_id(manifest: dict[str, object]) -> str:
    source = manifest.get("source_pdf")
    if not isinstance(source, dict):
        raise SystemExit("manifest missing source_pdf object")
    for key in MANIFEST_SOURCE_KEYS:
        if key not in source:
            raise SystemExit(f"manifest.source_pdf missing {key}")
    return str(source["doc_id"])


def _map_question_row(record: dict[str, object]) -> dict[str, object]:
    citations = record.get("expected_citations", [])
    if isinstance(citations, list):
        correct_locators = ";".join(str(item) for item in citations)
    else:
        correct_locators = str(citations)
    return {
        "question_id": record["case_id"],
        "question": record["question"],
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
) -> dict[str, object]:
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

    questions = _read_questions(questions_path)
    eval_rows = [_map_question_row(record) for record in questions]
    question_ids = [str(row["question_id"]) for row in eval_rows]
    if len(question_ids) != len(set(question_ids)):
        dupes = [item for item, count in Counter(question_ids).items() if count > 1]
        raise SystemExit(f"duplicate question_id in questions JSONL: {dupes}")

    questions_without_locators = [
        str(row["question_id"])
        for row in eval_rows
        if not str(row["correct_locators"]).strip()
    ]

    return {
        "leaves_path": str(leaves_path.relative_to(ROOT)),
        "manifest_path": str(manifest_path.relative_to(ROOT)),
        "questions_path": str(questions_path.relative_to(ROOT)),
        "doc_id": manifest_doc_id,
        "leaf_count": len(leaves),
        "question_count": len(questions),
        "questions_without_locators": questions_without_locators,
        "eval_columns": list(EVAL_EXCEL_COLUMNS),
        "jsonl_to_eval_mapping": JSONL_TO_EVAL,
        "sample_eval_row": eval_rows[0] if eval_rows else {},
    }


def render_doc(report: dict[str, object]) -> str:
    mapping_lines = "\n".join(
        f"| `{src}` | `{dst}` |"
        for src, dst in JSONL_TO_EVAL.items()
    )
    sample = json.dumps(report.get("sample_eval_row", {}), ensure_ascii=False, indent=2)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")
    return f"""# Gate 1 G1.0 数据契约确认

生成时间（UTC）：{now}

## 切片与 Manifest

| 项 | 路径 / 值 |
| --- | --- |
| 团队 JSONL | `{report["leaves_path"]}` |
| Manifest | `{report["manifest_path"]}` |
| 唯一 `doc_id` | `{report["doc_id"]}` |
| 叶子条数 | {report["leaf_count"]} |

约束：全部 `record["doc_id"]` 必须等于 `manifest["source_pdf"]["doc_id"]`；`validate_leaf_record()` 已通过。

## 评测问题与 Excel 列映射

问题集 JSONL：`{report["questions_path"]}`

评测 Excel 建议列：`{", ".join(EVAL_EXCEL_COLUMNS)}`

| 问题 JSONL 字段 | 评测 Excel 列 |
| --- | --- |
{mapping_lines}

`expected_citations`（列表）映射为 `correct_locators`，多条以 `;` 连接。

### 映射样例（首题）

```json
{sample}
```

## 校验结果

- 问题条数：{report["question_count"]}
- `question_id` 无重复
- 无 `correct_locators` 映射的题目：{len(report.get("questions_without_locators", []))} 道（多为 `not_found`，评测时需用 `correct_leaf_ids` 或单列 `unmapped`）

本文件由 `scripts/confirm_g1_data_contract.py --write-doc` 生成，开评前请先运行校验脚本。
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
        help="写入 G1.0 确认 Markdown（默认 docs/评测脚本/gate1_G1.0_数据契约确认.md）",
    )
    args = parser.parse_args()

    leaves_path = args.jsonl if args.jsonl.is_absolute() else ROOT / args.jsonl
    manifest_path = args.manifest if args.manifest.is_absolute() else ROOT / args.manifest
    questions_path = args.questions if args.questions.is_absolute() else ROOT / args.questions

    report = validate_contract(
        leaves_path=leaves_path,
        manifest_path=manifest_path,
        questions_path=questions_path,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))

    if args.write_doc is not None:
        doc_path = args.write_doc if args.write_doc.is_absolute() else ROOT / args.write_doc
        doc_path.parent.mkdir(parents=True, exist_ok=True)
        doc_path.write_text(render_doc(report), encoding="utf-8")
        print(json.dumps({"wrote_doc": str(doc_path.relative_to(ROOT))}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
from __future__ import annotations

import json
import os
import unittest
from pathlib import Path

from openpyxl import Workbook

from app.leaf_schema import LEAF_ID_PATTERN
from scripts.convert_team_chunks_to_leaves import (
    BLOCK_TYPE_TO_LEAF_TYPE,
    convert_rows,
    questions_for_workbook,
)

ROOT = Path(__file__).resolve().parents[1]
# The ten team documents live in the main checkout, not in this worktree.
# Override with LNG_EVAL_JSONL_DIR to run these two against another copy.
EVAL_JSONL_DIR = Path(
    os.environ.get("LNG_EVAL_JSONL_DIR", r"G:\实习工作\lng_fastapi\导入文件lng_kb_eval\jsonl")
)
SAMPLE = EVAL_JSONL_DIR / "国家管网集团信息化管理暂行办法.pdf.jsonl"


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


class ConvertTeamChunksTests(unittest.TestCase):
    def test_drops_parents_and_mints_leaf_ids(self) -> None:
        if not SAMPLE.is_file():
            self.skipTest(f"team jsonl missing: {SAMPLE}")
        rows = _read_jsonl(SAMPLE)
        records, manifest = convert_rows(rows, eval_override=True)
        self.assertEqual(len(records), 39)
        self.assertTrue(all(LEAF_ID_PATTERN.fullmatch(str(row["leaf_id"])) for row in records))
        self.assertTrue(all(row["valid"] == "现行" for row in records))
        self.assertTrue(all(row["leaf_type"] == "clause" for row in records))
        self.assertNotIn("KB9-", "".join(str(row["leaf_id"]) for row in records))
        self.assertEqual(manifest["source_pdf"]["valid"], "现行")
        self.assertEqual(manifest["source_pdf"]["source_status"], "待核实")
        self.assertIs(manifest["source_pdf"]["citable_as_source"], False)
        locators = [row["locator"] for row in records]
        self.assertEqual(len(locators), len(set(locators)))
        self.assertTrue(all("·第" in locator for locator in locators))

    def test_ten_documents_keep_903_leaf_ids_and_map_block_types(self) -> None:
        paths = sorted(EVAL_JSONL_DIR.glob("*.jsonl"))
        if len(paths) != 10:
            self.skipTest(f"ten team jsonl missing under {EVAL_JSONL_DIR}")
        raw_total = 0
        records: list[dict] = []
        block_types: dict[str, int] = {}
        for path in paths:
            rows = _read_jsonl(path)
            raw_total += len(rows)
            converted, manifest = convert_rows(rows, eval_override=True)
            for entry in manifest["leaves"]:
                block_types[str(entry["block_type"])] = block_types.get(str(entry["block_type"]), 0) + 1
            records.extend(converted)
        self.assertEqual(raw_total, 940)
        self.assertEqual(len(records), 903)
        self.assertEqual(len({row["leaf_id"] for row in records}), 903)
        self.assertEqual(
            block_types,
            {
                "clause": 761,
                "table_row": 126,
                "definition": 11,
                "table_block": 4,
                "appendix_normative": 1,
            },
        )
        leaf_types: dict[str, int] = {}
        for row in records:
            leaf_types[str(row["leaf_type"])] = leaf_types.get(str(row["leaf_type"]), 0) + 1
        self.assertEqual(leaf_types, {"clause": 892, "definition": 11})


def _row(
    chunk_id: str,
    article: str,
    text: str,
    heading: str,
    parent_id: str | None = None,
    *,
    block_type: str = "clause",
    status: str = "待核实",
    citable_as_source: object = False,
    source_file: str = "示例文档.pdf",
) -> dict:
    return {
        "chunk_id": chunk_id,
        "parent_id": parent_id,
        "article": article,
        "text": text,
        "heading_path": heading,
        "_source_file": source_file,
        "authority_level": "企业标准",
        "block_type": block_type,
        "status": status,
        "citable_as_source": citable_as_source,
        "revision_note": "待标注复核；临时ID；不代表现行有效或已脱敏",
    }


class ConvertBlockTypeTests(unittest.TestCase):
    def test_maps_clause_and_definition_as_observed(self) -> None:
        rows = [
            _row("c1", "第一条", "正文甲", "示例文档 > 第一章 > 第一条"),
            _row("d1", "第二条", "术语甲是指乙。", "示例文档 > 第一章 > 第二条", block_type="definition"),
        ]
        records, manifest = convert_rows(rows, eval_override=True)
        by_article = {str(row["locator"]).split("·")[1]: row for row in records}
        self.assertEqual(by_article["第一条"]["leaf_type"], "clause")
        self.assertEqual(by_article["第二条"]["leaf_type"], "definition")
        sidecar = {str(entry["leaf_id"]): entry for entry in manifest["leaves"]}
        self.assertEqual(sidecar[str(by_article["第二条"]["leaf_id"])]["block_type"], "definition")
        self.assertEqual(manifest["block_type_mapping"]["leaf_type_counts"], {"clause": 1, "definition": 1})

    def test_table_and_appendix_types_become_clause_with_sidecar_trace(self) -> None:
        rows = [
            _row("t1", "附录 B", "表行一", "示例文档 > 附录 B > 行1", block_type="table_row"),
            _row("t2", "附录 A", "表格整块", "示例文档 > 附录 A", block_type="table_block"),
            _row("t3", "附录 C", "规范性附录", "示例文档 > 附录 C", block_type="appendix_normative"),
        ]
        records, manifest = convert_rows(rows, eval_override=True)
        self.assertTrue(all(row["leaf_type"] == "clause" for row in records))
        self.assertEqual(
            [str(entry["block_type"]) for entry in manifest["leaves"]],
            ["table_row", "table_block", "appendix_normative"],
        )
        self.assertEqual(
            manifest["block_type_mapping"]["block_type_counts"],
            {"appendix_normative": 1, "table_block": 1, "table_row": 1},
        )

    def test_unknown_block_type_fails_with_file_value_and_count(self) -> None:
        rows = [
            _row("c1", "第一条", "正文甲", "示例文档 > 第一条"),
            _row("x1", "第二条", "流程图", "示例文档 > 第二条", block_type="flow_chart"),
            _row("x2", "第三条", "另一张流程图", "示例文档 > 第三条", block_type="flow_chart"),
            _row("x3", "第四条", "未知块", "示例文档 > 第四条", block_type=""),
        ]
        with self.assertRaises(SystemExit) as ctx:
            convert_rows(rows, eval_override=True)
        message = str(ctx.exception)
        self.assertIn("未知 block_type", message)
        self.assertIn("示例文档.pdf", message)
        self.assertIn("'flow_chart'", message)
        self.assertIn("条数=2", message)
        self.assertIn("'<空>'", message)

    def test_skeleton_section_is_dropped_by_the_container_rule(self) -> None:
        rows = [
            _row("sk", "第一章", "第一章", "示例文档 > 第一章", block_type="skeleton_section"),
            _row("c1", "第一条", "正文甲", "示例文档 > 第一章 > 第一条", "sk"),
        ]
        records, manifest = convert_rows(rows, eval_override=True)
        self.assertEqual(len(records), 1)
        self.assertEqual(manifest["block_type_mapping"]["container_dropped"], 1)
        self.assertEqual(manifest["block_type_mapping"]["block_type_counts"], {"clause": 1})

    def test_skeleton_section_survivor_fails(self) -> None:
        rows = [
            _row("sk", "第一章", "第一章总则", "示例文档 > 第一章", block_type="skeleton_section"),
            _row("c1", "第一条", "正文甲", "示例文档 > 第一章 > 第一条"),
        ]
        with self.assertRaises(SystemExit) as ctx:
            convert_rows(rows, eval_override=True)
        message = str(ctx.exception)
        self.assertIn("容器 block_type 未被丢弃", message)
        self.assertIn("skeleton_section", message)
        self.assertIn("条数=1", message)

    def test_mapping_table_has_no_silent_clause_default(self) -> None:
        self.assertEqual(BLOCK_TYPE_TO_LEAF_TYPE["definition"], "definition")
        self.assertNotIn("skeleton_section", BLOCK_TYPE_TO_LEAF_TYPE)


class ConvertStatusTests(unittest.TestCase):
    def test_default_maps_pending_verification_to_pending_confirmation(self) -> None:
        rows = [
            _row("c1", "第一条", "正文甲", "示例文档 > 第一条", citable_as_source=True),
            _row("c2", "第二条", "正文乙", "示例文档 > 第二条", citable_as_source=True),
        ]
        records, manifest = convert_rows(rows)
        self.assertTrue(all(row["valid"] == "待确认" for row in records))
        self.assertEqual(manifest["source_pdf"]["valid"], "待确认")
        self.assertEqual(manifest["source_pdf"]["source_status"], "待核实")
        self.assertIs(manifest["source_pdf"]["eval_override"], False)
        self.assertTrue(all(entry["stored_valid"] == "待确认" for entry in manifest["leaves"]))
        self.assertTrue(all(entry["source_status"] == "待核实" for entry in manifest["leaves"]))

    def test_eval_override_stores_current_and_records_uncitable_source(self) -> None:
        rows = [_row("c1", "第一条", "正文甲", "示例文档 > 第一条")]
        records, manifest = convert_rows(rows, eval_override=True)
        self.assertEqual(records[0]["valid"], "现行")
        self.assertIs(manifest["source_pdf"]["eval_override"], True)
        self.assertIs(manifest["leaves"][0]["citable_as_source"], False)
        self.assertIn("不代表现行有效", str(manifest["leaves"][0]["revision_note"]))

    def test_unsupported_status_fails(self) -> None:
        rows = [
            _row("c1", "第一条", "正文甲", "示例文档 > 第一条", status="已发布"),
            _row("c2", "第二条", "正文乙", "示例文档 > 第二条", status="已发布"),
        ]
        with self.assertRaises(SystemExit) as ctx:
            convert_rows(rows, eval_override=True)
        message = str(ctx.exception)
        self.assertIn("不支持的 status", message)
        self.assertIn("'已发布'", message)
        self.assertIn("条数=2", message)

    def test_uncitable_source_is_refused_without_override(self) -> None:
        rows = [_row("c1", "第一条", "正文甲", "示例文档 > 第一条")]
        with self.assertRaises(SystemExit) as ctx:
            convert_rows(rows)
        self.assertIn("citable_as_source", str(ctx.exception))


class ConvertMultiDocumentTests(unittest.TestCase):
    def test_same_article_in_two_documents_keeps_distinct_leaf_ids(self) -> None:
        first, _ = convert_rows(
            [_row("c1", "第一条", "正文甲", "甲文档 > 第一条", source_file="甲文档.pdf")],
            eval_override=True,
        )
        second, _ = convert_rows(
            [_row("c1", "第一条", "正文甲", "乙文档 > 第一条", source_file="乙文档.pdf")],
            eval_override=True,
        )
        self.assertEqual(first[0]["locator"], "甲文档·第一条")
        self.assertEqual(second[0]["locator"], "乙文档·第一条")
        self.assertNotEqual(first[0]["doc_id"], second[0]["doc_id"])
        self.assertNotEqual(first[0]["leaf_id"], second[0]["leaf_id"])


class ConvertSliceMatchTests(unittest.TestCase):
    def test_keeps_cited_parent_and_matches_slice_text(self) -> None:
        rows = [
            _row("chapter", "第一章", "第一章总则第一条 正文甲", "示例文档 > 第一章"),
            _row("a", "第一条", "正文甲", "示例文档 > 第一章 > 第一条", "chapter"),
            _row("outline", "5", "运行与维护", "示例文档 > 5 运行与维护"),
            _row("flow", "5.1", "工艺流程\n卸车、待机、加注", "示例文档 > 5 运行与维护 > 5.1 工艺流程", "outline"),
            _row("unload", "5.1.1", "卸车流程说明", "示例文档 > 5.1 工艺流程 > 5.1.1 卸车", "flow"),
            _row("r1", "附录 A", "维护项目行一", "示例文档 > 附录 A > 行1"),
            _row("r2", "附录 A", "维护项目行二", "示例文档 > 附录 A > 行2"),
            _row("dup1", "7.4", "燃料气用量执行6.4。", "示例文档 > 7.4 燃料气用量"),
            _row("dup2", "7.4", "燃料气用量执行6.4。", "示例文档 > 7.4 燃料气用量"),
        ]
        records, _manifest = convert_rows(rows, eval_override=True)
        locators = [str(row["locator"]) for row in records]
        self.assertEqual(len(locators), len(set(locators)))
        self.assertNotIn("示例文档·第一章", locators)
        self.assertNotIn("示例文档·5", locators)
        self.assertIn("示例文档·5.1", locators)
        self.assertEqual(sum(1 for row in records if row["text"] == "燃料气用量执行6.4。"), 1)
        appendix = [locator for locator in locators if "附录 A" in locator]
        self.assertEqual(len(appendix), 2)
        self.assertTrue(all(locator.count("·") >= 2 for locator in appendix))

        workbook_path = ROOT / "artifacts" / "_tmp_slice_match.xlsx"
        workbook_path.parent.mkdir(parents=True, exist_ok=True)
        book = Workbook()
        sheet = book.active
        sheet.append(["编号", "问题", "出处", "对应切片内容"])
        sheet.append(["x", "行二问什么？", "附录 A", "维护项目行二"])
        sheet.append(["y", "流程包含卸车吗？", "5.1", "工艺流程 卸车、待机、加注"])
        sheet.append(["z", "重复条款问什么？", "别的编号", "燃料气用量执行6.4。"])
        book.save(workbook_path)
        book.close()
        try:
            questions = questions_for_workbook(workbook_path, records)
        finally:
            workbook_path.unlink(missing_ok=True)
        by_question = {row["question"]: row for row in questions}
        self.assertIn("行2", str(by_question["行二问什么？"]["correct_locators"]))
        self.assertEqual(by_question["流程包含卸车吗？"]["correct_locators"], "示例文档·5.1")
        self.assertIn("slice_check=exact", str(by_question["重复条款问什么？"]["notes"]))
        self.assertNotIn("别的编号", str(by_question["重复条款问什么？"]["correct_locators"]))


if __name__ == "__main__":
    unittest.main()

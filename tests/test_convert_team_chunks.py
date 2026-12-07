from __future__ import annotations

import json
import unittest
from pathlib import Path

from openpyxl import Workbook

from app.leaf_schema import LEAF_ID_PATTERN
from scripts.convert_team_chunks_to_leaves import convert_rows, questions_for_workbook

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "导入文件" / "jsonl" / "国家管网集团信息化管理暂行办法.pdf.jsonl"


class ConvertTeamChunksTests(unittest.TestCase):
    def test_drops_parents_and_mints_leaf_ids(self) -> None:
        if not SAMPLE.is_file():
            self.skipTest("team jsonl missing")
        rows = [json.loads(line) for line in SAMPLE.read_text(encoding="utf-8").splitlines() if line.strip()]
        records, manifest = convert_rows(rows)
        self.assertEqual(len(records), 39)
        self.assertTrue(all(LEAF_ID_PATTERN.fullmatch(str(row["leaf_id"])) for row in records))
        self.assertTrue(all(row["valid"] == "现行" for row in records))
        self.assertTrue(all(row["leaf_type"] == "clause" for row in records))
        self.assertNotIn("KB9-", "".join(str(row["leaf_id"]) for row in records))
        self.assertEqual(manifest["source_pdf"]["valid"], "现行")
        locators = [row["locator"] for row in records]
        self.assertEqual(len(locators), len(set(locators)))
        self.assertTrue(all("·第" in locator for locator in locators))


def _row(chunk_id: str, article: str, text: str, heading: str, parent_id: str | None = None) -> dict:
    return {
        "chunk_id": chunk_id,
        "parent_id": parent_id,
        "article": article,
        "text": text,
        "heading_path": heading,
        "_source_file": "示例文档.pdf",
        "authority_level": "企业标准",
    }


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
        records, _manifest = convert_rows(rows)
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

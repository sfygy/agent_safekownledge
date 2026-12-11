"""Leaf splitting on a synthetic document: rules, fields, and config data.

The real source PDF is not part of the repository, so the reader is fed a
fixed text that exercises every split rule. Expectations were taken from the
pre-refactor splitter on the same text.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.leaf_schema import LEAF_FIELDS
from app.leaf_splitter import (
    DOC_LEVEL,
    DOC_NAME,
    DOC_VALID,
    _stable_leaf_id,
    leaf_field_order,
    split_pdf,
)

PAGES = [
    "\n".join(
        [
            "— 1 —",
            "第一章 总则",
            "第一条 为加强站场设备设施泄漏管理，制定本细则。",
            "第二条 本细则适用于LNG接收站、油气管道站场、储气库、油库和阀室的密封点管理。",
            "第三条 术语与定义",
            "（一）密封点是指可能发生泄漏的连接部位，包括静密封和动密封。",
            "（二）逸散性泄漏是指通过静密封、动密封产生的泄漏。",
            "1. 静密封包括法兰、阀门、盲板、机械端盖。",
            "2. 动密封包括压缩机组、输油泵机组的密封部位。",
            "3. 泄漏风险等级分为I、II、III级。",
            "第二章 机构与职责",
            "第四条 集团公司生产部负责泄漏管理制度的制定和监督。",
            "第五条 所属单位二级单位负责密封点台账的建立和更新。",
            "第六条 基层管理单元负责日常泄漏检查和泄漏排查。",
            "第七条 管理和操作人员应当按规定进行泄漏检测，严禁擅自解除安全联锁。",
        ]
    ),
    "\n".join(
        [
            "— 2 —",
            "第三章 管理内容",
            "第一节 密封点管理",
            "第八条 密封点确定原则",
            "（一）设计建造阶段应当识别全部密封点，并建立密封点台账。",
            "（二）运行维护阶段应当及时更新密封点台账，动态管理密封点位置级别。",
            "第九条 密封点泄漏风险等级按照所在区域级别和密封点位置级别确定。",
            "第十条 自动化控制系统、可燃及有毒气体泄漏检测报警系统、紧急停车系统应当保持完好。",
            "第十一条 密封点台账应当包括阀门、法兰、盲板、仪表、流量计、换热器、冷却器、金属软管、补偿器。",
            "第十二条 储罐、容器、管道、管线、加热炉、ESD阀的密封点应当纳入台账。",
            "第二节 泄漏风险分级",
            "第十三条 所在区域级别划分",
            "（一）1区：连续出现或长期存在爆炸性气体混合物的环境。",
            "（二）2区：正常运行时可能出现爆炸性气体混合物的环境。",
            "（三）3区：正常运行时不可能出现爆炸性气体混合物的环境。",
            "第十四条 密封点位置级别划分",
            "（一）一级：密封点泄漏风险等级最高的位置。",
            "（二）二级：密封点泄漏风险等级较高的位置。",
            "（三）三级：密封点泄漏风险等级一般的位置。",
            "（四）四级：密封点泄漏风险等级较低的位置。",
            "第十五条 泄漏风险评估应当考虑腐蚀、防腐蚀、防爆和能量隔离。",
        ]
    ),
    "\n".join(
        [
            "— 3 —",
            "第三节 泄漏识别、检查、检测与排查",
            "第十六条 泄漏识别",
            "（一）目视观察、液膜检查和检漏液可以用于逸散性泄漏检查。",
            "（二）可燃气体检测仪、激光甲烷检漏仪可以用于泄漏检测。",
            "第十七条 泄漏检查分为日常泄漏检查和特殊工况泄漏检查。",
            "第十八条 泄漏排查",
            "1. 突发性泄漏检查、排查的重点内容包括密封点、阀门、法兰和管道。",
            "2. 泄漏排查应当覆盖储罐区、工艺区域、电缆沟和地下雨水管网。",
            "第十九条 日常泄漏检查",
            "（一）升压结束且平稳运行后，应当加密巡检48小时。",
            "（二）运行压力、运行温度异常时应当立即开展泄漏排查。",
            "第二十条 特殊工况泄漏检查应当制定现场处置方案和应急预案。",
            "第二十一条 油气、天然气泄漏应当设置警戒区，严禁动火、临时用电和受限空间作业。",
            "第四节 泄漏处置",
            "第二十二条 泄漏处置",
            "（一）发现泄漏应当立即报告并采取能量隔离、锁定管理措施。",
            "（二）火灾、爆炸、中毒窒息风险应当优先控制。",
            "第二十三条 现场处置方案应当明确警戒区、能量隔离和锁定管理要求。",
            "第二十四条 泄漏处置过程中不得擅自解除安全联锁和紧急停车系统。",
            "第二十五条 泄漏处置结束后应当恢复密封点台账并复核泄漏风险等级。",
            "第二十六条 鼓励采用防腐蚀防泄漏技术减少逸散性泄漏。",
        ]
    ),
    "\n".join(
        [
            "— 4 —",
            "第五节 泄漏与腐蚀防控",
            "第二十七条 防腐蚀防泄漏技术",
            "（一）腐蚀检查应当覆盖储罐、容器、管道和管线。",
            "（二）防腐蚀措施应当与泄漏风险等级相适应。",
            "第二十八条 密闭空间、半密闭空间、受限空间和露天区域应当分别采取防泄漏措施。",
            "第二十九条 设备泄漏检测和设备维修的员工应当经过培训。",
            "第四章 责任与监督",
            "第三十条 集团公司总部其他部门按照职责分工负责泄漏管理。",
            "第三十一条 所属单位应当对泄漏管理工作进行监督检查。",
            "第五章 附则",
            "第三十二条 本细则由集团公司生产部负责解释。",
            "第三十三条 本细则自发布之日起施行。",
            "第三十四条 暂行细则同时废止，本细则按现行版本处理。",
        ]
    ),
    "\n".join(
        [
            "— 5 —",
            "附件1",
            "泄漏风险等级表",
            "1区",
            "2区",
            "3区",
            "一级",
            "I",
            "II",
            "III",
            "二级",
            "II",
            "II",
            "III",
            "三级",
            "III",
            "III",
            "III",
            "四级",
            "III",
            "III",
            "III",
            "附件2",
            "泄漏检测常用方法",
            "1. 目视观察",
            "2. 泡沫检测法",
            "3. 激光甲烷检漏仪",
        ]
    ),
]


class _FakePage:
    def __init__(self, text: str) -> None:
        self._text = text

    def get_text(self, _kind: str) -> str:
        return self._text


class _FakeDocument:
    def __init__(self, pages: list[str]) -> None:
        self._pages = [_FakePage(text) for text in pages]

    def __iter__(self):
        return iter(self._pages)

    def close(self) -> None:
        return None


class LeafSplitterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._tmp.cleanup)
        cls.pdf_path = Path(cls._tmp.name) / "synthetic.pdf"
        cls.pdf_path.write_bytes(b"%PDF-1.4 synthetic\n")
        with patch("pymupdf.open", return_value=_FakeDocument(PAGES)):
            cls.leaves, cls.review_rows, cls.manifest = split_pdf(cls.pdf_path)
        cls.by_locator = {leaf["locator"]: leaf for leaf in cls.leaves}

    def test_every_split_rule_produces_the_expected_leaf_count(self) -> None:
        self.assertEqual(
            self.manifest["counts"],
            {
                "article_count": 34,
                "body_leaf_count": 47,
                "attachment1_leaf_count": 12,
                "attachment2_leaf_count": 3,
                "total_leaf_count": 62,
            },
        )
        self.assertEqual(
            self.manifest["counts_by_split_rule"],
            {"article": 26, "subclause": 18, "nested_number": 3, "attachment1_matrix": 12, "attachment2_method": 3},
        )
        self.assertEqual(
            self.manifest["counts_by_leaf_type"],
            {"clause": 28, "definition": 4, "limit": 20, "responsibility": 7, "step": 3},
        )
        self.assertEqual(len(self.review_rows), len(self.leaves))

    def test_every_leaf_carries_the_23_fields_in_design_order(self) -> None:
        self.assertEqual(self.manifest["leaf_schema"]["field_count"], 23)
        for leaf in self.leaves:
            self.assertEqual(tuple(leaf_field_order(leaf)), LEAF_FIELDS)
            self.assertEqual(set(leaf), set(LEAF_FIELDS))
            self.assertEqual(leaf["doc_name"], DOC_NAME)
            self.assertEqual(leaf["level"], DOC_LEVEL)
            self.assertEqual(leaf["valid"], DOC_VALID)
            self.assertEqual(leaf["safety_topic"], [])
            self.assertEqual(leaf["ontology_refs"], [])
            self.assertTrue(leaf["leaf_id"].startswith("kb-safety-2026-"))

    def test_nested_numbers_keep_the_article_title_as_context(self) -> None:
        leaf = self.by_locator["第三条（二）1."]
        self.assertEqual(leaf["leaf_type"], "definition")
        self.assertEqual(leaf["question_types"], ["概念原理类"])
        self.assertEqual(leaf["title_name"], "第一章 总则")
        self.assertTrue(leaf["text"].startswith("术语与定义（二）逸散性泄漏是指"))
        self.assertIn("1. 静密封包括法兰、阀门、盲板、机械端盖。", leaf["text"])
        self.assertEqual(leaf["equipment_type"], ["法兰", "阀门", "盲板"])
        self.assertEqual(leaf["keywords"][:2], ["术语与定义", "逸散性泄漏"])

    def test_limits_are_read_from_articles_and_the_attachment_matrix(self) -> None:
        area = self.by_locator["第十三条（一）"]
        self.assertEqual(area["leaf_type"], "limit")
        self.assertEqual(area["title_name"], "第三章 管理内容第二节 泄漏风险分级")
        self.assertEqual(
            (area["limit_name"], area["limit_value"], area["limit_unit"]),
            ("所在区域级别", "1", "区"),
        )
        self.assertEqual(area["limit_condition"], "连续出现或长期存在爆炸性气体混合物的环境。")
        self.assertEqual(area["area"], ["1区"])

        patrol = self.by_locator["第十九条（一）"]
        self.assertEqual(
            (patrol["limit_name"], patrol["limit_value"], patrol["limit_unit"]),
            ("平稳运行后加密巡检持续时间", "48", "小时"),
        )
        self.assertEqual(patrol["limit_condition"], "升压结束且平稳运行后")
        self.assertEqual(patrol["obligation"], "shall")

        matrix = self.by_locator["附件1/区域1区/位置一级"]
        self.assertEqual(matrix["title_name"], "第六章 附件附件1 泄漏风险等级表")
        self.assertEqual(
            (matrix["limit_name"], matrix["limit_value"], matrix["limit_unit"]),
            ("泄漏风险等级", "I", "级"),
        )
        self.assertEqual(matrix["limit_condition"], "区域级别为1区且密封点位置级别为一级")

    def test_attachment_methods_become_steps_and_obligations_keep_their_order(self) -> None:
        method = self.by_locator["附件2/方法1"]
        self.assertEqual(method["leaf_type"], "step")
        self.assertEqual(method["question_types"], ["流程步骤类"])
        self.assertEqual(method["text"], "泄漏检测常用方法。目视观察")

        self.assertEqual(self.by_locator["第一条"]["obligation"], "")
        self.assertEqual(self.by_locator["第四条"]["obligation"], "shall")
        self.assertEqual(self.by_locator["第七条"]["obligation"], "shall_not")
        self.assertEqual(self.by_locator["第二十六条"]["obligation"], "may")

    def test_leaf_ids_stay_stable_for_the_same_document_and_locator(self) -> None:
        ids = [leaf["leaf_id"] for leaf in self.leaves]
        self.assertEqual(len(set(ids)), len(ids))
        self.assertEqual(self.manifest["source_pdf"]["doc_id"], self.leaves[0]["doc_id"])
        for leaf in self.leaves:
            self.assertEqual(leaf["leaf_id"], _stable_leaf_id(leaf["doc_id"], leaf["locator"]))
        with patch("pymupdf.open", return_value=_FakeDocument(PAGES)):
            again, _review, _manifest = split_pdf(self.pdf_path)
        self.assertEqual([leaf["leaf_id"] for leaf in again], ids)


if __name__ == "__main__":
    unittest.main()

"""Static YAML configuration loading for the agent card and the leaf splitter."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from app.a2a.card import CARD_CACHE_CONTROL, build_agent_card
from app.config import Settings
from app.configs import (
    CONFIG_DIR,
    LEAF_SPLITTER_FILE,
    AgentCardConfig,
    ConfigError,
    LeafSplitterConfig,
    clear_config_cache,
    load_agent_card_config,
    load_leaf_splitter_config,
)

EXPECTED_CARD = {
    "name": "安全经验知识库",
    "description": (
        "回答 LNG 接收站的安全作业规定、风险概念和事故案例，提供原文及出处。"
        "用户问动火审批、受限空间、能量隔离、逸散性泄漏、风险分级或设备检修规定时，交给它。"
        "能力限于安全知识问答，现场应急办理、实时数据查询、设备控制和 DCS 写入由场站流程负责。"
    ),
    "version": "0.1.0",
    "supportedInterfaces": [
        {"url": "http://127.0.0.1:8000", "protocolBinding": "HTTP+JSON", "protocolVersion": "1.0"}
    ],
    "capabilities": {"streaming": True, "pushNotifications": False, "extendedAgentCard": False},
    "defaultInputModes": ["application/json"],
    "defaultOutputModes": ["application/json"],
    "skills": [
        {
            "id": "safety_experience_kb",
            "name": "安全经验知识问答",
            "description": "供大脑探活，能力为安全知识文字问答",
            "tags": ["knowledge_qa", "safety"],
            "inputModes": ["application/json"],
            "outputModes": ["application/json"],
        }
    ],
}

VALID_YAML = """
name: "测试名片"
description: "测试描述"
version: "9.9.9"
cache_control: "no-cache"
default_public_url: "http://127.0.0.1:9000"
skills:
  - id: "test_skill"
    name: "测试技能"
    description: "测试技能描述"
    tags: ["test"]
"""

VALID_LEAF_YAML = """
doc_name: "测试细则"
doc_level: "集团级"
doc_valid: "现行"
keyword_terms: ["密封点", "泄漏"]
work_types: ["动火"]
post_terms: ["操作人员"]
equipment_terms: ["阀门"]
area_terms: ["罐区"]
hazard_terms: ["泄漏"]
obligation_terms:
  shall_not: ["严禁"]
  shall: ["应当"]
  may: ["可以"]
chapter_ranges:
  - {start: 1, end: 3, title: "第一章 总则"}
section_ranges:
  - {start: 1, end: 3, title: "第一节 密封点管理"}
article_context_headings: ["术语与定义"]
"""


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "app_name": "lng-safety-kb",
        "app_env": "local",
        "llm_base_url": "",
        "llm_model": "",
        "llm_api_key": "",
        "bge_model_path": ".",
        "kingbase_url": "",
        "milvus_uri": "",
        "milvus_token": "",
        "a2a_public_url": "http://127.0.0.1:8000",
        "a2a_sqlite_path": "data/a2a_tasks.sqlite",
        "a2a_bearer_token": "",
        "a2a_send_wait_seconds": 90,
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


class AgentCardConfigTest(unittest.TestCase):
    def setUp(self) -> None:
        clear_config_cache()
        self.addCleanup(clear_config_cache)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def _write(self, text: str, name: str = "agent_card.yaml") -> Path:
        path = self.tmp / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_default_file_loads_with_the_card_fields_unchanged(self) -> None:
        self.assertTrue((CONFIG_DIR / "agent_card.yaml").is_file())
        config = load_agent_card_config()
        self.assertIsInstance(config, AgentCardConfig)
        self.assertEqual(config.name, EXPECTED_CARD["name"])
        self.assertEqual(config.description, EXPECTED_CARD["description"])
        self.assertEqual(config.version, EXPECTED_CARD["version"])
        self.assertEqual(config.cache_control, "no-store")
        self.assertEqual(config.default_public_url, "http://127.0.0.1:8000")
        self.assertEqual(
            [(skill.id, skill.name, skill.description, skill.tags) for skill in config.skills],
            [("safety_experience_kb", "安全经验知识问答", "供大脑探活，能力为安全知识文字问答", ["knowledge_qa", "safety"])],
        )
        self.assertEqual(CARD_CACHE_CONTROL, "no-store")

    def test_built_card_is_identical_to_the_previous_card(self) -> None:
        card = build_agent_card(_settings())
        self.assertEqual(
            json.dumps(card.wire(), ensure_ascii=False, sort_keys=True),
            json.dumps(EXPECTED_CARD, ensure_ascii=False, sort_keys=True),
        )

        prefixed = build_agent_card(_settings(a2a_public_url="https://station.local/services/safety-kb/"))
        self.assertEqual(
            prefixed.wire()["supportedInterfaces"][0]["url"],
            "https://station.local/services/safety-kb",
        )

        blank = build_agent_card(_settings(a2a_public_url="  "))
        self.assertEqual(blank.wire()["supportedInterfaces"][0]["url"], "http://127.0.0.1:8000")

        secured = build_agent_card(_settings(a2a_bearer_token="super-secret")).wire()
        self.assertEqual(
            secured["securitySchemes"],
            {"bearer": {"httpAuthSecurityScheme": {"scheme": "Bearer"}}},
        )
        self.assertEqual(secured["securityRequirements"], [{"schemes": {"bearer": {"list": []}}}])
        self.assertNotIn("super-secret", json.dumps(secured, ensure_ascii=False))
        self.assertEqual({key: secured[key] for key in EXPECTED_CARD}, EXPECTED_CARD)

    def test_missing_file_reports_its_path(self) -> None:
        missing = self.tmp / "missing.yaml"
        with self.assertRaises(ConfigError) as caught:
            load_agent_card_config(missing)
        self.assertIn("配置文件不存在", str(caught.exception))
        self.assertIn(str(missing), str(caught.exception))

    def test_invalid_yaml_is_rejected(self) -> None:
        path = self._write('name: "未闭合\ndescription: [\n')
        with self.assertRaises(ConfigError) as caught:
            load_agent_card_config(path)
        self.assertIn("YAML 语法错误", str(caught.exception))
        self.assertIn(str(path), str(caught.exception))

    def test_non_mapping_document_is_rejected(self) -> None:
        path = self._write("- name\n- description\n")
        with self.assertRaises(ConfigError) as caught:
            load_agent_card_config(path)
        self.assertIn("顶层必须是映射", str(caught.exception))

    def test_missing_required_field_is_rejected(self) -> None:
        for field in ("name", "description", "version", "cache_control", "default_public_url", "skills"):
            kept: list[str] = []
            skipping = False
            for line in VALID_YAML.splitlines():
                if line.startswith(f"{field}:"):
                    skipping = True
                    continue
                if skipping and (line.startswith(" ") or not line.strip()):
                    continue
                skipping = False
                kept.append(line)
            path = self._write("\n".join(kept) + "\n", name=f"missing_{field}.yaml")
            with self.subTest(field=field), self.assertRaises(ConfigError) as caught:
                load_agent_card_config(path)
            self.assertIn("字段校验失败", str(caught.exception))
            self.assertIn(field, str(caught.exception))

    def test_unknown_field_and_blank_value_are_rejected(self) -> None:
        extra = self._write(VALID_YAML + 'bearer_token: "secret"\n', name="extra.yaml")
        with self.assertRaises(ConfigError) as caught:
            load_agent_card_config(extra)
        self.assertIn("字段校验失败", str(caught.exception))

        blank = self._write(VALID_YAML.replace('name: "测试名片"', 'name: ""'), name="blank.yaml")
        with self.assertRaises(ConfigError) as caught:
            load_agent_card_config(blank)
        self.assertIn("字段校验失败", str(caught.exception))

    def test_custom_path_is_cached_until_the_cache_is_cleared(self) -> None:
        path = self._write(VALID_YAML)
        first = load_agent_card_config(path)
        self.assertEqual(first.name, "测试名片")
        self.assertEqual(first.version, "9.9.9")

        path.write_text(VALID_YAML.replace("9.9.9", "1.2.3"), encoding="utf-8")
        self.assertIs(load_agent_card_config(path), first)
        self.assertEqual(load_agent_card_config().version, "0.1.0")

        clear_config_cache()
        self.assertEqual(load_agent_card_config(path).version, "1.2.3")
        self.assertEqual(load_agent_card_config().version, "0.1.0")


class LeafSplitterConfigTest(unittest.TestCase):
    def setUp(self) -> None:
        clear_config_cache()
        self.addCleanup(clear_config_cache)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def _write(self, text: str, name: str = "leaf_splitter.yaml") -> Path:
        path = self.tmp / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_default_file_keeps_the_previous_domain_data(self) -> None:
        self.assertTrue((CONFIG_DIR / LEAF_SPLITTER_FILE).is_file())
        config = load_leaf_splitter_config()
        self.assertIsInstance(config, LeafSplitterConfig)
        self.assertEqual(config.doc_name, "国家管网集团站场设备设施泄漏管理细则")
        self.assertEqual(config.doc_level, "集团级")
        self.assertEqual(config.doc_valid, "现行")
        self.assertEqual(config.keyword_terms[0], "突发性泄漏检查、排查的重点内容")
        self.assertEqual(config.keyword_terms[-1], "中毒窒息")
        self.assertEqual(len(config.keyword_terms), 75)
        self.assertEqual(config.work_types, ["盲板抽堵", "受限空间", "临时用电", "动火", "吊装", "高处", "动土", "断路"])
        self.assertEqual(config.post_terms[0], "集团公司生产部")
        self.assertEqual(config.equipment_terms[0], "可燃及有毒气体泄漏检测报警系统")
        self.assertEqual(config.area_terms[:3], ["密闭空间", "半密闭空间", "受限空间"])
        self.assertEqual(config.hazard_terms, ["中毒窒息", "火灾", "爆炸", "泄漏", "腐蚀"])
        self.assertEqual(config.obligation_terms.shall_not, ["严禁", "禁止", "不得"])
        self.assertEqual(config.obligation_terms.shall, ["应当", "必须", "负责", "应", "须", "需"])
        self.assertEqual(config.obligation_terms.may, ["宜", "可以", "可", "鼓励", "参照"])
        self.assertEqual(
            [(item.start, item.end, item.title) for item in config.chapter_ranges],
            [(1, 3, "第一章 总则"), (4, 7, "第二章 机构与职责"), (8, 29, "第三章 管理内容"),
             (30, 31, "第四章 责任与监督"), (32, 34, "第五章 附则")],
        )
        self.assertEqual(
            [(item.start, item.end, item.title) for item in config.section_ranges],
            [(8, 12, "第一节 密封点管理"), (13, 15, "第二节 泄漏风险分级"),
             (16, 21, "第三节 泄漏识别、检查、检测与排查"), (22, 26, "第四节 泄漏处置"),
             (27, 29, "第五节 泄漏与腐蚀防控")],
        )
        self.assertEqual(config.article_context_headings[0], "所在区域级别划分")

    def test_missing_file_reports_its_path(self) -> None:
        missing = self.tmp / "missing.yaml"
        with self.assertRaises(ConfigError) as caught:
            load_leaf_splitter_config(missing)
        self.assertIn("配置文件不存在", str(caught.exception))
        self.assertIn(str(missing), str(caught.exception))

    def test_invalid_yaml_and_non_mapping_document_are_rejected(self) -> None:
        broken = self._write('doc_name: "未闭合\nkeyword_terms: [\n', name="broken.yaml")
        with self.assertRaises(ConfigError) as caught:
            load_leaf_splitter_config(broken)
        self.assertIn("YAML 语法错误", str(caught.exception))

        listing = self._write("- doc_name\n- doc_level\n", name="listing.yaml")
        with self.assertRaises(ConfigError) as caught:
            load_leaf_splitter_config(listing)
        self.assertIn("顶层必须是映射", str(caught.exception))

    def test_missing_required_field_is_rejected(self) -> None:
        for field in ("doc_name", "keyword_terms", "obligation_terms", "chapter_ranges", "section_ranges"):
            lines = [
                line
                for line in VALID_LEAF_YAML.splitlines()
                if not line.startswith(f"{field}:")
                and not (field == "obligation_terms" and line.startswith("  "))
                and not (field in {"chapter_ranges", "section_ranges"} and line.startswith("  - {"))
            ]
            path = self._write("\n".join(lines) + "\n", name=f"missing_{field}.yaml")
            with self.subTest(field=field), self.assertRaises(ConfigError) as caught:
                load_leaf_splitter_config(path)
            self.assertIn("字段校验失败", str(caught.exception))
            self.assertIn(field, str(caught.exception))

    def test_unknown_field_blank_term_and_bad_range_are_rejected(self) -> None:
        cases = {
            "extra.yaml": VALID_LEAF_YAML + 'bearer_token: "secret"\n',
            "blank.yaml": VALID_LEAF_YAML.replace('keyword_terms: ["密封点", "泄漏"]', 'keyword_terms: ["密封点", " "]'),
            "empty.yaml": VALID_LEAF_YAML.replace('hazard_terms: ["泄漏"]', "hazard_terms: []"),
            "range.yaml": VALID_LEAF_YAML.replace("{start: 1, end: 3, title: \"第一章 总则\"}", "{start: 9, end: 3, title: \"第一章 总则\"}"),
            "type.yaml": VALID_LEAF_YAML.replace('doc_name: "测试细则"', "doc_name: 7"),
        }
        for name, text in cases.items():
            path = self._write(text, name=name)
            with self.subTest(case=name), self.assertRaises(ConfigError) as caught:
                load_leaf_splitter_config(path)
            self.assertIn("字段校验失败", str(caught.exception))
            self.assertIn(str(path), str(caught.exception))

    def test_custom_path_is_cached_until_the_cache_is_cleared(self) -> None:
        path = self._write(VALID_LEAF_YAML)
        first = load_leaf_splitter_config(path)
        self.assertEqual(first.doc_name, "测试细则")
        self.assertEqual(first.keyword_terms, ["密封点", "泄漏"])

        path.write_text(VALID_LEAF_YAML.replace("测试细则", "修订细则"), encoding="utf-8")
        self.assertIs(load_leaf_splitter_config(path), first)
        self.assertEqual(load_leaf_splitter_config().doc_name, "国家管网集团站场设备设施泄漏管理细则")

        clear_config_cache()
        self.assertEqual(load_leaf_splitter_config(path).doc_name, "修订细则")
        self.assertEqual(load_leaf_splitter_config().doc_name, "国家管网集团站场设备设施泄漏管理细则")


if __name__ == "__main__":
    unittest.main()

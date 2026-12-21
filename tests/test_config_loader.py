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
    QUESTION_RULES_FILE,
    AgentCardConfig,
    ConfigError,
    LeafSplitterConfig,
    QuestionRulesConfig,
    clear_config_cache,
    load_agent_card_config,
    load_leaf_splitter_config,
    load_question_rules_config,
)

EXPECTED_CARD = {
    "name": "安全经验知识库",
    "description": (
        "在规程写不全、需要结合具体情况拿主意时给出经验判断：要不要做、能不能继续、快慢多少、时机、是否真实、定几级。"
        "覆盖港务（船岸兼容、卸料）、工艺（储罐、BOG）、机械、安全（动火、受限空间、能量隔离）等已上线专业。"
        "需要说明对象和当前情况（工况、读数或现场描述），没说清时先请用户补充。"
        "输出判断、依据（规定条款、经验、案例）、建议、把握程度和适用边界，标注“经验建议”，最终由人决定。"
        "也接受数智员工研判节点的调用。"
        "只问规定条文、数值或有没有案例的问题不接，交给安全知识问答；不接报警处置流程和防台任务办理，不识别照片，不操作设备，不写 DCS，不下发工单或调度指令。"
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
            "description": "仅供探活。大脑不选择此技能。",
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
        "opengauss_url": "",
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
            [("safety_experience_kb", "安全经验知识问答", EXPECTED_CARD["skills"][0]["description"], ["knowledge_qa", "safety"])],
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


VALID_RULES_YAML = """
entities:
  work_types: ["动火"]
  equipment: ["阀门"]
  hazards: ["泄漏"]
  posts: ["站长"]
  areas: ["储罐区"]
  env_conditions: ["雷雨"]
  clarify_equipment: ["流量计"]
  equipment_catalog:
    - {id: "equipment-type:valve", label: "阀门", aliases: ["阀门"]}
  unspecified_card: {id: "equipment-type:unspecified", label: "请补充位号或设备类型"}
reading:
  compound_cues: ["什么"]
  false_negation: ["能不能"]
  negative_markers: ["不能"]
  asks_for_conditions: ["什么情况下"]
  premise_cues: ["是不是"]
  procedure_cues: ["怎么办"]
  ventilation_absent: ["没有强制通风设施"]
  ventilation_present: "具有强制通风设施"
paths:
  path3_mode:
    条款规定类: "recall_only"
    数值参数类: "recall_only"
    流程步骤类: "required"
    职责归属类: "optional"
    是否判定类: "optional"
    概念原理类: "required"
    比较差异类: "required"
    查找定位类: "optional"
    物料设备属性类: "recall_only"
    案例经验类: "required"
  path1_never: ["概念原理类"]
  path1_always: ["职责归属类"]
intent:
  emergency_markers: ["着火"]
  realtime_markers: ["现在"]
  knowledge_cues: ["如何"]
  opening_question_cues: ["谁"]
  full_question_cues: ["？"]
  equipment_hints: ["阀门"]
  out_of_scope_speech:
    emergency: "这个问题交给应急处置。"
    realtime_query: "这个问题交给实时或统计查询。"
    equipment_control: "本轮问题超出安全知识问答范围。"
question_types:
  - {type: "案例经验类", markers: ["案例"]}
  - {type: "比较差异类", markers: ["区别"]}
  - {type: "查找定位类", markers: ["哪一条"]}
  - {type: "职责归属类", markers: ["职责"]}
  - {type: "是否判定类", markers: ["能否"]}
  - {type: "数值参数类", markers: ["多少"]}
  - {type: "流程步骤类", markers: ["步骤"]}
  - {type: "物料设备属性类", markers: ["材质"]}
  - {type: "概念原理类", markers: ["什么是"]}
selection:
  exclusive_leaf_types:
    概念原理类: ["definition"]
  boost_leaf_types:
    流程步骤类: ["step"]
  vector_recall_only: ["条款规定类", "数值参数类", "物料设备属性类"]
  max_citations: 5
  strong_keyword_score: 15
  recall_floor: 8
"""


class QuestionRulesConfigTest(unittest.TestCase):
    def setUp(self) -> None:
        clear_config_cache()
        self.addCleanup(clear_config_cache)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def _write(self, text: str, name: str = "question_rules.yaml") -> Path:
        path = self.tmp / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_default_file_keeps_the_previous_rule_data(self) -> None:
        from app.query import (
            _OUT_OF_SCOPE_SPEECH,
            _QUESTION_TYPE_RULES,
            _RECALL_FLOOR,
            _STRONG_KEYWORD_SCORE,
            _VECTOR_RECALL_ONLY,
            MAX_CITATIONS,
        )
        from app.question_pipeline import _EQUIPMENT_CATALOG, _PATH3_MODE, _WORK_TYPES

        self.assertTrue((CONFIG_DIR / QUESTION_RULES_FILE).is_file())
        config = load_question_rules_config()
        self.assertIsInstance(config, QuestionRulesConfig)
        self.assertEqual(tuple(config.entities.work_types), _WORK_TYPES)
        self.assertEqual(len(config.entities.env_conditions), 22)
        self.assertEqual(
            tuple((item.id, item.label, tuple(item.aliases)) for item in config.entities.equipment_catalog),
            _EQUIPMENT_CATALOG,
        )
        self.assertEqual(
            config.entities.unspecified_card.model_dump(),
            {"id": "equipment-type:unspecified", "label": "请补充位号或设备类型"},
        )
        self.assertEqual(dict(config.paths.path3_mode), _PATH3_MODE)
        self.assertEqual(len(config.question_types), 9)
        self.assertEqual(
            tuple((rule.type, tuple(rule.markers)) for rule in config.question_types),
            _QUESTION_TYPE_RULES,
        )
        self.assertEqual(dict(config.intent.out_of_scope_speech), _OUT_OF_SCOPE_SPEECH)
        self.assertEqual(frozenset(config.selection.vector_recall_only), _VECTOR_RECALL_ONLY)
        self.assertEqual(config.selection.max_citations, MAX_CITATIONS)
        self.assertEqual(config.selection.strong_keyword_score, _STRONG_KEYWORD_SCORE)
        self.assertEqual(config.selection.recall_floor, _RECALL_FLOOR)

    def test_missing_file_reports_its_path(self) -> None:
        missing = self.tmp / "missing.yaml"
        with self.assertRaises(ConfigError) as caught:
            load_question_rules_config(missing)
        self.assertIn("配置文件不存在", str(caught.exception))
        self.assertIn(str(missing), str(caught.exception))

    def test_invalid_yaml_and_non_mapping_document_are_rejected(self) -> None:
        broken = self._write('entities: "未闭合\nreading: [\n', name="broken.yaml")
        with self.assertRaises(ConfigError) as caught:
            load_question_rules_config(broken)
        self.assertIn("YAML 语法错误", str(caught.exception))

        listing = self._write("- entities\n- reading\n", name="listing.yaml")
        with self.assertRaises(ConfigError) as caught:
            load_question_rules_config(listing)
        self.assertIn("顶层必须是映射", str(caught.exception))

    def test_missing_required_field_is_rejected(self) -> None:
        for field, line in (
            ("entities", "entities:\n"),
            ("hazards", '  hazards: ["泄漏"]\n'),
            ("reading", "reading:\n"),
            ("paths", "paths:\n"),
            ("intent", "intent:\n"),
            ("question_types", "question_types:\n"),
            ("selection", "selection:\n"),
            ("recall_floor", "  recall_floor: 8\n"),
        ):
            if field in {"entities", "reading", "paths", "intent", "question_types", "selection"}:
                kept: list[str] = []
                skipping = False
                for raw in VALID_RULES_YAML.splitlines(keepends=True):
                    if raw.startswith(f"{field}:"):
                        skipping = True
                        continue
                    if skipping and (raw.startswith(" ") or not raw.strip()):
                        continue
                    skipping = False
                    kept.append(raw)
                text = "".join(kept)
            else:
                text = VALID_RULES_YAML.replace(line, "")
            path = self._write(text, name=f"missing_{field}.yaml")
            with self.subTest(field=field), self.assertRaises(ConfigError) as caught:
                load_question_rules_config(path)
            self.assertIn("字段校验失败", str(caught.exception))
            self.assertIn(field, str(caught.exception))

    def test_unknown_field_blank_term_and_bad_value_are_rejected(self) -> None:
        cases = {
            "extra.yaml": VALID_RULES_YAML + 'bearer_token: "secret"\n',
            "blank.yaml": VALID_RULES_YAML.replace('work_types: ["动火"]', 'work_types: ["动火", " "]'),
            "empty.yaml": VALID_RULES_YAML.replace('hazards: ["泄漏"]', "hazards: []"),
            "mode.yaml": VALID_RULES_YAML.replace('条款规定类: "recall_only"', '条款规定类: "maybe"'),
            "type.yaml": VALID_RULES_YAML.replace('path1_never: ["概念原理类"]', 'path1_never: ["未知题型"]'),
            "recall.yaml": VALID_RULES_YAML.replace(
                'vector_recall_only: ["条款规定类", "数值参数类", "物料设备属性类"]',
                'vector_recall_only: ["条款规定类", "物料设备属性类"]',
            ),
            "limit.yaml": VALID_RULES_YAML.replace("max_citations: 5", "max_citations: 0"),
            "ten.yaml": VALID_RULES_YAML.replace('  - {type: "概念原理类", markers: ["什么是"]}\n', ""),
        }
        for name, text in cases.items():
            path = self._write(text, name=name)
            with self.subTest(case=name), self.assertRaises(ConfigError) as caught:
                load_question_rules_config(path)
            self.assertIn("字段校验失败", str(caught.exception))
            self.assertIn(str(path), str(caught.exception))

    def test_custom_path_is_cached_until_the_cache_is_cleared(self) -> None:
        path = self._write(VALID_RULES_YAML)
        first = load_question_rules_config(path)
        self.assertEqual(first.entities.work_types, ["动火"])
        self.assertEqual(first.selection.recall_floor, 8)

        path.write_text(VALID_RULES_YAML.replace("recall_floor: 8", "recall_floor: 12"), encoding="utf-8")
        self.assertIs(load_question_rules_config(path), first)
        self.assertEqual(load_question_rules_config().selection.recall_floor, 8)

        clear_config_cache()
        self.assertEqual(load_question_rules_config(path).selection.recall_floor, 12)
        self.assertEqual(load_question_rules_config().selection.recall_floor, 8)


if __name__ == "__main__":
    unittest.main()

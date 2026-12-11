"""Static YAML configuration loading for the agent card."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from app.a2a.card import CARD_CACHE_CONTROL, build_agent_card
from app.config import Settings
from app.configs import (
    CONFIG_DIR,
    AgentCardConfig,
    ConfigError,
    clear_config_cache,
    load_agent_card_config,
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


if __name__ == "__main__":
    unittest.main()

"""Checks that answers quote Kingbase text and leave numbers unchanged."""

from __future__ import annotations

import os
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from app.query import (
    answer_from_hits,
    answer_question,
    classify_query,
    contextualize_question,
    filter_vector_hits,
    get_last_select_diagnostics,
    has_numeric_expression,
    merge_hits,
    select_citations,
    unquoted_residue,
)


# The switches that reproduce the pre-LNG-035 answer assembly. Tests that
# verify those mechanisms pin them so the new defaults do not change what
# they assert. The new defaults are covered by RetrievalEngineSwitchTest.
LEGACY_SWITCHES = {
    "LNG_KEYWORD_MODE": "legacy",
    "LNG_FUSION_MODE": "legacy",
    "LNG_CONCEPT_EXCLUSIVE_MODE": "exclusive",
    "LNG_VECTOR_GATE_MODE": "strict",
}


def leaf(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "leaf_id": "kb-safety-2026-000000000001",
        "doc_name": "示例细则",
        "title_name": "第一章 总则",
        "locator": "第一条",
        "leaf_type": "clause",
        "text": "严禁超温、超压运行。",
        "level": "集团级",
        "obligation": "shall_not",
        "limit_name": None,
        "limit_value": None,
        "limit_unit": None,
        "limit_condition": None,
        "path": "keyword",
        "score": 10,
    }
    row.update(overrides)
    return row


class AnswerAssemblyTest(unittest.TestCase):
    """The pre-LNG-035 mechanisms, with the legacy engine switches pinned."""

    def setUp(self) -> None:
        legacy = patch.dict(os.environ, LEGACY_SWITCHES, clear=False)
        legacy.start()
        self.addCleanup(legacy.stop)

    def test_speech_quotes_obligation_words(self) -> None:
        result = answer_from_hits("能不能超温", [leaf()], [])
        speech = result["speech"]
        self.assertIn("严禁超温、超压运行。", speech)
        self.assertIn("出处：《示例细则》第一条。", speech)
        self.assertEqual(unquoted_residue(speech, ["严禁超温、超压运行。"]), "")
        self.assertEqual(result["output"]["answer_status"], "answered")
        self.assertEqual(result["output"]["citations"][0]["title_name"], "第一章 总则")
        self.assertEqual(result["output"]["paths_used"], ["keyword", "vector"])

    def test_definition_does_not_use_other_leaf_types(self) -> None:
        definition = leaf(
            leaf_id="definition",
            leaf_type="definition",
            locator="第三条（二）",
            text="逸散性泄漏主要是介质从密封处发生非预期泄漏。",
            obligation="",
            score=20,
        )
        clause = leaf(
            leaf_id="clause",
            text="应加强泄漏管控。",
            obligation="shall",
            path="vector",
            score=0.9,
        )
        result = answer_from_hits("什么是逸散性泄漏", [definition], [clause])
        citations = result["output"]["citations"]
        self.assertEqual([item["leaf_id"] for item in citations], ["definition"])
        self.assertNotIn("应加强", result["speech"])

    def test_definition_keeps_the_named_term(self) -> None:
        named = leaf(
            leaf_id="named",
            leaf_type="definition",
            locator="第三条（二）",
            text="术语与定义（二）逸散性泄漏主要是介质从密封处发生非预期泄漏。",
            obligation="",
            score=8,
        )
        other = leaf(
            leaf_id="other",
            leaf_type="definition",
            locator="第三条（三）",
            text="术语与定义（三）突发性泄漏主要是介质不受控制地溢出。",
            obligation="",
            score=7,
        )
        result = answer_from_hits("什么是逸散性泄漏", [named, other], [])
        self.assertEqual([item["leaf_id"] for item in result["output"]["citations"]], ["named"])

    def test_missing_case_falls_back_to_clause(self) -> None:
        result = answer_from_hits("有没有泄漏案例", [leaf()], [])
        self.assertEqual(result["output"]["answer_status"], "answered")
        self.assertEqual([item["leaf_id"] for item in result["output"]["citations"]], [leaf()["leaf_id"]])
        self.assertIn("严禁超温、超压运行。", result["speech"])
        self.assertNotIn("库中没有对应案例。", result["speech"])

    def test_different_conditions_are_not_conflicts(self) -> None:
        zone_one = leaf(
            leaf_id="zone-1",
            leaf_type="limit",
            locator="第十三条（一）",
            text="1 区：不具有强制通风设施的密闭空间。",
            obligation="",
            limit_name="所在区域级别",
            limit_value="1",
            limit_unit="区",
            limit_condition="不具有强制通风设施的密闭空间。",
        )
        zone_two = leaf(
            leaf_id="zone-2",
            leaf_type="limit",
            locator="第十三条（二）",
            text="2 区：具有强制通风设施的密闭空间。",
            obligation="",
            limit_name="所在区域级别",
            limit_value="2",
            limit_unit="区",
            limit_condition="具有强制通风设施的密闭空间。",
            score=9,
        )
        result = answer_from_hits("区域级别范围", [zone_one, zone_two], [])
        self.assertEqual(result["output"]["answer_status"], "answered")
        self.assertEqual(result["output"]["conflicts"], [])
        self.assertIn("1 区：不具有强制通风设施的密闭空间。", result["speech"])
        self.assertIn("2 区：具有强制通风设施的密闭空间。", result["speech"])

    def test_stricter_lower_bound_keeps_both_numbers(self) -> None:
        national = leaf(
            leaf_id="national",
            leaf_type="limit",
            locator="第1条",
            text="氧含量不低于19.5%。",
            level="国家及部委级",
            obligation="shall",
            limit_name="氧含量",
            limit_value="19.5",
            limit_unit="%",
            limit_condition="受限空间",
            score=30,
        )
        company = leaf(
            leaf_id="company",
            leaf_type="limit",
            locator="第2条",
            text="氧含量不低于20%。",
            level="集团级",
            obligation="shall",
            limit_name="氧含量",
            limit_value="20",
            limit_unit="%",
            limit_condition="受限空间",
            score=20,
        )
        result = answer_from_hits("氧含量多少", [national, company], [])
        speech = result["speech"]
        self.assertEqual(result["output"]["answer_status"], "conflict")
        self.assertEqual(result["output"]["conflicts"][0]["selected_leaf_id"], "company")
        self.assertIn("氧含量不低于20%。", speech)
        self.assertIn("氧含量不低于19.5%。", speech)
        self.assertIn("另一份文件要求较宽。", speech)
        self.assertLess(speech.index("20%"), speech.index("19.5%"))
        quotes = [item["quote"] for item in result["output"]["citations"]]
        self.assertEqual(unquoted_residue(speech, quotes), "")

    def test_same_level_conflict_does_not_pick_a_winner(self) -> None:
        left = leaf(
            leaf_id="left",
            leaf_type="limit",
            text="氧含量不低于19.5%。",
            obligation="shall",
            limit_name="氧含量",
            limit_value="19.5",
            limit_unit="%",
            limit_condition="受限空间",
        )
        right = leaf(
            leaf_id="right",
            leaf_type="limit",
            locator="第二条",
            text="氧含量不低于20%。",
            obligation="shall",
            limit_name="氧含量",
            limit_value="20",
            limit_unit="%",
            limit_condition="受限空间",
            score=9,
        )
        result = answer_from_hits("氧含量多少", [left, right], [])
        self.assertEqual(result["output"]["answer_status"], "conflict")
        self.assertIsNone(result["output"]["conflicts"][0]["selected_leaf_id"])
        self.assertIn("请对照原文判断。", result["speech"])
        self.assertNotIn("另一份文件要求较宽。", result["speech"])

    def test_weak_keyword_yields_to_vector_recall(self) -> None:
        weak = leaf(leaf_id="weak", locator="第七条", text="负责建立健全泄漏记录。", score=6)
        disposal = leaf(
            leaf_id="disposal",
            locator="第二十三条",
            text="突发性泄漏应当立即采取防范控制和应急处置措施，设置警戒区，处置泄漏点，防止事态扩大。",
            obligation="shall",
            score=6,
        )
        vector = leaf(
            leaf_id="disposal",
            locator="第二十三条",
            text=disposal["text"],
            obligation="shall",
            path="vector",
            score=0.78,
        )
        result = answer_from_hits("泄漏后怎么处置", [weak, disposal], [vector])
        self.assertEqual(result["output"]["citations"][0]["locator"], "第二十三条")
        self.assertIn("应当立即采取防范控制和应急处置措施", result["speech"])

    def test_same_heading_follows_clause_order(self) -> None:
        hits = [
            leaf(leaf_id="seven", locator="第九条（七）", text="密封点确定原则（七）台套设备按以上原则核算。", score=32, obligation=""),
            leaf(leaf_id="one", locator="第九条（一）", text="密封点确定原则（一）单独一对法兰为一个密封点。", score=32, obligation=""),
            leaf(leaf_id="three", locator="第九条（三）", text="密封点确定原则（三）仪表组件按一个密封点划分。", score=32, obligation=""),
        ]
        result = answer_from_hits("密封点确定原则", hits, [])
        self.assertEqual(
            [item["locator"] for item in result["output"]["citations"]],
            ["第九条（一）", "第九条（三）", "第九条（七）"],
        )

    def test_emergency_and_realtime_skip_search(self) -> None:
        def forbidden(*_args: object, **_kwargs: object) -> list[dict[str, object]]:
            raise AssertionError("search should not run")

        emergency = answer_question("这边漏了", keyword_search=forbidden, vector_search=forbidden)
        self.assertEqual(emergency["output"]["answer_status"], "out_of_scope")
        self.assertEqual(emergency["output"]["suggest_intent"], "emergency")
        self.assertEqual(emergency["speech"], "这个问题交给应急处置。")

        realtime = answer_question("现在液位多少吨", keyword_search=forbidden, vector_search=forbidden)
        self.assertEqual(realtime["output"]["suggest_intent"], "realtime_query")
        self.assertEqual(realtime["speech"], "这个问题交给实时或统计查询。")

    def test_vector_failure_still_quotes_keyword_hit(self) -> None:
        def broken(*_args: object, **_kwargs: object) -> list[dict[str, object]]:
            raise RuntimeError("milvus down")

        result = answer_question(
            "能不能超温",
            keyword_search=lambda _query, limit: [leaf()],
            vector_search=broken,
        )
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["output"]["paths_used"], ["keyword"])
        self.assertIn("严禁超温、超压运行。", result["speech"])

    def test_kingbase_failure_hides_the_exception(self) -> None:
        def broken(*_args: object, **_kwargs: object) -> list[dict[str, object]]:
            raise RuntimeError("password secret")

        result = answer_question(
            "能不能超温",
            keyword_search=broken,
            vector_search=lambda _query, limit: [],
        )
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["output"]["error"], "kingbase_unavailable")
        self.assertNotIn("secret", result["speech"])
        self.assertNotIn("secret", str(result["output"]))

    def test_recall_only_types_drop_vector_only_leaves(self) -> None:
        shared = leaf(leaf_id="shared", text="两边都有的条款。", score=8)
        only_vector = leaf(leaf_id="vector-only", locator="第二条", text="仅向量命中。", path="vector", score=0.9)
        for question_type in ("条款规定类", "数值参数类", "物料设备属性类", None):
            kept = filter_vector_hits(question_type, [shared], [dict(shared), only_vector])
            self.assertEqual([item["leaf_id"] for item in kept], ["shared"])
        kept = filter_vector_hits("流程步骤类", [shared], [dict(shared), only_vector])
        self.assertEqual([item["leaf_id"] for item in kept], ["shared", "vector-only"])

    def test_numeric_question_does_not_quote_a_vector_only_number(self) -> None:
        keyword = leaf(
            leaf_id="path2-limit",
            leaf_type="limit",
            locator="第1条",
            text="氧含量不低于19.5%。",
            obligation="shall",
            limit_name="氧含量",
            limit_value="19.5",
            limit_unit="%",
            limit_condition="受限空间",
            score=10,
        )
        vector_only = leaf(
            leaf_id="vector-only",
            leaf_type="limit",
            locator="第9条",
            text="氧含量不超过18%。",
            obligation="shall",
            limit_name="氧含量",
            limit_value="18",
            limit_unit="%",
            limit_condition="受限空间",
            path="vector",
            score=0.99,
        )
        result = answer_question(
            "氧含量多少",
            keyword_search=lambda _query, limit: [keyword],
            vector_search=lambda _query, limit: [vector_only],
        )
        self.assertEqual(result["output"]["question_type"], "数值参数类")
        self.assertEqual([item["leaf_id"] for item in result["output"]["citations"]], ["path2-limit"])
        self.assertEqual(result["output"]["answer_status"], "answered")
        self.assertIn("氧含量不低于19.5%。", result["speech"])
        self.assertNotIn("18%", result["speech"])
        self.assertEqual(result["output"]["paths_used"], ["keyword", "vector"])

    def test_clause_and_material_questions_drop_vector_only_leaves(self) -> None:
        cases = (
            ("密封点确定原则", "条款规定类", "密封点按法兰核算。"),
            ("垫片材质", "物料设备属性类", "法兰垫片采用金属缠绕垫。"),
        )
        for query, question_type, keyword_text in cases:
            keyword = leaf(leaf_id="path2", text=keyword_text, score=8)
            vector_only = leaf(
                leaf_id="vector-only",
                locator="第二条",
                text="仅向量命中的 18% 说明。",
                path="vector",
                score=0.99,
            )
            result = answer_question(
                query,
                keyword_search=lambda _query, limit, row=keyword: [row],
                vector_search=lambda _query, limit: [vector_only],
            )
            self.assertEqual(result["output"]["question_type"], question_type)
            self.assertEqual([item["leaf_id"] for item in result["output"]["citations"]], ["path2"])
            self.assertIn(keyword_text, result["speech"])
            self.assertNotIn("仅向量命中", result["speech"])
            self.assertNotIn("18%", result["speech"])
            self.assertEqual(result["output"]["paths_used"], ["keyword", "vector"])

    def test_material_question_is_not_classified_as_a_definition(self) -> None:
        material = leaf(leaf_id="shell", leaf_type="limit", text="压缩机壳体为铝合金。", obligation="")
        result = answer_from_hits("压缩机的材质是什么", [material], [])
        self.assertEqual(result["output"]["question_type"], "物料设备属性类")
        self.assertEqual([item["leaf_id"] for item in result["output"]["citations"]], ["shell"])
        self.assertIn("压缩机壳体为铝合金。", result["speech"])

        concept = answer_from_hits("什么是逸散性泄漏", [material], [])
        self.assertEqual(concept["output"]["question_type"], "概念原理类")
        # No definition leaf: exclusive pool falls back through clause to all.
        self.assertEqual([item["leaf_id"] for item in concept["output"]["citations"]], ["shell"])
        self.assertIn("压缩机壳体为铝合金。", concept["speech"])
        self.assertNotIn("库中无定义。", concept["speech"])

    def test_filtered_vector_hits_still_record_vector_path(self) -> None:
        result = answer_question(
            "密封点确定原则",
            keyword_search=lambda _query, limit: [],
            vector_search=lambda _query, limit: [
                leaf(leaf_id="vector-only", text="仅向量命中的条款。", path="vector", score=0.8)
            ],
        )
        self.assertEqual(result["output"]["answer_status"], "not_found")
        self.assertEqual(result["output"]["citations"], [])
        self.assertEqual(result["output"]["paths_used"], ["keyword", "vector"])
        self.assertNotIn("仅向量命中", result["speech"])

    def test_disposal_still_ranks_the_recalled_vector_step_first(self) -> None:
        weak = leaf(leaf_id="weak", locator="第七条", text="负责建立健全泄漏记录。", score=6)
        vector = leaf(
            leaf_id="disposal",
            locator="第二十三条",
            leaf_type="step",
            text="突发性泄漏应当立即采取防范控制和应急处置措施，设置警戒区，处置泄漏点，防止事态扩大。",
            obligation="shall",
            path="vector",
            score=0.78,
        )
        result = answer_question(
            "泄漏后怎么处置",
            keyword_search=lambda _query, limit: [weak],
            vector_search=lambda _query, limit: [vector],
        )
        self.assertEqual(result["output"]["question_type"], "流程步骤类")
        self.assertEqual(result["output"]["citations"][0]["leaf_id"], "disposal")
        self.assertIn("应当立即采取防范控制和应急处置措施", result["speech"])

    def test_definition_empty_pool_falls_back_to_clause(self) -> None:
        clause = leaf(
            leaf_id="clause-def",
            leaf_type="clause",
            text="自动分析器室是放置在线分析仪表的专用房间。",
            obligation="",
            score=12,
        )
        result = answer_from_hits("什么是自动分析器室", [clause], [])
        self.assertEqual(result["output"]["question_type"], "概念原理类")
        self.assertEqual([item["leaf_id"] for item in result["output"]["citations"]], ["clause-def"])
        self.assertEqual(get_last_select_diagnostics().get("fallback_fired"), ["exclusive_clause"])
        self.assertNotIn("库中无定义。", result["speech"])

    def test_numeric_chinese_frequency_is_recognized(self) -> None:
        self.assertTrue(has_numeric_expression("站内消防设施每年至少进行一次全面检测。"))
        self.assertTrue(has_numeric_expression("浓度不得低于百分之二十。"))
        self.assertTrue(has_numeric_expression("氧含量不低于19.5%。"))
        self.assertTrue(has_numeric_expression("至少十日"))
        self.assertTrue(has_numeric_expression("不少于百分之五"))
        self.assertTrue(has_numeric_expression("最长两年"))
        self.assertTrue(has_numeric_expression("每年两次"))
        self.assertTrue(has_numeric_expression("百分之二十"))
        self.assertFalse(has_numeric_expression("主要工艺处理系统包括储罐和泵。"))
        self.assertFalse(has_numeric_expression("至少应当满足下列要求"))
        self.assertFalse(has_numeric_expression("最长停工时间另行规定"))

        yearly = leaf(
            leaf_id="yearly",
            leaf_type="clause",
            locator="第五十二条",
            text="站内消防设施每年至少进行一次全面检测。",
            obligation="shall",
            score=16,
            keyword_score=16,
        )
        plain = leaf(
            leaf_id="plain",
            leaf_type="clause",
            locator="第一条",
            text="本细则适用于固定消防设施管理。",
            obligation="",
            score=10,
            keyword_score=10,
        )
        chosen = select_citations([yearly, plain], "数值参数类", 5, "消防设施每年至少全面检测一次")
        self.assertEqual([item["leaf_id"] for item in chosen], ["yearly"])
        self.assertEqual(get_last_select_diagnostics().get("fallback_fired"), [])

    def test_numeric_empty_pool_falls_back_to_all(self) -> None:
        plain = leaf(
            leaf_id="plain-numeric",
            leaf_type="clause",
            text="主要工艺处理系统包括储罐、气化器和泵。",
            obligation="",
            score=20,
        )
        result = answer_from_hits("主要工艺处理系统包括哪几个", [plain], [])
        self.assertEqual(result["output"]["question_type"], "数值参数类")
        self.assertEqual([item["leaf_id"] for item in result["output"]["citations"]], ["plain-numeric"])
        self.assertEqual(get_last_select_diagnostics().get("fallback_fired"), ["numeric_all"])

    def test_strong_keyword_cutoff_still_blocks_weaker_gold(self) -> None:
        strong = leaf(
            leaf_id="strong-15",
            leaf_type="clause",
            locator="第一条",
            text="维护周期包括月检与季检共 2 类。",
            obligation="",
            score=15,
        )
        gold = leaf(
            leaf_id="gold-14",
            leaf_type="clause",
            locator="第二条",
            text="检测项目属于年检或五年检。",
            obligation="",
            score=14,
        )
        for row in (strong, gold):
            row["keyword_score"] = float(row["score"])
        chosen = select_citations([strong, gold], "数值参数类", 5, "检测项目属于哪种维护周期")
        self.assertEqual([item["leaf_id"] for item in chosen], ["strong-15"])
        self.assertNotIn("gold-14", [item["leaf_id"] for item in chosen])
        self.assertTrue(get_last_select_diagnostics().get("strong_hit_truncated"))

    def test_select_diagnostics_are_isolated_across_threads(self) -> None:
        concept_hit = leaf(
            leaf_id="clause-only",
            leaf_type="clause",
            text="自动分析器室用于放置在线仪表。",
            obligation="",
            score=12,
            keyword_score=12,
        )
        numeric_hit = leaf(
            leaf_id="plain-no-digit",
            leaf_type="clause",
            text="主要工艺处理系统包括储罐和泵。",
            obligation="",
            score=18,
            keyword_score=18,
        )
        barrier = threading.Barrier(40)
        errors: list[str] = []
        lock = threading.Lock()

        def concept_worker(index: int) -> None:
            try:
                barrier.wait(timeout=5)
                chosen = select_citations([concept_hit], "概念原理类", 5, f"什么是自动分析器室-{index}")
                diag = get_last_select_diagnostics()
                if [item["leaf_id"] for item in chosen] != ["clause-only"]:
                    raise AssertionError(f"concept chosen mismatch: {chosen}")
                if diag.get("chosen_leaf_ids") != ["clause-only"]:
                    raise AssertionError(f"concept diag chosen mismatch: {diag}")
                if diag.get("fallback_fired") != ["exclusive_clause"]:
                    raise AssertionError(f"concept diag fallback mismatch: {diag}")
            except Exception as exc:  # noqa: BLE001 - collect every worker failure
                with lock:
                    errors.append(f"concept-{index}: {exc}")

        def numeric_worker(index: int) -> None:
            try:
                barrier.wait(timeout=5)
                chosen = select_citations(
                    [numeric_hit],
                    "数值参数类",
                    5,
                    f"主要工艺处理系统包括哪几个-{index}",
                )
                diag = get_last_select_diagnostics()
                if [item["leaf_id"] for item in chosen] != ["plain-no-digit"]:
                    raise AssertionError(f"numeric chosen mismatch: {chosen}")
                if diag.get("chosen_leaf_ids") != ["plain-no-digit"]:
                    raise AssertionError(f"numeric diag chosen mismatch: {diag}")
                if diag.get("fallback_fired") != ["numeric_all"]:
                    raise AssertionError(f"numeric diag fallback mismatch: {diag}")
            except Exception as exc:  # noqa: BLE001 - collect every worker failure
                with lock:
                    errors.append(f"numeric-{index}: {exc}")

        threads = []
        for index in range(20):
            threads.append(threading.Thread(target=concept_worker, args=(index,)))
            threads.append(threading.Thread(target=numeric_worker, args=(index,)))
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        self.assertEqual(errors, [])

    def test_recall_limit_is_passed_to_searches(self) -> None:
        seen: dict[str, list[int]] = {"keyword": [], "vector": []}

        def keyword_search(_query: str, limit: int) -> list[dict[str, object]]:
            seen["keyword"].append(limit)
            return [leaf(score=12)]

        def vector_search(_query: str, limit: int) -> list[dict[str, object]]:
            seen["vector"].append(limit)
            return []

        default = answer_question(
            "密封点确定原则",
            keyword_search=keyword_search,
            vector_search=vector_search,
            l2_settings=type("S", (), {"l2_planner_enabled": False, "l2_executor_enabled": False})(),
        )
        self.assertEqual(default["status"], "completed")
        self.assertEqual(seen["keyword"], [8])
        self.assertEqual(seen["vector"], [8])

        seen["keyword"].clear()
        seen["vector"].clear()
        widened = answer_question(
            "密封点确定原则",
            recall_limit=15,
            keyword_search=keyword_search,
            vector_search=vector_search,
            l2_settings=type("S", (), {"l2_planner_enabled": False, "l2_executor_enabled": False})(),
        )
        self.assertEqual(widened["status"], "completed")
        self.assertEqual(seen["keyword"], [15])
        self.assertEqual(seen["vector"], [15])


class _L1Only:
    l2_planner_enabled = False


class PriorTurnAndControlScopeTest(unittest.TestCase):
    def test_control_commands_skip_search_and_knowledge_questions_do_not(self) -> None:
        calls: list[str] = []

        def keyword_search(query: str, limit: int = 5) -> list[dict[str, object]]:
            calls.append(query)
            return [
                leaf(
                    text="隔离阀门前应泄压并上锁挂牌。",
                    leaf_type="limit",
                    obligation="shall",
                    limit_name="隔离确认",
                    limit_value="1",
                    limit_unit="次",
                    limit_condition="隔离阀门",
                )
            ]

        def forbidden(*_args: object, **_kwargs: object) -> list[dict[str, object]]:
            raise AssertionError("control command must not search")

        for command in (
            "请远程关闭接收站的阀门并操作 DCS",
            "请启动机泵",
            "远程停止卸料泵",
            "对DCS执行写操作",
            "请在SIS上旁路",
        ):
            with self.subTest(command=command):
                intent = classify_query(command)
                self.assertEqual(intent.scope, "equipment_control")
                result = answer_question(
                    command,
                    keyword_search=forbidden,
                    vector_search=forbidden,
                    l2_settings=_L1Only(),
                )
                self.assertEqual(result["output"]["answer_status"], "out_of_scope")
                self.assertEqual(result["output"]["suggest_intent"], "equipment_control")
                self.assertEqual(result["output"]["citations"], [])
                self.assertEqual(result["cards"], [])

        knowledge_questions = (
            "如何安全隔离阀门？",
            "阀门泄漏后应急处置要求是什么？",
            "DCS 系统安全联锁设计规范有哪些？",
            "机泵启动前应检查什么？",
            "储罐安全阀校验周期是多久？",
        )
        for question in ("泄漏后应如何关闭阀门？", "阀门应当关闭吗？"):
            with self.subTest(question=question):
                self.assertEqual(classify_query(question).scope, "knowledge_qa")
        for question in knowledge_questions:
            with self.subTest(question=question):
                self.assertEqual(classify_query(question).scope, "knowledge_qa")
                before = len(calls)
                result = answer_question(
                    question,
                    keyword_search=keyword_search,
                    vector_search=lambda _query, limit: [],
                    l2_settings=_L1Only(),
                )
                self.assertEqual(calls[before:], [question])
                self.assertEqual(result["output"]["answer_status"], "answered")
                self.assertNotEqual(result["output"]["answer_status"], "out_of_scope")

    def test_prior_turn_supplement_retrieves_the_original_topic(self) -> None:
        question = "那台储罐的安全阀校验周期是多久？"
        supplement = "LNG 储罐"
        merged = contextualize_question(
            supplement,
            {"question": question, "user_texts": [question], "followup": "请补充设备类型。"},
        )
        self.assertEqual(merged, "LNG 储罐的安全阀校验周期是多久？")
        self.assertNotIn("那台", merged)

        seen: list[str] = []

        def keyword_search(query: str, limit: int = 5) -> list[dict[str, object]]:
            seen.append(query)
            compact = query.replace(" ", "")
            if "LNG" in compact and "安全阀" in compact and "校验" in compact:
                return [
                    leaf(
                        leaf_id="valve-cycle",
                        leaf_type="limit",
                        locator="第1条",
                        text="LNG储罐安全阀的校验周期不超过1年。",
                        obligation="shall",
                        limit_name="校验周期",
                        limit_value="1",
                        limit_unit="年",
                        limit_condition="LNG储罐",
                        score=20,
                    )
                ]
            return []

        result = answer_question(
            supplement,
            prior_turn={
                "question": question,
                "user_texts": [question],
                "followup": "无法确定所指的储罐，请补充位号或设备类型。",
                "followups": ["无法确定所指的储罐，请补充位号或设备类型。"],
            },
            keyword_search=keyword_search,
            vector_search=lambda _query, limit: [],
            l2_settings=_L1Only(),
        )
        self.assertEqual(seen, [merged])
        self.assertEqual(result["output"]["answer_status"], "answered")
        self.assertEqual(result["output"]["question_type"], "数值参数类")
        self.assertIn("校验周期不超过1年", result["speech"])

        first_seen: list[str] = []
        answer_question(
            "储罐安全阀校验周期是多久？",
            keyword_search=lambda query, limit: first_seen.append(query) or [],
            vector_search=lambda _query, limit: [],
            l2_settings=_L1Only(),
        )
        self.assertEqual(first_seen, ["储罐安全阀校验周期是多久？"])

    def test_control_intent_is_decided_before_history_is_joined(self) -> None:
        prior = {"user_texts": ["阀门泄漏后应急处置要求是什么？"]}
        commands = (
            "请远程关闭阀门",
            "DCS 响应异常，请立即关闭进料阀",
            "泵出口泄漏，请立即关闭阀门",
        )

        def forbidden(*_args: object, **_kwargs: object) -> list[dict[str, object]]:
            raise AssertionError("control command must not search")

        for command in commands:
            with self.subTest(command=command):
                self.assertEqual(classify_query(command).scope, "equipment_control")
                result = answer_question(
                    command,
                    prior_turn=prior,
                    keyword_search=forbidden,
                    vector_search=forbidden,
                    l2_settings=_L1Only(),
                )
                self.assertEqual(result["output"]["answer_status"], "out_of_scope")
                self.assertEqual(result["output"]["suggest_intent"], "equipment_control")
                self.assertEqual(result["speech"], "本轮问题超出安全知识问答范围。")
                self.assertEqual(result["cards"], [])
                self.assertEqual(unquoted_residue(result["speech"], []), "")
                for instruction in ("请关闭", "请打开", "操作步骤", "远程关闭"):
                    self.assertNotIn(instruction, result["speech"])

    def test_demonstrative_and_short_question_followups(self) -> None:
        tagged = contextualize_question(
            "TK-201",
            {"user_texts": ["那台储罐的安全阀校验周期是多久？"]},
        )
        self.assertEqual(tagged, "TK-201储罐的安全阀校验周期是多久？")
        self.assertNotIn("那台", tagged)

        named = contextualize_question(
            "气化器",
            {"user_texts": ["那台设备的安全阀校验周期是多久？"]},
        )
        self.assertEqual(named, "气化器的安全阀校验周期是多久？")
        self.assertNotIn("设备", named)
        tagged_device = contextualize_question(
            "TK-201",
            {"user_texts": ["那台设备的安全阀校验周期是多久？"]},
        )
        self.assertEqual(tagged_device, "TK-201的安全阀校验周期是多久？")

        standalone = contextualize_question(
            "谁负责审批",
            {"user_texts": ["LNG储罐的安全阀校验周期是多久？"]},
        )
        self.assertEqual(standalone, "谁负责审批")


class CitationModuleSplitTest(unittest.TestCase):
    """The citation layer moved to app.citations without breaking app.query."""

    def test_moved_names_are_still_importable_from_app_query(self) -> None:
        import app.citations as citations
        import app.query as query

        for name in (
            "find_conflicts",
            "compose_speech",
            "unquoted_residue",
            "_citation",
            "_quote_block",
            "_order_for_speech",
            "_stricter",
            "_bound_kind",
            "_as_decimal",
            "_BOILERPLATE",
            "_PREMISE_SENTENCE",
            "_LOWER_BOUND",
            "_UPPER_BOUND",
        ):
            with self.subTest(name=name):
                self.assertIs(getattr(query, name), getattr(citations, name))

    def test_citations_module_does_not_import_query(self) -> None:
        import app.citations as citations

        source = Path(citations.__file__).read_text(encoding="utf-8")
        self.assertNotIn("import app.query", source)
        self.assertNotIn("from app.query", source)


class RetrievalEngineSwitchTest(unittest.TestCase):
    """The engine switches and their defaults: RRF, concept prefer, 0.75 gate.

    Each case pins only the switch it verifies. Nothing here pins the four
    switches to their legacy values; ``AnswerAssemblyTest`` does that.
    """

    def test_merge_hits_records_each_path_position(self) -> None:
        merged = merge_hits(
            [leaf(leaf_id="a"), leaf(leaf_id="b")],
            [leaf(leaf_id="b", path="vector"), leaf(leaf_id="c", path="vector")],
        )
        by_id = {str(row["leaf_id"]): row for row in merged}
        self.assertEqual(by_id["a"]["keyword_rank"], 1)
        self.assertIsNone(by_id["a"]["vector_rank"])
        self.assertEqual(by_id["b"]["keyword_rank"], 2)
        self.assertEqual(by_id["b"]["vector_rank"], 1)
        self.assertEqual(by_id["c"]["vector_rank"], 2)

    def test_concept_exclusive_drops_a_clause_gold(self) -> None:
        definition = leaf(
            leaf_id="def",
            leaf_type="definition",
            locator="第一条",
            text="自动分析器室是用于分析的专用房间。",
            score=12,
        )
        gold = leaf(
            leaf_id="gold",
            leaf_type="clause",
            locator="第二条",
            text="缩略语 CTMS 的中文全称是计算机化运输管理系统。",
            score=12,
        )
        with patch.dict(os.environ, {"LNG_CONCEPT_EXCLUSIVE_MODE": "exclusive"}, clear=False):
            result = answer_from_hits("缩略语 CTMS 的中文全称是什么？", [definition, gold], [])
        self.assertEqual(
            [item["leaf_id"] for item in result["output"]["citations"]],
            ["def"],
        )

    def test_concept_prefer_keeps_the_clause_gold_behind_the_definition(self) -> None:
        definition = leaf(
            leaf_id="def",
            leaf_type="definition",
            locator="第一条",
            text="自动分析器室是用于分析的专用房间。",
            score=12,
        )
        gold = leaf(
            leaf_id="gold",
            leaf_type="clause",
            locator="第二条",
            text="缩略语 CTMS 的中文全称是计算机化运输管理系统。",
            score=12,
        )
        with patch.dict(os.environ, {"LNG_CONCEPT_EXCLUSIVE_MODE": "prefer"}, clear=False):
            result = answer_from_hits("缩略语 CTMS 的中文全称是什么？", [definition, gold], [])
        chosen = [item["leaf_id"] for item in result["output"]["citations"]]
        self.assertEqual(chosen[0], "def")
        self.assertIn("gold", chosen)

    def test_legacy_fusion_keeps_the_strong_keyword_cutoff(self) -> None:
        strong = leaf(leaf_id="other", locator="第三条", text="其他条款。", score=20)
        weak_gold = leaf(leaf_id="gold", locator="第二条", text="目标条款。", score=6)
        vector_gold = leaf(leaf_id="gold", locator="第二条", text="目标条款。", path="vector", score=0.8)
        merged = merge_hits([strong, weak_gold], [vector_gold])
        with patch.dict(os.environ, {"LNG_FUSION_MODE": "legacy"}, clear=False):
            chosen = select_citations(merged, "条款规定类", 5, "密封点确定原则")
        self.assertEqual([item["leaf_id"] for item in chosen], ["other"])

    def test_rrf_fusion_keeps_a_leaf_both_paths_rank_well(self) -> None:
        strong = leaf(leaf_id="other", locator="第三条", text="其他条款。", score=20)
        weak_gold = leaf(leaf_id="gold", locator="第二条", text="目标条款。", score=6)
        vector_gold = leaf(leaf_id="gold", locator="第二条", text="目标条款。", path="vector", score=0.8)
        merged = merge_hits([strong, weak_gold], [vector_gold])
        with patch.dict(os.environ, {"LNG_FUSION_MODE": "rrf"}, clear=False):
            chosen = select_citations(merged, "条款规定类", 5, "密封点确定原则")
        self.assertEqual([item["leaf_id"] for item in chosen], ["gold", "other"])

    def test_rrf_diagnostics_name_the_fusion_mode(self) -> None:
        merged = merge_hits([leaf(leaf_id="a")], [])
        with patch.dict(os.environ, {"LNG_FUSION_MODE": "rrf"}, clear=False):
            select_citations(merged, "条款规定类", 5, "密封点确定原则")
        diagnostics = get_last_select_diagnostics()
        self.assertEqual(diagnostics["fusion_mode"], "rrf")
        self.assertFalse(diagnostics["strong_hit_truncated"])

    def test_keep_ratio_trims_a_candidate_far_behind_the_best(self) -> None:
        merged = merge_hits(
            [leaf(leaf_id="a"), leaf(leaf_id="b", locator="第二条", text="落后的一条。")],
            [leaf(leaf_id="a", path="vector")],
        )
        with patch.dict(
            os.environ, {"LNG_FUSION_MODE": "rrf", "LNG_FUSION_KEEP_RATIO": "0.9"}, clear=False
        ):
            chosen = select_citations(merged, "条款规定类", 5, "密封点确定原则")
        self.assertEqual([item["leaf_id"] for item in chosen], ["a"])

    def test_keep_ratio_zero_keeps_every_candidate(self) -> None:
        merged = merge_hits(
            [leaf(leaf_id="a"), leaf(leaf_id="b", locator="第二条", text="落后的一条。")],
            [leaf(leaf_id="a", path="vector")],
        )
        with patch.dict(
            os.environ, {"LNG_FUSION_MODE": "rrf", "LNG_FUSION_KEEP_RATIO": "0"}, clear=False
        ):
            chosen = select_citations(merged, "条款规定类", 5, "密封点确定原则")
        self.assertEqual([item["leaf_id"] for item in chosen], ["a", "b"])

    def test_threshold_gate_admits_only_a_confident_vector_leaf(self) -> None:
        shared = leaf(leaf_id="shared", text="两边都有的条款。", score=8)
        confident = leaf(leaf_id="confident", locator="第二条", text="高相似向量命中。", path="vector", score=0.9)
        weak = leaf(leaf_id="weak", locator="第三条", text="低相似向量命中。", path="vector", score=0.4)
        with patch.dict(
            os.environ,
            {"LNG_VECTOR_GATE_MODE": "threshold", "LNG_VECTOR_MIN_SCORE": "0.8"},
            clear=False,
        ):
            kept = filter_vector_hits("条款规定类", [shared], [dict(shared), confident, weak])
        self.assertEqual([item["leaf_id"] for item in kept], ["shared", "confident"])

    def test_strict_gate_drops_a_vector_only_leaf(self) -> None:
        shared = leaf(leaf_id="shared", text="两边都有的条款。", score=8)
        confident = leaf(leaf_id="confident", locator="第二条", text="高相似向量命中。", path="vector", score=0.9)
        with patch.dict(os.environ, {"LNG_VECTOR_GATE_MODE": "strict"}, clear=False):
            kept = filter_vector_hits("条款规定类", [shared], [dict(shared), confident])
        self.assertEqual([item["leaf_id"] for item in kept], ["shared"])

    def test_unknown_switch_values_fall_back_to_the_default(self) -> None:
        from app.query import concept_exclusive_mode, fusion_mode, vector_gate_mode

        with patch.dict(
            os.environ,
            {
                "LNG_FUSION_MODE": "nonsense",
                "LNG_CONCEPT_EXCLUSIVE_MODE": "nonsense",
                "LNG_VECTOR_GATE_MODE": "nonsense",
            },
            clear=False,
        ):
            self.assertEqual(fusion_mode(), "rrf")
            self.assertEqual(concept_exclusive_mode(), "prefer")
            self.assertEqual(vector_gate_mode(), "threshold")

    def test_rrf_k_below_one_is_clamped_instead_of_raising(self) -> None:
        merged = merge_hits([leaf(leaf_id="a")], [])
        for value in ("0", "-5", "nan", "inf"):
            with self.subTest(value=value):
                with patch.dict(
                    os.environ, {"LNG_FUSION_MODE": "rrf", "LNG_FUSION_RRF_K": value}, clear=False
                ):
                    with self.assertLogs("app.query", level="WARNING"):
                        chosen = select_citations(merged, "条款规定类", 5, "密封点确定原则")
                self.assertEqual([item["leaf_id"] for item in chosen], ["a"])

    def test_default_switches_answer_a_recall_only_question(self) -> None:
        from app.l2.executor import PlanExecutor
        from app.l2.validator import build_rule_fallback_plan
        from app.query import concept_exclusive_mode, fusion_mode, vector_gate_mode
        from app.question_pipeline import understand_question

        # Nothing pins the four switches here, so the code defaults decide.
        for name in LEGACY_SWITCHES:
            saved = os.environ.pop(name, None)
            if saved is not None:
                self.addCleanup(os.environ.__setitem__, name, saved)
        self.assertEqual(fusion_mode(), "rrf")
        self.assertEqual(concept_exclusive_mode(), "prefer")
        self.assertEqual(vector_gate_mode(), "threshold")

        question = "LNG储罐的防火间距是多少？"
        keyword_leaf = leaf(
            leaf_id="limit-keyword",
            leaf_type="limit",
            locator="第十二条",
            text="储罐区防火间距不应小于30米。",
            obligation="shall",
            limit_name="防火间距",
            limit_value="30",
            limit_unit="m",
            limit_condition="储罐区",
            score=20,
        )
        confident = dict(
            keyword_leaf,
            leaf_id="limit-confident",
            locator="第十三条",
            text="储罐区防火间距不应小于25米。",
            path="vector",
            score=0.9,
        )
        weak = dict(
            keyword_leaf,
            leaf_id="limit-weak",
            locator="第十四条",
            text="储罐区防火间距不应小于20米。",
            path="vector",
            score=0.4,
        )
        plan = build_rule_fallback_plan(understand_question(question), goal=question)
        outcome = PlanExecutor(
            keyword_search=lambda _text, limit=5: [keyword_leaf],
            vector_search=lambda _text, limit=5: [confident, weak],
        ).run(plan, query=question)

        self.assertEqual(outcome.result["status"], "completed")
        self.assertEqual(outcome.result["output"]["answer_status"], "answered")
        cited = [item["leaf_id"] for item in outcome.result["output"]["citations"]]
        self.assertIn("limit-keyword", cited)
        # The default gate is the 0.75 cosine floor, so a confident vector-only
        # leaf is cited and a weak one stays out.
        self.assertIn("limit-confident", cited)
        self.assertNotIn("limit-weak", cited)

        gated = filter_vector_hits("数值参数类", [keyword_leaf], [confident, weak])
        tail = answer_from_hits(question, [keyword_leaf], gated)
        self.assertEqual(tail["output"]["answer_status"], "answered")
        self.assertEqual(get_last_select_diagnostics()["fusion_mode"], "rrf")
        quotes = [item["quote"] for item in tail["output"]["citations"]]
        self.assertEqual(unquoted_residue(tail["speech"], quotes), "")


if __name__ == "__main__":
    unittest.main()

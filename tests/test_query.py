"""Checks that answers quote Kingbase text and leave numbers unchanged."""

from __future__ import annotations

import threading
import unittest

from app.query import (
    answer_from_hits,
    answer_question,
    filter_vector_hits,
    get_last_select_diagnostics,
    has_numeric_expression,
    select_citations,
    unquoted_residue,
)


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


if __name__ == "__main__":
    unittest.main()

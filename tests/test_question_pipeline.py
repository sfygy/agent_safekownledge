"""The six reading steps keep special semantics out of the ten question types."""

from __future__ import annotations

import unittest

from app.ontology import EmptyOntologyClient
from app.query import (
    _VECTOR_RECALL_ONLY,
    answer_from_hits,
    answer_question,
    get_last_select_diagnostics,
    has_numeric_expression,
    preflight_query,
)
from app.question_pipeline import (
    _PATH3_MODE,
    cards_for_mention,
    decide_paths,
    path1_should_run,
    split_demands,
    understand_question,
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
        "score": 20,
    }
    row.update(overrides)
    return row


class RecordingClient(EmptyOntologyClient):
    def __init__(self) -> None:
        self.calls: list[str] = []

    def align_entity(self, mention: str) -> dict[str, object]:
        self.calls.append("align")
        return {"mention": mention, "matches": [], "candidates": []}


class ReadingStepsTest(unittest.TestCase):
    def test_compound_demands_keep_separate_types(self) -> None:
        plan = understand_question("密封点台账要记什么、什么时候更新、谁负责建？")
        self.assertEqual(plan.route, "knowledge")
        self.assertEqual(
            [item.question_type for item in plan.demands],
            ["条款规定类", "条款规定类", "职责归属类"],
        )
        self.assertIsNone(preflight_query("密封点台账要记什么、什么时候更新、谁负责建？").question_type)

    def test_negation_and_false_premise_do_not_become_types(self) -> None:
        negative = understand_question("什么情况下不能动火？")
        self.assertEqual(negative.demands[0].question_type, "条款规定类")
        self.assertEqual(negative.demands[0].negation_topic, "动火")
        premise = understand_question("密封点台账是不是每年更新一次？")
        self.assertEqual(premise.demands[0].question_type, "条款规定类")
        self.assertEqual(premise.demands[0].premise_tokens, ("每年", "一次"))
        self.assertEqual(understand_question("能不能超温？").demands[0].question_type, "是否判定类")
        self.assertEqual(understand_question("能不能超温？").demands[0].negation_topic, "")

    def test_object_ids_resolve_anaphora_without_changing_the_type(self) -> None:
        vague = understand_question("那台泵检修要注意什么？")
        self.assertEqual(vague.route, "clarify")
        self.assertEqual(vague.context_relation, "unresolved_anaphora")
        named = understand_question("那台泵检修要注意什么？", ["pump-01"])
        self.assertEqual(named.route, "knowledge")
        self.assertEqual(named.context_relation, "object_ids_resolve_anaphora")
        self.assertEqual(named.demands[0].question_type, vague.demands[0].question_type)

    def test_path_table(self) -> None:
        for kind, mode in _PATH3_MODE.items():
            decision = decide_paths("占位问题", kind)
            self.assertTrue(decision.path2)
            self.assertTrue(decision.path3)
            self.assertEqual(decision.path3_mode, mode)
            if mode == "recall_only":
                self.assertIn(kind, _VECTOR_RECALL_ONLY)
            else:
                self.assertNotIn(kind, _VECTOR_RECALL_ONLY)
        self.assertFalse(path1_should_run("什么是逸散性泄漏", "概念原理类", aligned=True))
        self.assertFalse(path1_should_run("两种泄漏有什么区别", "比较差异类"))
        self.assertTrue(path1_should_run("谁负责建台账", "职责归属类"))
        self.assertFalse(path1_should_run("氧含量多少", "数值参数类"))
        self.assertTrue(path1_should_run("3号罐氧含量多少", "数值参数类"))
        self.assertFalse(path1_should_run("能不能超温", "是否判定类"))
        self.assertTrue(path1_should_run("雷雨天气能不能作业", "是否判定类"))
        self.assertFalse(path1_should_run("垫片材质", "物料设备属性类"))
        self.assertTrue(path1_should_run("TK-02的材质", "物料设备属性类"))
        self.assertTrue(path1_should_run("泄漏后怎么处置", "流程步骤类"))
        self.assertFalse(path1_should_run("密封点确定原则", "条款规定类"))
        self.assertTrue(path1_should_run("动火要注意什么", "条款规定类"))
        self.assertTrue(path1_should_run("垫片材质", "物料设备属性类", object_ids=["eq-1"]))

    def test_yes_no_question_can_cite_a_shall_leaf(self) -> None:
        shall = leaf(leaf_id="yes", text="超温时应当报告。", obligation="shall", score=30)
        shall_not = leaf(text="严禁超温、超压运行。", obligation="shall_not", score=10)
        result = answer_from_hits("能不能超温", [shall, shall_not], [])
        self.assertIn("yes", [item["leaf_id"] for item in result["output"]["citations"]])

    def test_chinese_numeric_expression_keeps_yearly_leaf(self) -> None:
        self.assertTrue(has_numeric_expression("站内消防设施每年至少进行一次全面检测。"))
        self.assertFalse(has_numeric_expression("至少应当满足下列要求"))
        self.assertFalse(has_numeric_expression("最长停工时间另行规定"))
        yearly = leaf(
            leaf_id="yearly",
            text="站内消防设施每年至少进行一次全面检测。",
            obligation="shall",
            score=16,
        )
        plain = leaf(
            leaf_id="plain",
            locator="第一条",
            text="本细则适用于固定消防设施管理。",
            obligation="",
            score=10,
        )
        result = answer_from_hits("消防设施检测周期是多少", [yearly, plain], [])
        self.assertEqual(result["output"]["question_type"], "数值参数类")
        self.assertEqual([item["leaf_id"] for item in result["output"]["citations"]], ["yearly"])
        self.assertEqual(get_last_select_diagnostics().get("fallback_fired"), [])

    def test_negation_keeps_only_the_same_prohibition(self) -> None:
        shall = leaf(leaf_id="shall", text="动火作业应当办理许可。", obligation="shall", score=40)
        other = leaf(leaf_id="other", text="不得吸烟。", obligation="shall_not", score=30)
        title_only = leaf(leaf_id="title", text="不得离人。", title_name="动火", obligation="shall_not", score=25)
        matched = leaf(leaf_id="matched", text="动火期间不得离人。", obligation="shall_not", score=10)
        result = answer_from_hits("什么情况下不能动火？", [shall, other, title_only, matched], [])
        self.assertEqual([item["leaf_id"] for item in result["output"]["citations"]], ["matched"])
        self.assertNotIn("应当办理许可", result["speech"])

        missed = answer_from_hits("什么情况下不能动火？", [shall], [])
        # No shall_not leaf: negation falls back to topic mention, never the
        # "库中没有该事项的禁止或豁免条款" boilerplate.
        self.assertEqual([item["leaf_id"] for item in missed["output"]["citations"]], ["shall"])
        self.assertIn("动火作业应当办理许可。", missed["speech"])
        self.assertNotIn("库中没有该事项的禁止或豁免条款。", missed["speech"])

    def test_condition_drops_a_different_limit(self) -> None:
        outdoor = leaf(
            leaf_id="outdoor",
            leaf_type="limit",
            text="露天场所氧含量不低于19.5%。",
            obligation="shall",
            limit_name="氧含量",
            limit_value="19.5",
            limit_unit="%",
            limit_condition="露天",
            score=10,
        )
        confined = leaf(
            leaf_id="confined",
            leaf_type="limit",
            locator="第二条",
            text="受限空间氧含量不低于18%。",
            obligation="shall",
            limit_name="氧含量",
            limit_value="18",
            limit_unit="%",
            limit_condition="受限空间",
            score=40,
        )
        result = answer_from_hits("露天场所氧含量多少", [confined, outdoor], [])
        self.assertEqual([item["leaf_id"] for item in result["output"]["citations"]], ["outdoor"])
        self.assertNotIn("18%", result["speech"])

    def test_premise_correction_uses_the_quote_not_the_locator(self) -> None:
        calls = {"n": 0}

        def conclude(_messages: list[dict[str, str]]) -> str:
            calls["n"] += 1
            return "按原文办理。"

        result = answer_question(
            "密封点台账是不是每年更新一次？",
            keyword_search=lambda _query, limit: [
                leaf(locator="每年一次", text="密封点台账应当及时更新。", obligation="shall")
            ],
            vector_search=lambda _query, limit: [],
            conclude=conclude,
        )
        speech = result["speech"]
        correction = speech.find("问句里的「每年」")
        conclusion = speech.find("按原文办理。")
        quote = speech.find("应当及时更新")
        self.assertEqual(calls["n"], 1)
        self.assertTrue(correction != -1 and correction < conclusion < quote)
        self.assertIn("问句里的「一次」在现行原文中没有出处。", speech)

    def test_clarify_does_not_search_until_an_object_id_arrives(self) -> None:
        def forbidden(*_args: object, **_kwargs: object) -> list[dict[str, object]]:
            raise AssertionError("search should not run")

        waiting = answer_question("那台泵检修要注意什么？", keyword_search=forbidden, vector_search=forbidden)
        self.assertEqual(waiting["status"], "need_clarify")
        self.assertEqual(waiting["cards"][0]["id"], "equipment-type:pump")
        self.assertNotEqual(waiting["cards"][0]["id"], "pump-01")

        client = RecordingClient()
        answered = answer_question(
            "那台泵检修要注意什么？",
            object_ids=["pump-01"],
            keyword_search=lambda _query, limit: [leaf(text="泵检修前应当隔离。", obligation="shall")],
            vector_search=lambda _query, limit: [],
            ontology_client=client,
        )
        self.assertEqual(answered["status"], "completed")
        self.assertIn("align", client.calls)
        self.assertIn("泵检修前应当隔离。", answered["speech"])

    def test_compound_answer_is_ordered_and_concluded_once(self) -> None:
        calls = {"n": 0}
        seen: list[str] = []

        def conclude(_messages: list[dict[str, str]]) -> str:
            calls["n"] += 1
            return "分别按原文回答。"

        def keyword(query: str, limit: int) -> list[dict[str, object]]:
            seen.append(query)
            return [
                leaf(
                    leaf_id=f"leaf-{len(seen)}",
                    locator=f"第{len(seen)}条",
                    text=f"{query}应当执行。",
                    obligation="shall",
                    score=20,
                )
            ]

        result = answer_question(
            "密封点台账要记什么、什么时候更新、谁负责建？",
            keyword_search=keyword,
            vector_search=lambda _query, limit: [],
            conclude=conclude,
        )
        self.assertEqual(len(seen), 3)
        self.assertEqual(calls["n"], 1)
        self.assertIsNone(result["output"]["question_type"])
        self.assertEqual(
            [item["question_type"] for item in result["output"]["sub_questions"]],
            ["条款规定类", "条款规定类", "职责归属类"],
        )
        self.assertLessEqual(len(result["output"]["citations"]), 5)
        self.assertEqual(len(result["output"]["citations"]), 3)
        speech = result["speech"]
        self.assertLess(speech.find("要记什么"), speech.find("什么时候更新"))
        self.assertLess(speech.find("什么时候更新"), speech.find("谁负责建"))
        self.assertTrue(speech.startswith("分别按原文回答。"))

    def test_empty_catalog_asks_for_a_tag(self) -> None:
        cards = cards_for_mention("泵", catalog=())
        self.assertEqual(cards, [{"id": "equipment-type:unspecified", "label": "请补充位号或设备类型"}])

    def test_material_type_does_not_call_path1_until_there_is_an_instance(self) -> None:
        plain = RecordingClient()
        answer_question(
            "压缩机的材质",
            keyword_search=lambda _query, limit: [leaf(text="压缩机壳体为铝合金。", obligation="")],
            vector_search=lambda _query, limit: [],
            ontology_client=plain,
        )
        self.assertEqual(plain.calls, [])
        named = RecordingClient()
        answer_question(
            "TK-02的材质",
            keyword_search=lambda _query, limit: [leaf(text="储罐保冷材料为聚氨酯。", obligation="")],
            vector_search=lambda _query, limit: [],
            ontology_client=named,
        )
        self.assertIn("align", named.calls)

    def test_procedure_phrase_is_not_a_prohibition_question(self) -> None:
        plan = understand_question("泄漏不能及时消除怎么办？")
        self.assertEqual(plan.demands[0].negation_topic, "")
        result = answer_from_hits(
            "泄漏不能及时消除怎么办？",
            [leaf(leaf_id="risk", text="对于不能及时消除的泄漏应当进行风险评估。", obligation="shall")],
            [],
        )
        self.assertIn("应当进行风险评估", result["speech"])
        self.assertNotIn("禁止或豁免", result["speech"])

    def test_subject_is_not_pasted_onto_a_part_that_has_its_own(self) -> None:
        self.assertEqual(
            split_demands("受限空间作业有哪些危害、动火作业有哪些危害"),
            ("受限空间作业有哪些危害", "动火作业有哪些危害"),
        )
        self.assertEqual(
            split_demands("密封点台账要记什么、什么时候更新、谁负责建？"),
            ("密封点台账要记什么", "密封点台账什么时候更新", "密封点台账谁负责建"),
        )

    def test_later_demand_keeps_a_citation_when_the_first_fills_the_cap(self) -> None:
        def keyword(query: str, limit: int) -> list[dict[str, object]]:
            if "谁负责" in query:
                return [leaf(leaf_id="who", text="站长负责。", obligation="shall", score=20)]
            return [
                leaf(leaf_id=f"a{i}", locator=f"第{i}条", text=f"事项{i}应当执行。", obligation="shall", score=20)
                for i in range(5)
            ]

        result = answer_question(
            "密封点台账要记什么、谁负责建？",
            keyword_search=keyword,
            vector_search=lambda _query, limit: [],
        )
        ids = [item["leaf_id"] for item in result["output"]["citations"]]
        self.assertIn("who", ids)
        self.assertLessEqual(len(ids), 5)
        self.assertIn("站长负责", result["speech"])
        self.assertEqual(result["output"]["sub_questions"][1]["answer_status"], "answered")
        self.assertEqual(result["output"]["sub_questions"][1]["citation_leaf_ids"], ["who"])

    def test_a_demand_dropped_by_the_cap_is_not_called_a_miss(self) -> None:
        def keyword(query: str, limit: int) -> list[dict[str, object]]:
            if "谁负责" in query:
                return [leaf(leaf_id="who", text="站长负责。", obligation="shall", score=20)]
            return [leaf(leaf_id="note", text="应当记录台账。", obligation="shall", score=20)]

        result = answer_question(
            "密封点台账要记什么、谁负责建？",
            limit=1,
            keyword_search=keyword,
            vector_search=lambda _query, limit: [],
        )
        self.assertEqual([item["leaf_id"] for item in result["output"]["citations"]], ["note"])
        dropped = result["output"]["sub_questions"][1]
        self.assertEqual(dropped["answer_status"], "truncated")
        self.assertEqual(dropped["citation_leaf_ids"], [])
        self.assertNotIn("库中没有找到", result["speech"])
        self.assertNotIn("站长负责", result["speech"])

    def test_one_failed_demand_fails_the_whole_answer(self) -> None:
        def keyword(query: str, limit: int) -> list[dict[str, object]]:
            if "谁负责" in query:
                raise RuntimeError("db down")
            return [leaf(text="应当记录。", obligation="shall")]

        result = answer_question(
            "密封点台账要记什么、谁负责建？",
            keyword_search=keyword,
            vector_search=lambda _query, limit: [],
        )
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["speech"], "知识库暂时不可用。")
        self.assertNotIn("应当记录", result["speech"])

    def test_one_unresolved_demand_clarifies_before_any_search(self) -> None:
        def forbidden(*_args: object, **_kwargs: object) -> list[dict[str, object]]:
            raise AssertionError("search should not run")

        result = answer_question(
            "那台泵检修要注意什么、3号罐怎么保养",
            keyword_search=forbidden,
            vector_search=forbidden,
        )
        self.assertEqual(result["status"], "need_clarify")
        self.assertEqual(result["cards"][0]["id"], "equipment-type:pump")

    def test_latin_equipment_name_and_uncatalogued_type_ask_for_a_tag(self) -> None:
        def forbidden(*_args: object, **_kwargs: object) -> list[dict[str, object]]:
            raise AssertionError("search should not run")

        tank = answer_question("那个LNG储罐的液位限值是多少？", keyword_search=forbidden, vector_search=forbidden)
        self.assertEqual(tank["status"], "need_clarify")
        self.assertEqual(tank["cards"][0]["id"], "equipment-type:lng-tank")

        meter = answer_question("那个流量计的校验周期是多少？", keyword_search=forbidden, vector_search=forbidden)
        self.assertEqual(meter["status"], "need_clarify")
        self.assertIn("流量计", meter["speech"])
        self.assertEqual(meter["cards"][0]["id"], "equipment-type:unspecified")

    def test_standard_code_is_not_an_equipment_tag(self) -> None:
        called = {"n": 0}

        def keyword(_query: str, limit: int) -> list[dict[str, object]]:
            called["n"] += 1
            return [leaf(text="按现行条款执行。", obligation="shall")]

        client = RecordingClient()
        numbered = answer_question(
            "GB50160的间距是多少",
            keyword_search=lambda _query, limit: [leaf(text="间距按现行条款执行。", obligation="shall")],
            vector_search=lambda _query, limit: [],
            ontology_client=client,
        )
        self.assertEqual(numbered["status"], "completed")
        self.assertEqual(client.calls, [])

        coded = answer_question(
            "那个GB50160怎么执行？",
            keyword_search=keyword,
            vector_search=lambda _query, limit: [],
        )
        self.assertEqual(coded["status"], "completed")
        self.assertGreater(called["n"], 0)

    def test_ventilation_polarity_keeps_only_the_matching_limit(self) -> None:
        absent = leaf(
            leaf_id="absent",
            leaf_type="limit",
            text="1 区：不具有强制通风设施的密闭空间。",
            obligation="",
            limit_name="所在区域级别",
            limit_value="1",
            limit_unit="区",
            limit_condition="不具有强制通风设施的密闭空间。",
            score=10,
        )
        present = leaf(
            leaf_id="present",
            leaf_type="limit",
            text="2 区：具有强制通风设施的密闭空间。",
            obligation="",
            limit_name="所在区域级别",
            limit_value="2",
            limit_unit="区",
            limit_condition="具有强制通风设施的密闭空间。",
            score=40,
        )
        without = answer_from_hits("没有强制通风设施的受限空间氧含量多少", [absent, present], [])
        self.assertEqual([item["leaf_id"] for item in without["output"]["citations"]], ["absent"])
        with_air = answer_from_hits("具有强制通风设施的受限空间氧含量多少", [absent, present], [])
        self.assertEqual([item["leaf_id"] for item in with_air["output"]["citations"]], ["present"])
        phrased = answer_from_hits("不具有强制通风设施的受限空间氧含量多少", [absent, present], [])
        self.assertEqual([item["leaf_id"] for item in phrased["output"]["citations"]], ["absent"])


if __name__ == "__main__":
    unittest.main()

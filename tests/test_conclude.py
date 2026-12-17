"""The conclusion is optional and must stay inside the selected quotations."""

from __future__ import annotations

import unittest

from app.conclude import attach_conclusion, conclusion_supported
from app.query import answer_question


def _citation() -> dict[str, str]:
    return {
        "leaf_id": "leaf-1",
        "doc_name": "示例细则",
        "title_name": "第一章",
        "locator": "第二十三条",
        "quote": "突发性泄漏应当立即采取防范控制和应急处置措施。",
        "level": "集团级",
    }


def _result() -> dict[str, object]:
    quote = _citation()["quote"]
    return {
        "status": "completed",
        "speech": f"{quote}\n出处：《示例细则》第二十三条。",
        "output": {
            "answer_status": "answered",
            "citations": [_citation()],
            "conflicts": [],
        },
        "cards": [],
    }


class ConclusionTest(unittest.TestCase):
    def test_supported_conclusion_leads_the_speech(self) -> None:
        def complete(_messages: list[dict[str, str]]) -> str:
            return "突发性泄漏应当立即采取防范控制和应急处置措施。"

        result = attach_conclusion(_result(), "泄漏后怎么处置", complete)
        self.assertTrue(result["speech"].startswith("突发性泄漏应当立即采取防范控制和应急处置措施。"))
        self.assertIn("出处：《示例细则》第二十三条。", result["speech"])
        self.assertEqual(
            result["output"]["conclusion"],
            "突发性泄漏应当立即采取防范控制和应急处置措施。",
        )

    def test_new_number_or_obligation_is_dropped(self) -> None:
        original = _result()["speech"]

        def complete(_messages: list[dict[str, str]]) -> str:
            return "应在15分钟内严禁扩散。"

        result = attach_conclusion(_result(), "泄漏后怎么处置", complete)
        self.assertEqual(result["speech"], original)
        self.assertNotIn("conclusion", result["output"])
        self.assertFalse(conclusion_supported("应在15分钟内处置。", [_citation()]))
        self.assertFalse(conclusion_supported("突发性泄漏严禁拖延。", [_citation()]))

    def test_model_failure_keeps_the_quotation(self) -> None:
        original = _result()["speech"]

        def complete(_messages: list[dict[str, str]]) -> str:
            raise RuntimeError("api key secret")

        result = attach_conclusion(_result(), "泄漏后怎么处置", complete)
        self.assertEqual(result["speech"], original)
        self.assertNotIn("secret", result["speech"])

    def test_missing_citations_do_not_call_the_model(self) -> None:
        called = False

        def complete(_messages: list[dict[str, str]]) -> str:
            nonlocal called
            called = True
            return "不应出现"

        result = _result()
        result["output"]["answer_status"] = "not_found"
        result["output"]["citations"] = []
        result["speech"] = "库中没有找到与该问题对应的现行条款。"
        attached = attach_conclusion(result, "密封点", complete)
        self.assertFalse(called)
        self.assertEqual(attached["speech"], result["speech"])

    def test_answer_question_uses_an_injected_conclusion(self) -> None:
        leaf = {
            "leaf_id": "leaf-1",
            "doc_name": "示例细则",
            "title_name": "第一章",
            "locator": "第二十三条",
            "leaf_type": "step",
            "text": "突发性泄漏应当立即采取防范控制和应急处置措施。",
            "level": "集团级",
            "obligation": "shall",
            "limit_name": None,
            "limit_value": None,
            "limit_unit": None,
            "limit_condition": None,
            "score": 20,
        }

        def complete(_messages: list[dict[str, str]]) -> str:
            return "结论：突发性泄漏应当立即采取防范控制和应急处置措施。"

        result = answer_question(
            "泄漏后怎么处置",
            keyword_search=lambda _query, limit: [leaf],
            vector_search=lambda _query, limit: [],
            conclude=complete,
        )
        self.assertTrue(result["speech"].startswith("突发性泄漏应当立即采取防范控制和应急处置措施。"))
        self.assertIn("出处：《示例细则》第二十三条。", result["speech"])


if __name__ == "__main__":
    unittest.main()

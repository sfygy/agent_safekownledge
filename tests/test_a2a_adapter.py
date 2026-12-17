"""Worker payload mapping uses A2A 1.0 task states."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from pydantic import ValidationError

from app.a2a.adapter import (
    ChannelFileNotSupported,
    WorkerAdaptation,
    WorkerInputError,
    _accepts_l2_settings,
    adapt_worker,
    channel_answer,
    channel_to_worker,
)
from app.a2a.machine import TaskState
from app.a2a.models import ChannelInput


def _data(**step: object) -> dict[str, object]:
    step_input: dict[str, object] = {
        "mode": "answer",
        "question": "泄漏风险等级分为几级？分别叫什么？",
        "question_type": "条款规定类",
        "entities": {"work_type": [], "object_ids": []},
        "ontology_pack": {"posts": [], "equipment": [], "leaf_ids": []},
        "prior_turn": None,
    }
    step_input.update(step)
    return {
        "schema": "lng.station.worker.input/v1",
        "trace_id": "trace-001",
        "actor": {"user_id": "user-001", "role": "main_operator", "org": "prod_ops"},
        "contract": {"intent": "knowledge_qa", "constraints": ["no_control_write"]},
        "step_input": step_input,
    }


def _completed(output: dict[str, object], speech: str = "按原文回答。") -> dict[str, object]:
    return {"status": "completed", "speech": speech, "output": output, "cards": []}


class ChannelAdapterTest(unittest.TestCase):
    def setUp(self) -> None:
        self.data = {
            "schema": "lng.station.channel.input/v1",
            "session_id": "session-1",
            "task_id": "business-1",
            "user_id": "operator",
            "text": "  什么是逸散性泄漏？  ",
        }

    def test_forwards_prior_turn_and_keeps_the_current_question(self) -> None:
        seen: dict[str, object] = {}

        def answer(question: str, **kwargs: object) -> dict[str, object]:
            seen["question"] = question
            seen["prior_turn"] = kwargs.get("prior_turn")
            return _completed({"answer_status": "answered"})

        prior = {"question": "储罐安全阀校验周期是多久？", "user_texts": ["储罐安全阀校验周期是多久？"]}
        result = adapt_worker(_data(question="LNG 储罐", prior_turn=prior), answer=answer)
        self.assertEqual(result.task_outcome, TaskState.INPUT_REQUIRED)
        self.assertEqual(seen["question"], "LNG 储罐")
        self.assertEqual(seen["prior_turn"], prior)

    def test_maps_current_text_and_actor_into_existing_worker(self) -> None:
        seen = []

        def answer(question, *, ontology_pack, object_ids, l1):
            seen.append((question, ontology_pack, object_ids))
            return _completed({"answer_status": "answered"})

        channel = ChannelInput.model_validate(self.data)
        worker = channel_to_worker(channel, trace_id="local-trace")
        result = adapt_worker(worker, answer=answer)
        self.assertEqual(result.task_outcome, TaskState.INPUT_REQUIRED)
        self.assertEqual(result.trace_id, "local-trace")
        self.assertEqual(result.actor, {"user_id": "operator"})
        self.assertEqual(seen, [(self.data["text"], {"posts": [], "equipment": [], "leaf_ids": []}, [])])
        self.assertNotIn("business-1", repr(worker))
        self.assertNotIn("session-1", repr(worker))

    def test_rejects_blank_text_and_files_even_in_a_mixed_request(self) -> None:
        for text in (None, "", " \t\n"):
            missing = ChannelInput.model_validate({**self.data, "text": text})
            with self.subTest(text=text), self.assertRaises(WorkerInputError):
                channel_to_worker(missing, trace_id="local-trace")

        files = [{"url": "https://files.example/brief.pdf?signature=sample", "mediaType": "application/pdf", "filename": "brief.pdf"}]
        for text in (None, self.data["text"]):
            attachment = ChannelInput.model_validate({**self.data, "text": text, "file": files})
            with self.subTest(text=text), self.assertRaises(ChannelFileNotSupported):
                channel_to_worker(attachment, trace_id="local-trace")

    def test_conclusion_then_one_quote_per_citation(self) -> None:
        worker = {
            "speech": "简要结论。\n\n原文一。\n\n原文二。",
            "output": {
                "conclusion": "简要结论。",
                "citations": [
                    {"doc_name": "某规定_规定（2021修正）_v2021", "locator": "第三条", "quote": "原文一。"},
                    {"doc_name": "规程", "locator": "规程·5.2", "quote": "原文二。"},
                ],
            },
        }
        result = channel_answer(worker, business_task_id=None).wire()
        self.assertEqual(result["blocks"], [
            {"type": "text", "style": "body", "content": "简要结论。"},
            {"type": "quote", "content": "原文一。", "citation": "出处：《某规定》（2021修正）第三条"},
            {"type": "quote", "content": "原文二。", "citation": "出处：《规程》5.2"},
        ])

    def test_citation_adds_only_matching_chapter_and_clause_headings(self) -> None:
        cases = [
            ("第三章 管理 第二节 维护 第二十一条 阀门", "第二十一条",
             "第三章 管理 · 第二节 维护 · 第二十一条 阀门"),
            ("7 能量计量 7.4 燃料气用量", "7.5", "7 能量计量 · 第7.5条"),
            ("8 试运 8.2 作业 8.2.2 预冷", "8.2.2.4", "8 试运 · 8.2 作业 · 8.2.2 预冷 · 第8.2.2.4条"),
        ]
        for title, locator, expected in cases:
            with self.subTest(title=title):
                citation = {
                    "doc_name": "Q_GGW 123—2025示例", "title_name": title,
                    "locator": locator, "quote": "原文。",
                }
                worker = {"speech": "结论。", "output": {"conclusion": "结论。", "citations": [citation]}}
                result = channel_answer(worker, business_task_id=None).wire()
                self.assertEqual(result["blocks"][1]["citation"], "出处：《示例》（Q/GGW 123—2025）" + expected)

    def test_channel_answer_supports_null_and_non_empty_business_task_id(self) -> None:
        worker = {"speech": "按原文回答。\n出处：《细则》第1条。"}
        session_out = channel_answer(worker, business_task_id=None).wire()
        self.assertEqual(
            session_out,
            {
                "schema": "lng.station.channel.output/v1",
                "task_id": None,
                "blocks": [{"type": "text", "style": "body", "content": worker["speech"]}],
            },
        )
        business_out = channel_answer(worker, business_task_id="c8d2f1bb-2e33-4f01-8b22-77d1e3f5a303").wire()
        self.assertEqual(
            business_out,
            {
                "schema": "lng.station.channel.output/v1",
                "task_id": "c8d2f1bb-2e33-4f01-8b22-77d1e3f5a303",
                "text": worker["speech"],
                "blocks": [{"type": "text", "style": "body", "content": worker["speech"]}],
            },
        )
        with self.assertRaises(ValidationError):
            channel_answer(worker, business_task_id="   ")


class WorkerAdapterTest(unittest.TestCase):
    def test_uninspectable_answer_does_not_receive_optional_settings(self) -> None:
        class UninspectableAnswer:
            def __call__(self, _question: str, **_kwargs: object) -> dict[str, object]:
                return _completed({"answer_status": "answered"})

        with patch("app.a2a.adapter.inspect.signature", side_effect=ValueError("opaque callable")):
            self.assertFalse(_accepts_l2_settings(UninspectableAnswer()))

    def test_answered_question_keeps_citations_inside_artifact_data(self) -> None:
        seen: dict[str, object] = {}

        def answer(question: str, **kwargs: object) -> dict[str, object]:
            seen["question"] = question
            seen["ontology_pack"] = kwargs.get("ontology_pack")
            return _completed(
                {
                    "answer_status": "answered",
                    "question_type": "条款规定类",
                    "citations": [{"leaf_id": "leaf-1"}],
                    "suggest_intent": None,
                }
            )

        result = adapt_worker(_data(), answer=answer)
        self.assertEqual(seen["question"], "泄漏风险等级分为几级？分别叫什么？")
        self.assertEqual(seen["ontology_pack"]["leaf_ids"], [])
        self.assertEqual(result.task_outcome, TaskState.INPUT_REQUIRED)
        self.assertEqual(result.trace_id, "trace-001")
        self.assertEqual(result.actor["user_id"], "user-001")
        self.assertEqual(result.actor["role"], "main_operator")
        data = result.artifact_data
        self.assertEqual(data["schema"], "lng.station.worker.output/v1")
        self.assertEqual(data["status"], "completed")
        self.assertEqual(data["output"]["citations"][0]["leaf_id"], "leaf-1")
        self.assertEqual(data["speech"], "按原文回答。")
        self.assertEqual(data["options"], [])
        self.assertIsNone(data["delegate_to"])
        self.assertEqual(data["progress"], {"link": "", "milestone": "", "percent": 0})
        self.assertNotIn("task_id", data)

    def test_slice_forwards_ontology_pack(self) -> None:
        seen: dict[str, object] = {}

        def answer(question: str, **kwargs: object) -> dict[str, object]:
            seen["question"] = question
            seen["ontology_pack"] = kwargs.get("ontology_pack")
            return _completed({"answer_status": "not_found", "suggest_intent": None}, "按切片回答。")

        result = adapt_worker(
            _data(
                mode="slice",
                question="特殊工况下加密巡检要持续到什么时候？",
                question_type="数值参数类",
                ontology_pack={"posts": [{"name": "运行岗"}], "equipment": [], "leaf_ids": ["leaf-1"]},
            ),
            answer=answer,
        )
        self.assertEqual(seen["question"], "特殊工况下加密巡检要持续到什么时候？")
        self.assertEqual(seen["ontology_pack"]["leaf_ids"], ["leaf-1"])
        self.assertEqual(result.artifact_data["status"], "completed")
        self.assertEqual(result.artifact_data["output"]["answer_status"], "not_found")

    def test_out_of_scope_becomes_need_delegate(self) -> None:
        def answer(_question: str, **_kwargs: object) -> dict[str, object]:
            return _completed(
                {"answer_status": "out_of_scope", "suggest_intent": "emergency", "citations": []},
                "这个问题交给应急处置。",
            )

        result = adapt_worker(_data(question="这边漏了！"), answer=answer)
        self.assertEqual(result.task_outcome, TaskState.INPUT_REQUIRED)
        self.assertEqual(result.artifact_data["status"], "need_delegate")
        self.assertEqual(result.artifact_data["delegate_to"], "emergency")
        self.assertEqual(result.artifact_data["output"]["suggest_intent"], "emergency")

    def test_need_clarify_uses_structured_options_only(self) -> None:
        def answer(_question: str, **_kwargs: object) -> dict[str, object]:
            return {
                "status": "need_clarify",
                "speech": "请选择设备。请选择泵 A。",
                "output": {"answer_status": "not_found"},
                "cards": [
                    {"id": "pump-a", "label": "泵 A"},
                    {"id": "pump-b"},
                    {"label": "只有名称"},
                    "泵 A",
                ],
            }

        result = adapt_worker(_data(question="那台泵检修要注意什么？"), answer=answer)
        self.assertEqual(result.task_outcome, TaskState.INPUT_REQUIRED)
        self.assertEqual(result.artifact_data["status"], "need_clarify")
        self.assertEqual(result.artifact_data["options"], [{"id": "pump-a", "label": "泵 A"}])
        self.assertIsNone(result.artifact_data["delegate_to"])

    def test_store_failure_stays_a_failed_artifact(self) -> None:
        def answer(_question: str, **_kwargs: object) -> dict[str, object]:
            return {
                "status": "failed",
                "speech": "知识库暂时不可用。",
                "output": {"error": "kingbase_unavailable"},
                "cards": [],
            }

        result = adapt_worker(_data(), answer=answer)
        self.assertEqual(result.task_outcome, TaskState.FAILED)
        self.assertEqual(result.artifact_data["status"], "failed")
        self.assertEqual(result.artifact_data["output"]["error"], "kingbase_unavailable")
        self.assertIsNone(result.artifact_data["delegate_to"])

    def test_unexpected_status_and_raised_error_both_fail(self) -> None:
        def unknown(_question: str, **_kwargs: object) -> dict[str, object]:
            return {"status": "running", "speech": "还在跑", "output": {}, "cards": []}

        result = adapt_worker(_data(), answer=unknown)
        self.assertEqual(result.task_outcome, TaskState.FAILED)
        self.assertEqual(result.artifact_data["status"], "failed")
        self.assertEqual(result.artifact_data["output"], {"error": "worker_failed"})
        self.assertEqual(result.artifact_data["speech"], "这一步没有完成。")

        def broken(_question: str, **_kwargs: object) -> dict[str, object]:
            raise RuntimeError("database password leaked")

        failed = adapt_worker(_data(), answer=broken)
        self.assertEqual(failed.task_outcome, TaskState.FAILED)
        self.assertEqual(failed.artifact_data["output"]["error"], "worker_failed")
        self.assertNotIn("password", str(failed.artifact_data))

    def test_invalid_input_does_not_call_the_answer(self) -> None:
        called = False

        def answer(_question: str, **_kwargs: object) -> dict[str, object]:
            nonlocal called
            called = True
            return _completed({})

        with self.assertRaises(WorkerInputError):
            adapt_worker(_data(mode="tick"), answer=answer)
        with self.assertRaises(WorkerInputError):
            adapt_worker(_data(question=""), answer=answer)
        rejected = _data()
        rejected["card_reply"] = {"option_id": "pump-a"}
        with self.assertRaises(WorkerInputError):
            adapt_worker(rejected, answer=answer)
        self.assertFalse(called)

    def test_completed_without_object_output_fails(self) -> None:
        def missing(_question: str, **_kwargs: object) -> dict[str, object]:
            return {"status": "completed", "speech": "按原文回答。", "cards": []}

        def illegal(_question: str, **_kwargs: object) -> dict[str, object]:
            return {"status": "completed", "speech": "按原文回答。", "output": "不是对象", "cards": []}

        for answer in (missing, illegal):
            result = adapt_worker(_data(), answer=answer)
            self.assertEqual(result.task_outcome, TaskState.FAILED)
            self.assertEqual(result.artifact_data["status"], "failed")
            self.assertEqual(result.artifact_data["output"], {"error": "worker_failed"})

    def test_unstable_failure_text_is_replaced(self) -> None:
        def answer(_question: str, **_kwargs: object) -> dict[str, object]:
            return {
                "status": "failed",
                "speech": "RuntimeError: password=secret",
                "output": {"error": "RuntimeError: password=secret"},
                "cards": [],
            }

        result = adapt_worker(_data(), answer=answer)
        self.assertEqual(result.task_outcome, TaskState.FAILED)
        self.assertEqual(result.artifact_data["output"], {"error": "worker_failed"})
        self.assertEqual(result.artifact_data["speech"], "这一步没有完成。")
        self.assertNotIn("password", str(result.artifact_data))

    def test_need_clarify_without_object_output_still_waits(self) -> None:
        def answer(_question: str, **_kwargs: object) -> dict[str, object]:
            return {"status": "need_clarify", "speech": "请补充。", "cards": []}

        result = adapt_worker(_data(question="那台泵检修要注意什么？"), answer=answer)
        self.assertEqual(result.task_outcome, TaskState.INPUT_REQUIRED)
        self.assertEqual(result.artifact_data["status"], "need_clarify")
        self.assertEqual(result.artifact_data["output"], {})

    def test_non_object_input_raises_worker_input_error(self) -> None:
        for payload in (None, [], "x"):
            with self.assertRaises(WorkerInputError):
                adapt_worker(payload)  # type: ignore[arg-type]

    def test_unknown_step_field_is_ignored_and_envelope_id_is_not_required(self) -> None:
        def answer(_question: str, **_kwargs: object) -> dict[str, object]:
            return _completed({"answer_status": "answered", "suggest_intent": None})

        payload = _data(hint="不参与检索")
        payload["task_id"] = "brain-envelope-001"
        result = adapt_worker(payload, answer=answer)
        self.assertIsInstance(result, WorkerAdaptation)
        self.assertEqual(result.artifact_data["status"], "completed")
        self.assertNotIn("task_id", result.artifact_data)


if __name__ == "__main__":
    unittest.main()

"""Path 1 uses the empty ontology adapter and does not cite its text."""

from __future__ import annotations

import unittest

from app.ontology import EmptyOntologyClient, run_path1
from app.query import answer_question


def leaf(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "leaf_id": "kb-safety-2026-000000000001",
        "doc_name": "示例细则",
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
        return {
            "mention": mention,
            "matches": [{"object_id": "TK-02", "object_type": "EquipmentInstance", "name": "3号罐"}],
            "candidates": [{"object_id": "TK-02"}, {"object_id": "TK-03"}],
        }

    def traverse(self, object_id: str, relation: str, depth: int = 1) -> dict[str, object]:
        self.calls.append(f"traverse:{relation}")
        targets = [{"leaf_id": "kb-safety-2026-fromonto", "text": "不得把本体句子当引用。"}] if relation == "applies_to" else []
        return {"object_id": object_id, "relation": relation, "depth": depth, "targets": targets}

    def get_leaf_ref(self, leaf_id: str) -> dict[str, object] | None:
        self.calls.append("leaf_ref")
        if not leaf_id:
            return None
        return {"leaf_id": leaf_id, "level": "集团级", "text": "不得把本体句子当引用。"}


class EmptyOntologyTest(unittest.TestCase):
    def test_empty_adapter_returns_nothing_and_stays_local(self) -> None:
        client = EmptyOntologyClient()
        self.assertFalse(client.called_remote)
        self.assertEqual(client.align_entity("3号罐")["matches"], [])
        self.assertEqual(client.traverse("TK-02", "instance_of", depth=3)["targets"], [])
        self.assertIsNone(client.get_leaf_ref("kb-safety-2026-c6bfc482a961"))
        with self.assertRaises(ValueError):
            client.traverse("TK-02", "nominal_flow_to")
        with self.assertRaises(ValueError):
            client.traverse("TK-02", "instance_of", depth=4)

    def test_concept_question_does_not_call_the_client(self) -> None:
        client = RecordingClient()
        result = run_path1("什么是逸散性泄漏", "概念原理类", client=client)
        self.assertFalse(result["ran"])
        self.assertEqual(client.calls, [])
        self.assertEqual(result["leaf_ids"], [])
        self.assertFalse(result["called_remote"])

    def test_ontology_text_is_not_a_citation(self) -> None:
        client = RecordingClient()
        result = answer_question(
            "泄漏后怎么处置",
            keyword_search=lambda _query, limit: [leaf()],
            vector_search=lambda _query, limit: [],
            ontology_client=client,
        )
        citations = result["output"]["citations"]
        self.assertEqual([item["leaf_id"] for item in citations], ["kb-safety-2026-000000000001"])
        self.assertEqual(citations[0]["quote"], "严禁超温、超压运行。")
        self.assertNotIn("不得把本体句子当引用", result["speech"])
        self.assertEqual(result["output"]["ontology"]["leaf_ids"], ["kb-safety-2026-fromonto"])
        self.assertNotIn("text", result["output"]["ontology"])
        self.assertFalse(result["output"]["ontology"]["called_remote"])

    def test_empty_path_keeps_the_kingbase_quote(self) -> None:
        result = answer_question(
            "泄漏后怎么处置",
            keyword_search=lambda _query, limit: [leaf()],
            vector_search=lambda _query, limit: [],
        )
        ontology = result["output"]["ontology"]
        self.assertEqual(ontology["adapter"], "empty")
        self.assertTrue(ontology["ran"])
        self.assertEqual(ontology["leaf_ids"], [])
        self.assertFalse(ontology["called_remote"])
        self.assertIn("严禁超温、超压运行。", result["speech"])

    def test_emergency_does_not_consult_ontology(self) -> None:
        client = RecordingClient()
        result = answer_question("这边漏了", ontology_client=client, keyword_search=lambda *_a, **_k: [], vector_search=lambda *_a, **_k: [])
        self.assertEqual(result["output"]["answer_status"], "out_of_scope")
        self.assertEqual(client.calls, [])
        self.assertNotIn("ontology", result["output"])


if __name__ == "__main__":
    unittest.main()

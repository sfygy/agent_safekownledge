"""The internal answer graph runs one question and does not keep a checkpoint."""

from __future__ import annotations

import threading
import unittest

from app.agent_graph import build_agent_graph
from app.ontology import EmptyOntologyClient
from app.query import answer_question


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
        return {
            "mention": mention,
            "matches": [{"object_id": "TK-02", "object_type": "EquipmentInstance", "name": "3号罐"}],
            "candidates": [],
        }

    def traverse(self, object_id: str, relation: str, depth: int = 1) -> dict[str, object]:
        self.calls.append(f"traverse:{relation}")
        targets = [{"leaf_id": "onto-leaf"}] if relation == "applies_to" else []
        return {"object_id": object_id, "relation": relation, "depth": depth, "targets": targets}

    def get_leaf_ref(self, leaf_id: str) -> dict[str, object] | None:
        self.calls.append("leaf_ref")
        if not leaf_id:
            return None
        return {"leaf_id": leaf_id, "level": "集团级", "text": "不得把本体句子当引用。"}


class BoomClient(EmptyOntologyClient):
    adapter_name = "boom"

    def align_entity(self, mention: str) -> dict[str, object]:
        raise RuntimeError("ontology secret")


def _config(keyword, vector, client=None, pack=None) -> dict[str, object]:
    return {
        "configurable": {
            "keyword_search": keyword,
            "vector_search": vector,
            "ontology_client": client,
            "ontology_pack": pack,
        }
    }


def _names(events: list[dict[str, object]]) -> list[str]:
    return [name for event in events for name in event]


class AgentGraphTest(unittest.TestCase):
    def test_graph_joins_three_paths_without_checkpoint_or_interrupt(self) -> None:
        graph = build_agent_graph()
        self.assertIsNone(graph.checkpointer)
        self.assertEqual(list(graph.interrupt_before_nodes), [])
        self.assertEqual(list(graph.interrupt_after_nodes), [])
        self.assertEqual(
            set(graph.builder.nodes),
            {"classify", "out_of_scope", "need_clarify", "path_ontology", "path_keyword", "path_vector", "compose"},
        )
        self.assertIn(("__start__", "classify"), graph.builder.edges)
        self.assertIn(("out_of_scope", "__end__"), graph.builder.edges)
        self.assertIn(("need_clarify", "__end__"), graph.builder.edges)
        self.assertIn(("compose", "__end__"), graph.builder.edges)
        joins = {(frozenset(sources), target) for sources, target in graph.builder.waiting_edges}
        self.assertIn(
            (frozenset({"path_ontology", "path_keyword", "path_vector"}), "compose"),
            joins,
        )
        spec = next(iter(graph.builder.branches["classify"].values()))
        self.assertEqual(
            set(spec.ends),
            {"out_of_scope", "need_clarify", "path_ontology", "path_keyword", "path_vector"},
        )

    def test_emergency_and_realtime_do_not_start_the_three_paths(self) -> None:
        graph = build_agent_graph()

        def forbidden(*_args: object, **_kwargs: object) -> list[dict[str, object]]:
            raise AssertionError("search should not run")

        client = RecordingClient()
        config = _config(forbidden, forbidden, client)
        expected = {
            "这边漏了": "emergency",
            "现在液位多少吨": "realtime_query",
        }
        for query, suggest in expected.items():
            events = list(
                graph.stream(
                    {"query": query, "limit": 5, "recall": 8, "question_type": "数值参数类"},
                    config,
                    stream_mode="updates",
                )
            )
            self.assertEqual(_names(events), ["classify", "out_of_scope"])
            result = events[-1]["out_of_scope"]["result"]
            self.assertEqual(result["output"]["answer_status"], "out_of_scope")
            self.assertEqual(result["output"]["suggest_intent"], suggest)
            self.assertNotIn("ontology", result["output"])
        self.assertEqual(client.calls, [])

    def test_unresolved_equipment_does_not_start_the_three_paths(self) -> None:
        graph = build_agent_graph()

        def forbidden(*_args: object, **_kwargs: object) -> list[dict[str, object]]:
            raise AssertionError("search should not run")

        events = list(
            graph.stream(
                {"query": "那台泵检修要注意什么？", "limit": 5, "recall": 8},
                _config(forbidden, forbidden, RecordingClient()),
                stream_mode="updates",
            )
        )
        self.assertEqual(_names(events), ["classify", "need_clarify"])
        result = events[-1]["need_clarify"]["result"]
        self.assertEqual(result["status"], "need_clarify")
        self.assertEqual(result["output"]["citations"], [])
        self.assertEqual(result["output"]["paths_used"], [])
        self.assertNotIn("ontology", result["output"])
        self.assertNotIn("出处：", result["speech"])
        self.assertEqual(result["cards"], [{"id": "equipment-type:pump", "label": "泵"}])

    def test_knowledge_question_starts_all_three_paths_with_empty_ontology(self) -> None:
        graph = build_agent_graph()
        events = list(
            graph.stream(
                {"query": "能不能超温", "limit": 5, "recall": 8},
                _config(
                    lambda _query, limit: [leaf()],
                    lambda _query, limit: [],
                    EmptyOntologyClient(),
                ),
                stream_mode="updates",
            )
        )
        names = _names(events)
        self.assertEqual(names[0], "classify")
        self.assertEqual(set(names[1:4]), {"path_ontology", "path_keyword", "path_vector"})
        self.assertEqual(names[-1], "compose")
        self.assertNotIn("out_of_scope", names)
        result = events[-1]["compose"]["result"]
        ontology = result["output"]["ontology"]
        self.assertEqual(ontology["leaf_ids"], [])
        self.assertEqual(ontology["aligned"], [])
        self.assertEqual(
            [item["leaf_id"] for item in result["output"]["citations"]],
            ["kb-safety-2026-000000000001"],
        )
        self.assertEqual(result["output"]["paths_used"], ["keyword", "vector"])

    def test_three_paths_run_together(self) -> None:
        barrier = threading.Barrier(3, timeout=5)
        seen: list[str] = []
        lock = threading.Lock()

        def keyword_search(_query: str, limit: int) -> list[dict[str, object]]:
            with lock:
                seen.append("keyword")
            barrier.wait()
            self.assertGreaterEqual(limit, 5)
            return [leaf()]

        def vector_search(_query: str, limit: int) -> list[dict[str, object]]:
            with lock:
                seen.append("vector")
            barrier.wait()
            return []

        class Client(EmptyOntologyClient):
            def align_entity(self, mention: str) -> dict[str, object]:
                with lock:
                    seen.append("ontology")
                barrier.wait()
                return {"mention": mention, "matches": [], "candidates": []}

        result = answer_question(
            "泄漏后怎么处置",
            keyword_search=keyword_search,
            vector_search=vector_search,
            ontology_client=Client(),
        )
        self.assertEqual(sorted(seen), ["keyword", "ontology", "vector"])
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["output"]["ontology"]["leaf_ids"], [])
        self.assertEqual(result["output"]["ontology"]["aligned"], [])

    def test_path1_leaf_ids_are_not_citations(self) -> None:
        client = RecordingClient()
        result = answer_question(
            "泄漏后怎么处置",
            keyword_search=lambda _query, limit: [leaf()],
            vector_search=lambda _query, limit: [],
            ontology_client=client,
        )
        self.assertEqual(result["output"]["ontology"]["leaf_ids"], ["onto-leaf"])
        self.assertNotIn("onto-leaf", [item["leaf_id"] for item in result["output"]["citations"]])
        self.assertNotIn("不得把本体句子当引用", result["speech"])
        self.assertIn("align", client.calls)

    def test_path1_exception_leaves_an_empty_result(self) -> None:
        result = answer_question(
            "泄漏后怎么处置",
            keyword_search=lambda _query, limit: [leaf()],
            vector_search=lambda _query, limit: [],
            ontology_client=BoomClient(),
        )
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["output"]["ontology"]["aligned"], [])
        self.assertEqual(result["output"]["ontology"]["leaf_ids"], [])
        self.assertIn("严禁超温、超压运行。", result["speech"])
        self.assertNotIn("secret", result["speech"])
        self.assertNotIn("secret", str(result["output"]))

    def test_supplied_question_type_does_not_override_local_classification(self) -> None:
        graph = build_agent_graph()
        client = RecordingClient()
        final = graph.invoke(
            {
                "query": "什么是逸散性泄漏",
                "limit": 5,
                "recall": 8,
                "question_type": "数值参数类",
            },
            _config(lambda _query, limit: [], lambda _query, limit: [], client),
        )
        result = final["result"]
        self.assertEqual(result["output"]["question_type"], "概念原理类")
        self.assertFalse(result["output"]["ontology"]["ran"])
        self.assertEqual(result["output"]["ontology"]["leaf_ids"], [])
        self.assertEqual(client.calls, [])


if __name__ == "__main__":
    unittest.main()

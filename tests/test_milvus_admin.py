"""Milvus admin views return keys and vector previews, not cited sentences."""

from __future__ import annotations

import unittest

from app.milvus_admin import list_collections, sample_collection, search_collection


class FakeMilvus:
    def list_collections(self) -> list[str]:
        return ["clause_chunks"]

    def describe_collection(self, name: str) -> dict[str, object]:
        return {
            "fields": [
                {"name": "leaf_id", "type": 21, "is_primary": True, "params": {"max_length": 64}},
                {"name": "vector", "type": 101, "is_primary": False, "params": {"dim": 1024}},
            ]
        }

    def get_collection_stats(self, name: str) -> dict[str, int]:
        return {"row_count": 105}

    def query(self, **kwargs: object) -> list[dict[str, object]]:
        return [{"leaf_id": "kb-safety-2026-aaaaaaaaaaaa", "vector": [0.123456789] * 1024}]

    def search(self, **kwargs: object) -> list[list[dict[str, object]]]:
        return [[{"id": "kb-safety-2026-aaaaaaaaaaaa", "distance": 0.81, "entity": {"leaf_id": "kb-safety-2026-aaaaaaaaaaaa"}}]]


class MilvusAdminTest(unittest.TestCase):
    def test_collection_listing_names_fields(self) -> None:
        listed = list_collections(FakeMilvus())
        collection = listed["collections"][0]
        self.assertEqual(collection["name"], "clause_chunks")
        self.assertEqual(collection["row_count"], 105)
        self.assertEqual(collection["fields"][0]["type"], "VARCHAR")
        self.assertEqual(collection["fields"][1]["dimension"], 1024)

    def test_sample_keeps_a_short_vector_preview(self) -> None:
        sample = sample_collection("clause_chunks", limit=1, client=FakeMilvus())
        assert sample is not None
        row = sample["samples"][0]
        self.assertEqual(row["leaf_id"], "kb-safety-2026-aaaaaaaaaaaa")
        self.assertEqual(row["vector_dimension"], 1024)
        self.assertEqual(len(row["vector_preview"]), 8)
        self.assertNotIn("vector", row)
        self.assertNotIn("text", row)

    def test_search_returns_ids_and_scores_only(self) -> None:
        result = search_collection(
            "clause_chunks",
            "泄漏后怎么处置",
            limit=1,
            client=FakeMilvus(),
            encode=lambda texts: [[0.1] * 1024],
        )
        assert result is not None
        hit = result["hits"][0]
        self.assertEqual(set(hit), {"leaf_id", "score"})
        self.assertEqual(hit["score"], 0.81)

    def test_missing_collection_has_no_sample(self) -> None:
        self.assertIsNone(sample_collection("missing", client=FakeMilvus()))


if __name__ == "__main__":
    unittest.main()

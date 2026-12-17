"""Reviewed leaves keep their ids when imported again."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from app.ingest import plan_ingest
from app.leaf_schema import LEAF_FIELDS


def _record(leaf_id: str = "kb-safety-2026-aaaaaaaaaaaa", text: str = "严禁超温。") -> dict[str, object]:
    record: dict[str, object] = {name: [] for name in LEAF_FIELDS}
    record.update(
        {
            "leaf_id": leaf_id,
            "doc_id": "doc-1",
            "doc_name": "示例细则",
            "title_name": "第一章 总则",
            "locator": "第一条",
            "leaf_type": "clause",
            "question_types": ["条款规定类"],
            "text": text,
            "keywords": ["超温"],
            "obligation": "shall_not",
            "limit_name": None,
            "limit_value": None,
            "limit_unit": None,
            "limit_condition": None,
            "level": "集团级",
            "valid": "现行",
            "ontology_refs": [],
        }
    )
    return record


class IngestPlanTest(unittest.TestCase):
    def test_repeat_import_does_not_allocate_an_id(self) -> None:
        record = _record()
        plan = plan_ingest([record], {str(record["leaf_id"]): "通过"}, {str(record["leaf_id"]): record})
        self.assertEqual(plan.inserted, [])
        self.assertEqual(plan.updated, [])
        self.assertEqual(len(plan.unchanged), 1)
        self.assertEqual(plan.vector_records, [])

    def test_changed_sentence_keeps_the_same_leaf_id(self) -> None:
        record = _record(text="不得超温。")
        current = _record(text="严禁超温。")
        plan = plan_ingest([record], {str(record["leaf_id"]): "通过"}, {str(record["leaf_id"]): current})
        self.assertEqual(plan.updated[0]["leaf_id"], record["leaf_id"])
        self.assertEqual(plan.vector_records[0]["leaf_id"], record["leaf_id"])

    def test_unapproved_leaf_is_skipped(self) -> None:
        record = _record()
        plan = plan_ingest([record], {str(record["leaf_id"]): "待复核"}, {})
        self.assertEqual(plan.approved_count, 0)
        self.assertEqual(plan.skipped["待复核"], 1)
        self.assertEqual(plan.vector_records, [])


class IngestRouteTest(unittest.TestCase):
    def test_post_returns_the_ingest_counts(self) -> None:
        from fastapi.testclient import TestClient

        from app.main import app

        payload = {
            "status": "completed",
            "approved": 105,
            "skipped": 0,
            "inserted": 0,
            "updated": 0,
            "unchanged": 105,
            "milvus_upserted": 0,
            "generated_leaf_ids": 0,
            "leaf_count": 105,
        }
        with patch("app.ingest.ingest_reviewed", return_value=payload):
            response = TestClient(app).post("/v1/kb/ingest", json={})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["generated_leaf_ids"], 0)
        self.assertEqual(response.json()["unchanged"], 105)


if __name__ == "__main__":
    unittest.main()

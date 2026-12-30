"""Current leaves can be read back from openGauss by leaf id."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.db_schema import OPENGAUSS_SCHEMA


class LeafLookupTest(unittest.TestCase):
    @patch("app.retrieval.connect_kingbase")
    def test_current_leaf_matches_opengauss_text(self, connect) -> None:
        leaves = Path(__file__).resolve().parents[1] / "artifacts/phase2/leaves.jsonl"
        rows = map(json.loads, leaves.read_text(encoding="utf-8").splitlines())
        row = next(record for record in rows if record["locator"] == "第三条（二）")
        execute = connect.return_value.__enter__.return_value.execute
        execute.return_value.fetchone.side_effect = [row, {"available": False}]
        client = TestClient(app)
        response = client.get(f"/v1/kb/leaves/{row['leaf_id']}")
        self.assertEqual(response.status_code, 200)
        query, params = execute.call_args_list[0].args
        self.assertIn(f"FROM {OPENGAUSS_SCHEMA}.kb_leaf", query)
        self.assertIn("valid = '现行'", query)
        self.assertEqual(params, {"leaf_id": row["leaf_id"]})
        body = response.json()
        self.assertEqual(body["leaf_id"], row["leaf_id"])
        self.assertEqual(body["text"], row["text"])
        self.assertEqual(body["locator"], "第三条（二）")
        self.assertEqual(body["valid"], "现行")
        self.assertIn("逸散性泄漏", body["text"])

    @patch("app.retrieval.connect_kingbase")
    def test_missing_leaf_is_not_found(self, connect) -> None:
        connect.return_value.__enter__.return_value.execute.return_value.fetchone.return_value = None
        client = TestClient(app)
        response = client.get("/v1/kb/leaves/kb-safety-2026-000000000000")
        self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main()

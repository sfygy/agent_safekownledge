"""Current leaves can be read back from KingbaseES by leaf id."""

from __future__ import annotations

import unittest

from fastapi.testclient import TestClient

from app.main import app
from app.retrieval import connect_kingbase


class LeafLookupTest(unittest.TestCase):
    def test_current_leaf_matches_kingbase_text(self) -> None:
        with connect_kingbase() as connection:
            row = connection.execute(
                """
                SELECT leaf_id, text
                FROM kb.kb_leaf
                WHERE valid = '现行' AND locator = '第三条（二）'
                """
            ).fetchone()
        self.assertIsNotNone(row)
        client = TestClient(app)
        response = client.get(f"/v1/kb/leaves/{row['leaf_id']}")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["leaf_id"], row["leaf_id"])
        self.assertEqual(body["text"], row["text"])
        self.assertEqual(body["locator"], "第三条（二）")
        self.assertEqual(body["valid"], "现行")
        self.assertIn("逸散性泄漏", body["text"])

    def test_missing_leaf_is_not_found(self) -> None:
        client = TestClient(app)
        response = client.get("/v1/kb/leaves/kb-safety-2026-000000000000")
        self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main()

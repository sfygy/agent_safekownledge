"""The DBeaver example files do not carry a real password."""

from __future__ import annotations

import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class DBeaverExampleTest(unittest.TestCase):
    def test_connection_example_uses_a_placeholder_password(self) -> None:
        payload = json.loads((ROOT / "docs" / "dbeaver-data-sources.example.json").read_text(encoding="utf-8"))
        connection = payload["connections"]["kingbase-lng-kb-readonly"]
        configuration = connection["configuration"]
        self.assertEqual(configuration["user"], "kb_reader")
        self.assertEqual(configuration["url"], "jdbc:kingbase8://127.0.0.1:54321/lng_kb")
        self.assertEqual(configuration["password"], "<OPENGAUSS_READONLY_PASSWORD>")
        self.assertFalse(connection["save-password"])
        self.assertEqual(payload["drivers"]["kingbase8"]["class"], "com.kingbase8.Driver")

    def test_grant_and_queries_do_not_embed_a_password(self) -> None:
        grant = (ROOT / "sql" / "kb_readonly.sql").read_text(encoding="utf-8")
        queries = (ROOT / "sql" / "dbeaver_leaf_queries.sql").read_text(encoding="utf-8")
        self.assertNotIn("LOGIN PASSWORD", grant.upper())
        self.assertNotIn("PASSWORD '", grant)
        self.assertNotIn("ALL TABLES IN SCHEMA", grant)
        self.assertNotIn("ALTER DEFAULT PRIVILEGES", grant)
        self.assertNotIn("a2a_", grant)
        self.assertEqual(grant.count("GRANT SELECT ON TABLE kb."), 10)
        self.assertIn("kb.v_kb_leaf_overview", queries)
        self.assertIn("第三条（二）", queries)
        self.assertIn("kb-safety-2026-c6bfc482a961", queries)


if __name__ == "__main__":
    unittest.main()

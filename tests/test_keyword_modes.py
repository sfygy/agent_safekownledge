"""The layered modes stay beside the live string scorer and do not open Kingbase."""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from app.keyword_modes.bm25_mode import BM25_POSTING_SQL, BM25_STATS_SQL, Bm25Rank, score_bm25
from app.keyword_modes.index_store import compile_leaf, index_snapshot, sql_statements
from app.keyword_modes.index_store import SQL_PATH
from app.keyword_modes.tokenize import active_cutter_name, bigram_tokens
from scripts.build_keyword_mode_index import build
from scripts.build_keyword_mode_index import main as build_main
from app.keyword_modes.pipeline import (
    LAYER1_PREDICATE,
    LEAF_COLUMNS,
    KeywordModeIndexMissing,
    LayeredKeywordSearch,
    parse_structured,
    resolve_filter,
)
from app.keyword_modes.tokenize import bigram_tokens, content_tokens
from app.keyword_modes.zh_mode import ZH_RANK_SQL, ZhTextRank, render_tsquery, render_tsvector


def leaf_row(leaf_id: str, locator: str, text: str) -> dict[str, object]:
    row = {column: None for column in LEAF_COLUMNS}
    row.update(
        {
            "leaf_id": leaf_id,
            "doc_id": "doc",
            "doc_name": "细则",
            "title_name": "章",
            "locator": locator,
            "leaf_type": "clause",
            "text": text,
            "keywords": [],
            "obligation": "",
            "level": "集团级",
            "valid": "现行",
        }
    )
    return row


class ScriptedConnection:
    def __init__(self, results: list[object]) -> None:
        self.results = list(results)
        self.calls: list[tuple[str, object]] = []

    def execute(self, sql: str, params: object = None) -> ScriptedConnection:
        if "AS available" in sql:
            self._result = {"available": False}
            return self
        self.calls.append((sql, params))
        self._result = self.results.pop(0)
        return self

    def fetchone(self) -> object:
        return self._result

    def fetchall(self) -> object:
        return self._result

    def __enter__(self) -> ScriptedConnection:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> bool:
        return False


class ParseStructuredTest(unittest.TestCase):
    def test_clause_children_and_exact_subclause(self) -> None:
        parent = parse_structured("第九条密封点")
        self.assertEqual(parent.locator, "第九条")
        self.assertEqual(parent.locator_prefix, "第九条（%")
        child = parse_structured("第九条（二）")
        self.assertEqual(child.locator, "第九条（二）")
        self.assertIsNone(child.locator_prefix)

    def test_value_is_not_taken_from_the_clause_number(self) -> None:
        parsed = parse_structured("第19条氧含量19.5%")
        self.assertEqual(parsed.locator, "第19条")
        self.assertEqual(parsed.limit_value, "19.5")
        self.assertEqual(parsed.limit_unit, "%")

    def test_level_prefers_the_longer_name_and_reads_repeal(self) -> None:
        self.assertEqual(parse_structured("分公司级密封点").level, "分公司级")
        repealed = parse_structured("集团级已经废止的密封点")
        self.assertEqual(repealed.level, "集团级")
        self.assertEqual(repealed.valid, "废止")

    def test_explicit_filter_overrides_the_parsed_clause(self) -> None:
        chosen = resolve_filter("第九条", locator="第一条", equipment_type="法兰")
        self.assertEqual(chosen.locator, "第一条")
        self.assertEqual(chosen.equipment_type, "法兰")


class TokenAndVectorTest(unittest.TestCase):
    def test_bigram_fallback_overlaps_a_long_phrase(self) -> None:
        tokens = bigram_tokens("密封点确定原则")
        self.assertIn("密封", tokens)
        self.assertIn("原则", tokens)
        self.assertNotIn("密封点确定原则", tokens)

    def test_question_words_and_bare_numbers_are_not_index_tokens(self) -> None:
        tokens = content_tokens("怎么处置19.5", cut=lambda text: ["怎么", "处置", "19.5"])
        self.assertEqual(tokens, ["处置"])

    def test_tsvector_keeps_cover_order_and_escapes_quotes(self) -> None:
        self.assertEqual(render_tsvector([("密封", "A"), ("密封", "B")]), "'密封':1A,2B")
        self.assertEqual(render_tsvector([("a'b", "A")]), "'a\\'b':1A")
        self.assertEqual(render_tsquery(["密封点", "确定"]), "'密封点' | '确定'")

    def test_body_text_is_indexed_apart_from_the_head_fields(self) -> None:
        compiled = compile_leaf(
            {
                "leaf_id": "leaf-1",
                "title_name": "密封原则",
                "keywords": ["密封点"],
                "locator": "第九条（一）",
                "limit_name": "氧含量",
                "text": "法兰垫片",
            },
            cut=lambda text: [text],
        )
        self.assertIn("'氧含量':4B", compiled.document_head)
        self.assertNotIn("法兰垫片", compiled.document_head)
        self.assertIn("法兰垫片", compiled.document_text)
        postings = {(token, field): tf for token, field, tf in compiled.postings}
        self.assertEqual(postings[("密封原则", "head")], 3)
        self.assertEqual(postings[("氧含量", "head")], 2)
        self.assertEqual(postings[("法兰垫片", "text")], 1)
        self.assertEqual(compiled.head_tokens, 4)
        self.assertEqual(compiled.text_tokens, 1)


class Bm25ScoreTest(unittest.TestCase):
    def test_more_matching_terms_rank_first(self) -> None:
        rows = [
            {"leaf_id": "a", "token": "密封", "tf": 3, "doc_tokens": 10},
            {"leaf_id": "a", "token": "原则", "tf": 3, "doc_tokens": 10},
            {"leaf_id": "b", "token": "密封", "tf": 1, "doc_tokens": 10},
        ]
        ranked = score_bm25(rows, n=2, avgdl=10)
        self.assertEqual([leaf_id for leaf_id, _score in ranked], ["a", "b"])
        self.assertGreater(ranked[0][1], ranked[1][1])

    def test_rank_reads_the_filtered_corpus_then_slices(self) -> None:
        connection = ScriptedConnection(
            [
                {"n": 2, "avgdl": 10},
                [
                    {"leaf_id": "a", "token": "密封", "tf": 3, "doc_tokens": 10},
                    {"leaf_id": "b", "token": "密封", "tf": 1, "doc_tokens": 10},
                ],
            ]
        )
        ranked = Bm25Rank().rank(connection, ["密封"], parse_structured("密封点"), 1, False)
        self.assertEqual(ranked, [("a", ranked[0][1])])
        self.assertIn("avgdl", connection.calls[0][0])
        self.assertIn("safeqa.kb_leaf_bm25_posting", connection.calls[1][0])
        self.assertEqual(connection.calls[1][1]["include_text"], False)  # type: ignore[index]


class LayeredSearchTest(unittest.TestCase):
    def test_short_or_stopword_query_does_not_open_a_connection(self) -> None:
        def fail() -> object:
            raise AssertionError("connection opened")

        search = LayeredKeywordSearch(ZhTextRank())
        self.assertEqual(search.search("漏", connection_factory=fail), [])
        self.assertEqual(search.search("怎么", cut=lambda _text: ["怎么"], connection_factory=fail), [])

    def test_rank_order_is_kept_and_a_missing_leaf_is_dropped(self) -> None:
        class StubRank:
            name = "zh"
            table_names = ("safeqa.kb_leaf_zh_doc",)

            def rank(self, connection: object, tokens: list[str], structured: object, limit: int, include_text: bool):
                self.got = (tokens, structured, limit, include_text)
                return [("b", 0.2), ("missing", 0.8), ("a", 0.9)]

        stub = StubRank()
        connection = ScriptedConnection(
            [
                {"regclass": "safeqa.kb_leaf_zh_doc"},
                [leaf_row("b", "第二条", "正文乙"), leaf_row("a", "第一条", "正文甲")],
            ]
        )
        hits = LayeredKeywordSearch(stub).search(
            "密封点",
            limit=5,
            equipment_type="法兰",
            include_text=False,
            cut=lambda _text: ["密封", "密封"],
            connection_factory=lambda: connection,
        )
        self.assertEqual([hit["leaf_id"] for hit in hits], ["b", "a"])
        self.assertEqual(hits[0]["text"], "正文乙")
        self.assertEqual(hits[0]["path"], "keyword_zh")
        self.assertEqual(hits[0]["mode"], "zh")
        self.assertEqual(hits[1]["score"], 0.9)
        self.assertEqual(stub.got[0], ["密封"])
        self.assertFalse(stub.got[3])
        self.assertEqual(stub.got[2], 5)
        self.assertEqual(stub.got[1].equipment_type, "法兰")  # type: ignore[attr-defined]

    def test_value_only_question_uses_the_structured_filter(self) -> None:
        class StubRank:
            name = "bm25"
            table_names = ("safeqa.kb_leaf_bm25_posting", "safeqa.kb_leaf_bm25_stat")

            def rank(self, *_args: object, **_kwargs: object) -> list[tuple[str, float]]:
                raise AssertionError("rank ran")

        connection = ScriptedConnection(
            [
                [{"leaf_id": "limit-1", "score": 1}],
                [leaf_row("limit-1", "第十二条", "氧含量应大于等于 19.5%。")],
            ]
        )
        hits = LayeredKeywordSearch(StubRank()).search(
            "19.5%",
            cut=lambda _text: [],
            connection_factory=lambda: connection,
        )
        self.assertEqual(hits[0]["leaf_id"], "limit-1")
        self.assertEqual(hits[0]["mode"], "bm25")
        sql, params = connection.calls[0]
        self.assertIn("safeqa.kb_leaf", sql)
        self.assertNotIn("ts_rank_cd", sql)
        self.assertEqual(params["limit_value"], "19.5")  # type: ignore[index]
        self.assertEqual(params["limit_unit"], "%")  # type: ignore[index]

    def test_missing_side_index_names_the_build_script(self) -> None:
        connection = ScriptedConnection([{"regclass": None}])
        with self.assertRaises(KeywordModeIndexMissing) as raised:
            LayeredKeywordSearch(ZhTextRank()).search(
                "密封点",
                cut=lambda _text: ["密封"],
                connection_factory=lambda: connection,
            )
        self.assertIn("scripts/build_keyword_mode_index.py", str(raised.exception))

    def test_zh_rank_sends_a_cover_density_query(self) -> None:
        connection = ScriptedConnection([[{"leaf_id": "a", "score": 0.25}]])
        ranked = ZhTextRank().rank(connection, ["密封点", "确定"], parse_structured("密封"), 3, True)
        self.assertEqual(ranked, [("a", 0.25)])
        self.assertIn("ts_rank_cd", connection.calls[0][0])
        self.assertEqual(connection.calls[0][1]["tsquery"], "'密封点' | '确定'")  # type: ignore[index]


class ModeSqlTest(unittest.TestCase):
    def test_layer1_covers_the_structured_fields(self) -> None:
        for name in ("locator", "limit_value", "limit_unit", "equipment_type", "post", "work_type", "level", "valid"):
            self.assertIn(name, LAYER1_PREDICATE)
        self.assertIn("ts_rank_cd", ZH_RANK_SQL)
        self.assertIn(LAYER1_PREDICATE, ZH_RANK_SQL)
        self.assertIn(LAYER1_PREDICATE, BM25_STATS_SQL)
        self.assertIn(LAYER1_PREDICATE, BM25_POSTING_SQL)

    def test_side_index_does_not_reference_the_live_leaf_table(self) -> None:
        statements = sql_statements(SQL_PATH.read_text(encoding="utf-8"))
        joined = "\n".join(statements).upper()
        self.assertIn("KB.KB_LEAF_ZH_DOC", joined)
        self.assertIn("KB.KB_LEAF_BM25_POSTING", joined)
        self.assertNotIn("REFERENCES", joined)
        self.assertNotIn("FOREIGN KEY", joined)


class _FakeResult:
    def __init__(self, rows: list[dict[str, object]]) -> None:
        self._rows = rows

    def fetchone(self) -> object:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[dict[str, object]]:
        return list(self._rows)


class _FakeCursor:
    def __init__(self, connection: "BuildIndexConnection") -> None:
        self.connection = connection

    def __enter__(self) -> "_FakeCursor":
        return self

    def __exit__(self, *_exc: object) -> bool:
        return False

    def executemany(self, sql: str, rows: list[dict[str, object]]) -> None:
        self.connection.statements.append((sql, rows))
        self.connection.batches.append((sql, len(rows)))
        self.connection.indexed.update(str(row["leaf_id"]) for row in rows)


class BuildIndexConnection:
    """A write connection that answers only what the index build asks."""

    def __init__(self, leaves: list[dict[str, object]], *, database: str = "lng_kb_eval") -> None:
        self.leaves = leaves
        self.database = database
        self.statements: list[tuple[str, object]] = []
        self.batches: list[tuple[str, int]] = []
        self.tables: set[str] = set()
        self.indexed: set[str] = set()
        self.committed = 0
        self.closed = False

    @property
    def current(self) -> list[dict[str, object]]:
        return [row for row in self.leaves if row.get("valid") == "现行"]

    def execute(self, sql: str, params: object = None) -> _FakeResult:
        self.statements.append((sql, params))
        text = " ".join(sql.split())
        if text.startswith("DELETE"):
            self.indexed.clear()
            return _FakeResult([])
        if text.startswith(("CREATE TABLE", "CREATE INDEX", "CREATE SCHEMA")):
            for name in ("safeqa.kb_leaf_zh_doc", "safeqa.kb_leaf_bm25_stat", "safeqa.kb_leaf_bm25_posting"):
                if name.split(".")[-1] in text:
                    self.tables.add(name)
            return _FakeResult([])
        if "current_database()" in text:
            return _FakeResult([{"db": self.database}])
        if text.startswith("SELECT to_regclass"):
            name = str(params["name"])  # type: ignore[index]
            return _FakeResult([{"regclass": name if name in self.tables else None}])
        if "GROUP BY leaf_type" in text:
            counts: dict[str, int] = {}
            for row in self.leaves:
                kind = str(row["leaf_type"])
                counts[kind] = counts.get(kind, 0) + 1
            return _FakeResult([{"leaf_type": key, "n": value} for key, value in sorted(counts.items())])
        if "pg_constraint" in text:
            return _FakeResult([{"conname": "uq_kb_leaf_doc_id_locator"}])
        if "count(DISTINCT leaf_id)" in text:
            return _FakeResult([{"n": len(self.indexed)}])
        if "count(*) AS n FROM safeqa.kb_leaf_" in text:
            return _FakeResult([{"n": len(self.indexed)}])
        if "count(*) AS n FROM safeqa.kb_leaf" in text:
            rows = self.current if "valid = '现行'" in text else self.leaves
            return _FakeResult([{"n": len(rows)}])
        if "FROM safeqa.kb_leaf" in text:
            rows = self.current if "valid = '现行'" in text else self.leaves
            return _FakeResult(list(rows))
        return _FakeResult([])

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self)

    def commit(self) -> None:
        self.committed += 1

    def close(self) -> None:
        self.closed = True


BUILD_LEAVES = [
    {
        "leaf_id": "leaf-1",
        "title_name": "密封原则",
        "locator": "第九条（一）",
        "keywords": ["密封点"],
        "limit_name": "氧含量",
        "leaf_type": "clause",
        "text": "单独一对法兰为一个密封点。",
        "valid": "现行",
    },
    {
        "leaf_id": "leaf-2",
        "title_name": "术语",
        "locator": "第一条",
        "keywords": [],
        "limit_name": None,
        "leaf_type": "definition",
        "text": "逸散性泄漏指气体泄漏。",
        "valid": "现行",
    },
]


class BuildScriptTest(unittest.TestCase):
    def test_production_database_is_refused_without_the_switch(self) -> None:
        with patch.dict(os.environ, {"OPENGAUSS_PASSWORD": "x", "OPENGAUSS_DB": "lng_kb"}, clear=False):
            with self.assertRaises(SystemExit):
                build_main([])

    def test_allow_baseline_needs_the_database_named_explicitly(self) -> None:
        with patch.dict(os.environ, {"OPENGAUSS_PASSWORD": "x"}, clear=False):
            os.environ.pop("OPENGAUSS_DB", None)
            with self.assertRaises(SystemExit):
                build_main(["--allow-baseline"])

    def test_missing_password_stops_before_any_connection(self) -> None:
        with patch.dict(os.environ, {"OPENGAUSS_DB": "lng_kb_eval"}, clear=False):
            os.environ.pop("OPENGAUSS_PASSWORD", None)
            with self.assertRaises(SystemExit):
                build_main([])

    def test_build_opens_a_write_connection_and_commits(self) -> None:
        connection = BuildIndexConnection(BUILD_LEAVES)
        with patch.dict(
            os.environ, {"OPENGAUSS_PASSWORD": "x", "OPENGAUSS_DB": "lng_kb_eval"}, clear=False
        ):
            with patch(
                "scripts.build_keyword_mode_index.connect_kingbase", return_value=connection
            ) as opened:
                payload = build()
        self.assertIs(opened.call_args.kwargs["readonly"], False)
        self.assertEqual(connection.committed, 1)
        self.assertTrue(connection.closed)
        self.assertEqual(payload["database"], "lng_kb_eval")
        self.assertEqual(payload["guard_database"], "lng_kb_eval")
        self.assertTrue(payload["kb_leaf_unchanged"])
        self.assertTrue(payload["index_matches_current_leaves"])

    def test_rebuild_is_idempotent_and_never_writes_the_leaf_table(self) -> None:
        connection = BuildIndexConnection(BUILD_LEAVES)
        with patch.dict(
            os.environ, {"OPENGAUSS_PASSWORD": "x", "OPENGAUSS_DB": "lng_kb_eval"}, clear=False
        ):
            first = build(connection=connection)
            second = build(connection=connection)
        self.assertEqual(first["index_after"], second["index_after"])
        self.assertEqual(first["kb_leaf_after"], second["kb_leaf_after"])
        deletes = [sql for sql, _params in connection.statements if sql.strip().startswith("DELETE")]
        self.assertEqual(len(deletes), 6)
        for sql, _params in connection.statements:
            text = " ".join(sql.split()).upper()
            if text.startswith(("DELETE", "INSERT", "UPDATE", "TRUNCATE")):
                self.assertNotIn("SAFEQA.KB_LEAF ", text)
                self.assertFalse(text.startswith("TRUNCATE"))

    def test_index_snapshot_counts_a_missing_table_as_zero(self) -> None:
        connection = BuildIndexConnection(BUILD_LEAVES)
        self.assertEqual(
            index_snapshot(connection),
            {
                "kb_leaf_zh_doc": 0,
                "kb_leaf_bm25_stat": 0,
                "kb_leaf_bm25_posting": 0,
                "kb_leaf_bm25_posting_leaves": 0,
            },
        )

    def test_repealed_leaves_are_not_indexed_and_still_reconcile(self) -> None:
        repealed = dict(BUILD_LEAVES[0], leaf_id="leaf-repealed", valid="废止")
        connection = BuildIndexConnection([*BUILD_LEAVES, repealed])
        with patch.dict(
            os.environ, {"OPENGAUSS_PASSWORD": "x", "OPENGAUSS_DB": "lng_kb_eval"}, clear=False
        ):
            payload = build(connection=connection)
        self.assertEqual(payload["kb_leaf_after"]["kb_leaf_total"], 3)
        self.assertEqual(payload["kb_leaf_after"]["kb_leaf_current"], 2)
        self.assertEqual(payload["index_after"]["kb_leaf_zh_doc"], 2)
        self.assertEqual(payload["index_after"]["kb_leaf_bm25_stat"], 2)
        self.assertTrue(payload["kb_leaf_unchanged"])
        self.assertTrue(payload["index_matches_current_leaves"])
        build_sql = next(
            sql
            for sql, _params in connection.statements
            if "SELECT leaf_id, title_name" in " ".join(sql.split())
        )
        self.assertIn("valid = '现行'", build_sql)
        written = {
            str(row["leaf_id"])
            for _sql, rows in connection.statements
            if isinstance(rows, list)
            for row in rows
        }
        self.assertEqual(written, {"leaf-1", "leaf-2"})

    def test_forced_bigram_is_reported(self) -> None:
        connection = BuildIndexConnection(BUILD_LEAVES)
        with patch.dict(
            os.environ, {"OPENGAUSS_PASSWORD": "x", "OPENGAUSS_DB": "lng_kb_eval"}, clear=False
        ):
            payload = build(connection=connection, cut=bigram_tokens)
        self.assertEqual(payload["cutter"], "bigram")

    def test_active_cutter_name_follows_the_resolved_segmenter(self) -> None:
        with patch("app.keyword_modes.tokenize._cutter", bigram_tokens):
            self.assertEqual(active_cutter_name(), "bigram")


if __name__ == "__main__":
    unittest.main()

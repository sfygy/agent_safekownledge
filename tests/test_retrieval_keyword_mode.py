"""Path 2 engine switch: legacy string scorer, Chinese index, or BM25."""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

import psycopg

from app import retrieval
from app.keyword_modes.pipeline import KeywordModeIndexMissing
from app.retrieval import LEAF_COLUMNS, keyword_mode, keyword_structured, search_keywords


class _Result:
    def __init__(self, rows: list[dict[str, object]]) -> None:
        self._rows = rows

    def fetchall(self) -> list[dict[str, object]]:
        return list(self._rows)

    def fetchone(self) -> object:
        return self._rows[0] if self._rows else None


class _LegacyConnection:
    def __init__(self, rows: list[dict[str, object]]) -> None:
        self.rows = rows
        self.calls: list[tuple[str, object]] = []

    def execute(self, sql: str, params: object = None) -> _Result:
        if "AS available" in sql:
            return _Result([{"available": False}])
        self.calls.append((sql, params))
        return _Result(self.rows)

    def __enter__(self) -> "_LegacyConnection":
        return self

    def __exit__(self, *_exc: object) -> bool:
        return False


class _SideIndexConnection:
    """Answers the side-index coverage probe and, when asked, the legacy scorer.

    ``uncovered`` is the row the probe finds, so ``None`` means the side table
    covers every current leaf. ``probe_error`` makes the probe itself fail.
    """

    def __init__(
        self,
        *,
        uncovered: dict[str, object] | None = None,
        legacy_rows: list[dict[str, object]] | None = None,
        probe_error: Exception | None = None,
    ) -> None:
        self.uncovered = uncovered
        self.legacy_rows = list(legacy_rows or [])
        self.probe_error = probe_error
        self.calls: list[tuple[str, object]] = []

    def execute(self, sql: str, params: object = None) -> _Result:
        if "AS available" in sql:
            return _Result([{"available": False}])
        self.calls.append((sql, params))
        if "NOT EXISTS" not in sql:
            return _Result(self.legacy_rows)
        if self.probe_error is not None:
            raise self.probe_error
        return _Result([] if self.uncovered is None else [self.uncovered])

    def __enter__(self) -> "_SideIndexConnection":
        return self

    def __exit__(self, *_exc: object) -> bool:
        return False


class _EmptyLayeredSearch:
    """A layered search that ran against a healthy index and found nothing."""

    def __init__(self, _strategy: object) -> None:
        pass

    def search(self, _query: str, **_kwargs: object) -> list[dict[str, object]]:
        return []


class _FailingLayeredSearch:
    def __init__(self, error: Exception) -> None:
        self.error = error

    def __call__(self, _strategy: object) -> "_FailingLayeredSearch":
        return self

    def search(self, _query: str, **_kwargs: object) -> list[dict[str, object]]:
        raise self.error


def legacy_row(leaf_id: str) -> dict[str, object]:
    row: dict[str, object] = {column: None for column in LEAF_COLUMNS}
    row.update({"leaf_id": leaf_id, "doc_name": "细则", "locator": "第一条", "text": "正文", "score": 20})
    return row


class KeywordModeSwitchTest(unittest.TestCase):
    def test_default_is_the_bm25_index(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("LNG_KEYWORD_MODE", None)
            self.assertEqual(keyword_mode(), "bm25")

    def test_known_modes_are_read_from_the_environment(self) -> None:
        for mode in ("zh", "bm25", "legacy"):
            with patch.dict(os.environ, {"LNG_KEYWORD_MODE": mode}, clear=False):
                self.assertEqual(keyword_mode(), mode)

    def test_unknown_mode_falls_back_to_the_default(self) -> None:
        with patch.dict(os.environ, {"LNG_KEYWORD_MODE": "nonsense"}, clear=False):
            self.assertEqual(keyword_mode(), "bm25")

    def test_structured_filter_is_off_by_default(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("LNG_KEYWORD_STRUCTURED", None)
            self.assertFalse(keyword_structured())
        with patch.dict(os.environ, {"LNG_KEYWORD_STRUCTURED": "true"}, clear=False):
            self.assertTrue(keyword_structured())

    def test_a_question_without_tokens_degrades_before_any_connection(self) -> None:
        with patch.dict(os.environ, {"LNG_KEYWORD_MODE": "zh"}, clear=False):
            with patch.object(retrieval, "connect_kingbase", side_effect=AssertionError("connected")):
                self.assertIsNone(retrieval._layered_keyword_hits("19.5%", 5, "zh"))

    def test_layered_mode_covers_body_text_and_keeps_the_leaf_columns(self) -> None:
        captured: dict[str, object] = {}

        class StubSearch:
            def __init__(self, strategy: object) -> None:
                captured["strategy"] = strategy

            def search(self, query: str, **kwargs: object) -> list[dict[str, object]]:
                captured["query"] = query
                captured["kwargs"] = kwargs
                hit = legacy_row("kb-1")
                hit["path"] = "keyword_zh"
                hit["mode"] = "zh"
                hit["score"] = 0.5
                return [hit]

        with patch.dict(os.environ, {"LNG_KEYWORD_MODE": "zh"}, clear=False):
            with patch("app.keyword_modes.pipeline.LayeredKeywordSearch", StubSearch):
                hits = search_keywords("密封点确定原则", limit=8)
        self.assertEqual(captured["kwargs"]["include_text"], True)
        self.assertEqual(captured["kwargs"]["use_structured"], False)
        self.assertEqual(captured["kwargs"]["limit"], 8)
        self.assertEqual(captured["strategy"].name, "zh")
        self.assertEqual(hits[0]["leaf_id"], "kb-1")
        self.assertEqual(hits[0]["keyword_mode"], "zh")
        self.assertIsInstance(hits[0]["score"], float)
        for column in LEAF_COLUMNS:
            self.assertIn(column, hits[0])

    def test_bm25_mode_picks_the_bm25_strategy(self) -> None:
        captured: dict[str, object] = {}

        class StubSearch:
            def __init__(self, strategy: object) -> None:
                captured["strategy"] = strategy

            def search(self, query: str, **_kwargs: object) -> list[dict[str, object]]:
                return []

        # An empty answer is confirmed against the side index before it is
        # returned, so the probe connection reports full coverage.
        connection = _SideIndexConnection()
        with patch.dict(os.environ, {"LNG_KEYWORD_MODE": "bm25"}, clear=False):
            with patch("app.keyword_modes.pipeline.LayeredKeywordSearch", StubSearch):
                with patch.object(retrieval, "connect_kingbase", return_value=connection):
                    self.assertEqual(search_keywords("密封点确定原则", limit=5), [])
        self.assertEqual(captured["strategy"].name, "bm25")
        self.assertEqual(len(connection.calls), 1)

    def test_missing_side_index_degrades_to_the_legacy_scorer(self) -> None:
        connection = _LegacyConnection([legacy_row("kb-legacy")])

        class MissingIndex:
            def __init__(self, _strategy: object) -> None:
                pass

            def search(self, _query: str, **_kwargs: object) -> list[dict[str, object]]:
                raise KeywordModeIndexMissing("index missing")

        with patch.dict(os.environ, {"LNG_KEYWORD_MODE": "zh"}, clear=False):
            with patch("app.keyword_modes.pipeline.LayeredKeywordSearch", MissingIndex):
                with patch.object(retrieval, "connect_kingbase", return_value=connection):
                    hits = search_keywords("密封点确定原则", limit=5)
        self.assertEqual([hit["leaf_id"] for hit in hits], ["kb-legacy"])
        self.assertEqual(hits[0]["path"], "keyword")
        self.assertIn("strpos", connection.calls[0][0])

    def test_missing_side_index_logs_a_warning_before_degrading(self) -> None:
        connection = _LegacyConnection([legacy_row("kb-legacy")])
        missing = _FailingLayeredSearch(KeywordModeIndexMissing("index missing"))

        with patch.dict(os.environ, {"LNG_KEYWORD_MODE": "bm25"}, clear=False):
            with patch("app.keyword_modes.pipeline.LayeredKeywordSearch", missing):
                with patch.object(retrieval, "connect_kingbase", return_value=connection):
                    with self.assertLogs("app.retrieval", level="WARNING") as logs:
                        hits = search_keywords("密封点确定原则", limit=5)
        self.assertEqual([hit["leaf_id"] for hit in hits], ["kb-legacy"])
        self.assertEqual(len(logs.output), 1)
        self.assertIn("bm25", logs.output[0])
        self.assertIn("scripts/build_keyword_mode_index.py", logs.output[0])

    def test_unreadable_side_table_logs_a_warning_and_degrades(self) -> None:
        connection = _LegacyConnection([legacy_row("kb-legacy")])
        denied = _FailingLayeredSearch(
            psycopg.errors.InsufficientPrivilege("permission denied for table kb_leaf_bm25_stat")
        )

        with patch.dict(os.environ, {"LNG_KEYWORD_MODE": "bm25"}, clear=False):
            with patch("app.keyword_modes.pipeline.LayeredKeywordSearch", denied):
                with patch.object(retrieval, "connect_kingbase", return_value=connection):
                    with self.assertLogs("app.retrieval", level="WARNING") as logs:
                        hits = search_keywords("密封点确定原则", limit=5)
        self.assertEqual([hit["leaf_id"] for hit in hits], ["kb-legacy"])
        self.assertEqual(hits[0]["path"], "keyword")
        self.assertEqual(len(logs.output), 1)
        self.assertIn("bm25", logs.output[0])
        self.assertIn("InsufficientPrivilege", logs.output[0])

    def test_stale_side_index_logs_a_warning_and_degrades(self) -> None:
        connection = _SideIndexConnection(
            uncovered={"leaf_id": "kb-reloaded"},
            legacy_rows=[legacy_row("kb-legacy")],
        )

        with patch.dict(os.environ, {"LNG_KEYWORD_MODE": "bm25"}, clear=False):
            with patch("app.keyword_modes.pipeline.LayeredKeywordSearch", _EmptyLayeredSearch):
                with patch.object(retrieval, "connect_kingbase", return_value=connection):
                    with self.assertLogs("app.retrieval", level="WARNING") as logs:
                        hits = search_keywords("密封点确定原则", limit=5)
        self.assertEqual([hit["leaf_id"] for hit in hits], ["kb-legacy"])
        self.assertEqual(hits[0]["path"], "keyword")
        self.assertEqual(len(logs.output), 1)
        self.assertIn("kb-reloaded", logs.output[0])
        self.assertIn("scripts/build_keyword_mode_index.py", logs.output[0])
        probe_sql = connection.calls[0][0]
        self.assertIn("safeqa.kb_leaf_bm25_stat", probe_sql)
        self.assertIn("valid = '现行'", probe_sql)
        self.assertIn("LIMIT 1", probe_sql)

    def test_complete_side_index_keeps_a_real_empty_answer(self) -> None:
        connection = _SideIndexConnection()

        with patch.dict(os.environ, {"LNG_KEYWORD_MODE": "bm25"}, clear=False):
            with patch("app.keyword_modes.pipeline.LayeredKeywordSearch", _EmptyLayeredSearch):
                with patch.object(retrieval, "connect_kingbase", return_value=connection):
                    with self.assertNoLogs("app.retrieval", level="WARNING"):
                        hits = search_keywords("密封点确定原则", limit=5)
        self.assertEqual(hits, [])
        # Only the coverage probe ran; the legacy scorer was never reached.
        self.assertEqual(len(connection.calls), 1)
        self.assertIn("NOT EXISTS", connection.calls[0][0])

    def test_failed_coverage_check_logs_a_warning_and_degrades(self) -> None:
        connection = _SideIndexConnection(
            legacy_rows=[legacy_row("kb-legacy")],
            probe_error=psycopg.errors.InsufficientPrivilege(
                "permission denied for table kb_leaf_bm25_stat"
            ),
        )

        with patch.dict(os.environ, {"LNG_KEYWORD_MODE": "bm25"}, clear=False):
            with patch("app.keyword_modes.pipeline.LayeredKeywordSearch", _EmptyLayeredSearch):
                with patch.object(retrieval, "connect_kingbase", return_value=connection):
                    with self.assertLogs("app.retrieval", level="WARNING") as logs:
                        hits = search_keywords("密封点确定原则", limit=5)
        self.assertEqual([hit["leaf_id"] for hit in hits], ["kb-legacy"])
        self.assertEqual(len(logs.output), 1)
        self.assertIn("InsufficientPrivilege", logs.output[0])

    def test_short_question_never_searches(self) -> None:
        with patch.object(retrieval, "connect_kingbase", side_effect=AssertionError("connected")):
            self.assertEqual(search_keywords("漏"), [])


if __name__ == "__main__":
    unittest.main()

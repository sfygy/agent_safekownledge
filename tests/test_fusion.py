"""Reciprocal rank fusion is a pure function: no database, no model, no clock."""

from __future__ import annotations

import unittest

from app.fusion import (
    DEFAULT_RRF_K,
    fusion_scores,
    rank_positions,
    reciprocal_rank_fusion,
    rows_by_rank,
)


def hit(leaf_id: str, **extra: object) -> dict[str, object]:
    row: dict[str, object] = {"leaf_id": leaf_id, "score": 1.0}
    row.update(extra)
    return row


class RankPositionsTest(unittest.TestCase):
    def test_positions_are_one_based_and_keep_the_first_occurrence(self) -> None:
        positions = rank_positions([hit("a"), hit("b"), hit("a"), hit("c")])
        self.assertEqual(positions, {"a": 1, "b": 2, "c": 4})

    def test_bare_ids_and_blank_entries(self) -> None:
        self.assertEqual(rank_positions(["a", None, "", "b"]), {"a": 1, "b": 4})


class RowsByRankTest(unittest.TestCase):
    def test_rows_without_the_rank_are_dropped_and_order_follows_the_rank(self) -> None:
        rows = [
            {"leaf_id": "c", "keyword_rank": 3},
            {"leaf_id": "a", "keyword_rank": 1},
            {"leaf_id": "x"},
            {"leaf_id": "b", "keyword_rank": 2},
        ]
        self.assertEqual(
            [row["leaf_id"] for row in rows_by_rank(rows, "keyword_rank")],
            ["a", "b", "c"],
        )

    def test_a_missing_rank_column_returns_nothing(self) -> None:
        self.assertEqual(rows_by_rank([{"leaf_id": "a"}], "vector_rank"), [])


class ReciprocalRankFusionTest(unittest.TestCase):
    def test_agreement_beats_a_single_strong_list(self) -> None:
        ranked = reciprocal_rank_fusion([["a", "b"], ["b", "a"]])
        self.assertEqual([leaf_id for leaf_id, _score in ranked], ["a", "b"])
        self.assertAlmostEqual(ranked[0][1], 1 / (DEFAULT_RRF_K + 1) + 1 / (DEFAULT_RRF_K + 2))

    def test_a_leaf_found_by_one_path_still_scores(self) -> None:
        ranked = dict(reciprocal_rank_fusion([["a"], ["b"]]))
        self.assertAlmostEqual(ranked["a"], 1 / (DEFAULT_RRF_K + 1))
        self.assertAlmostEqual(ranked["b"], 1 / (DEFAULT_RRF_K + 1))

    def test_weights_scale_each_list(self) -> None:
        ranked = dict(reciprocal_rank_fusion([["a"], ["b"]], weights=[2.0, 1.0]))
        self.assertGreater(ranked["a"], ranked["b"])
        self.assertAlmostEqual(ranked["a"], 2 / (DEFAULT_RRF_K + 1))

    def test_a_zero_weight_removes_a_list(self) -> None:
        ranked = dict(reciprocal_rank_fusion([["a"], ["b"]], weights=[1.0, 0.0]))
        self.assertAlmostEqual(ranked["b"], 0.0)

    def test_ties_keep_first_seen_order(self) -> None:
        ranked = reciprocal_rank_fusion([["a", "b"], ["b", "a"]], weights=[0.0, 0.0])
        self.assertEqual([leaf_id for leaf_id, _score in ranked], ["a", "b"])

    def test_k_must_be_positive(self) -> None:
        with self.assertRaises(ValueError):
            reciprocal_rank_fusion([["a"]], k=0)

    def test_weight_count_must_match_the_list_count(self) -> None:
        with self.assertRaises(ValueError):
            reciprocal_rank_fusion([["a"], ["b"]], weights=[1.0])

    def test_inputs_are_not_mutated(self) -> None:
        keyword = [hit("a"), hit("b")]
        vector = [hit("b")]
        reciprocal_rank_fusion([keyword, vector])
        self.assertEqual([row["leaf_id"] for row in keyword], ["a", "b"])
        self.assertEqual([row["leaf_id"] for row in vector], ["b"])


class FusionScoresTest(unittest.TestCase):
    def test_priority_promotes_without_dropping_anyone(self) -> None:
        keyword = [hit("a"), hit("b"), hit("c")]
        vector: list[dict[str, object]] = []
        scores, order = fusion_scores(keyword, vector, priority_ids=["c"], priority_weight=0.5)
        self.assertEqual(set(scores), {"a", "b", "c"})
        self.assertIn("c", order)
        self.assertGreater(scores["c"], scores["b"])

    def test_priority_weight_zero_changes_nothing(self) -> None:
        keyword = [hit("a"), hit("b")]
        plain, plain_order = fusion_scores(keyword, [])
        same, same_order = fusion_scores(keyword, [], priority_ids=["b"], priority_weight=0.0)
        self.assertEqual(plain, same)
        self.assertEqual(plain_order, same_order)

    def test_order_is_sorted_by_fused_score(self) -> None:
        keyword = [hit("a"), hit("b")]
        vector = [hit("b"), hit("a")]
        _scores, order = fusion_scores(keyword, vector)
        self.assertEqual(order, ["a", "b"])

    def test_empty_lists_produce_no_scores(self) -> None:
        scores, order = fusion_scores([], [])
        self.assertEqual(scores, {})
        self.assertEqual(order, [])


if __name__ == "__main__":
    unittest.main()

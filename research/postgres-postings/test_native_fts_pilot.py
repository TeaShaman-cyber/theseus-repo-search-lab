"""Small deterministic tests for the disposable benchmark panel."""
import unittest

from native_fts_pilot import CASES, fts_query, interleave


class PilotTests(unittest.TestCase):
    def test_phrase_and_boolean_queries_are_not_flattened(self):
        self.assertEqual(fts_query(("monotone", "Boolean function"), "AND"),
                         '"monotone" & "Boolean function"')
        self.assertEqual(fts_query(("theorem", "lemma"), "OR"), '"theorem" | "lemma"')

    def test_panel_contains_absent_common_and_phrase_controls(self):
        self.assertIn((("theorem",), "OR"), CASES)
        self.assertIn((("zzzz_no_hit_401",), "OR"), CASES)
        self.assertIn((("monotone Boolean function",), "AND"), CASES)

    def test_engine_order_is_balanced(self):
        self.assertEqual(interleave(("bm25", "gin", "fts")), [
            "bm25", "gin", "fts", "fts", "gin", "bm25"])

    def test_namespace_normalization_preserves_phrase_and_case(self):
        from native_fts_pilot import normalize_terms

        self.assertEqual(normalize_terms(("Nat.Prime", "Chapter17.amortizedCost")),
                         ("Nat Prime", "Chapter17 amortizedCost"))
        self.assertEqual(fts_query(normalize_terms(("Nat.Prime",)), "AND"), '"Nat Prime"')
        self.assertEqual(normalize_terms(("ℕ", "α", "insertion_sort")), ("ℕ", "α", "insertion_sort"))

    def test_index_score_validation(self):
        from native_fts_pilot import index_scores_valid

        self.assertTrue(index_scores_valid([(1, 3.5), (2, 2.0), (3, 2.0)]))
        self.assertTrue(index_scores_valid([]))
        self.assertFalse(index_scores_valid([(1, 1.0), (2, 2.0)]))
        self.assertFalse(index_scores_valid([(1, 2.0), (1, 1.0)]))
        self.assertFalse(index_scores_valid([(1, float("nan"))]))
        self.assertFalse(index_scores_valid([(1, -1.0)]))

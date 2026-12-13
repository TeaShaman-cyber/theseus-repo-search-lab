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

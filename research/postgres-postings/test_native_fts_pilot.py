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

    def test_index_hydration_preserves_existing_score_direction(self):
        from native_fts_pilot import index_hydrated_rows

        row = (1, "src:a", "rev", "a.lean", 1, 2, "hint", "text", 3.5)
        self.assertEqual(index_hydrated_rows([row], 1),
                         [("src:a", "rev", "a.lean", 1, 2, "hint", "text", -3.5)])
        for rows, limit in (([row, row], 2), ([row], 0), ([row], 51),
                            ([row, (*row[:-1], 2.0)], 1)):
            with self.subTest(rows=rows, limit=limit), self.assertRaises(ValueError):
                index_hydrated_rows(rows, limit)

    def test_mixed_workload_has_paired_cache_pressure_controls(self):
        from native_fts_pilot import mixed_workload

        self.assertEqual(mixed_workload()[0], ("monotone Boolean function", "discovery"))
        self.assertEqual(mixed_workload()[1], ("theorem", "discovery"))
        self.assertEqual(mixed_workload()[2], mixed_workload()[0])
        self.assertIn(("Fermat prime", "evidence"), mixed_workload())

    def test_source_witness_detects_wrong_text(self):
        import sqlite3
        from contextlib import closing

        from native_fts_pilot import verify_source_witness

        with closing(sqlite3.connect(":memory:")) as conn:
            conn.execute("CREATE TABLE sources(id,source_revision,source_path,source_start_line,source_end_line,declaration_hint,text)")
            conn.execute("CREATE TABLE nodes(id,source_revision)")
            conn.execute("INSERT INTO sources VALUES ('src:a','rev','a.lean',1,2,'a','body')")
            conn.execute("INSERT INTO nodes VALUES ('lean:a','rev')")
            hit = {"source_row_id":"src:a","source_revision":"rev","source_path":"a.lean",
                   "source_start_line":1,"source_end_line":2,"declaration_hint":"a",
                   "text":"body","declaration_id":"lean:a"}
            verify_source_witness(conn,hit)
            with self.assertRaises(ValueError):
                verify_source_witness(conn,{**hit,"text":"wrong"})

    def test_matched_fusion_is_bounded_and_preserves_distinct_ids(self):
        from native_fts_relevance import fuse_top10

        self.assertEqual(fuse_top10([1, 2], [3, 2]), [2, 1, 3])
        self.assertEqual(fuse_top10([], list(range(20))), list(range(10)))
        with self.assertRaises(ValueError):
            fuse_top10([1, 1], [2])

    def test_math_projection_keeps_discriminating_symbols(self):
        from native_fts_math import math_tokens, project_document, project_field

        for a,b in (("a ≤ b","a ≥ b"),("a = b","a ≠ b"),
                    ("∀ x, P x","∃ x, P x"),("P → Q","P ↔ Q"),
                    ("x + y","x - y"),("PD.Gauss.I","PD.Gauss.I'")):
            with self.subTest(a=a,b=b):
                self.assertNotEqual(math_tokens(a),math_tokens(b))
        self.assertEqual(math_tokens("Nat.Prime"),math_tokens("Nat Prime"))
        self.assertEqual(math_tokens("x <= y"),math_tokens("x<=y"))
        marker = math_tokens("=")[0]
        self.assertNotEqual(math_tokens(marker),[marker])
        self.assertNotIn("zzrsboundary",project_field("zzrsboundary").split())
        self.assertEqual(project_document("alpha","beta").split(),
                         ["alpha","zzrsboundary","beta"])

    def test_literal_filter_precedes_limit_and_respects_field_boundary(self):
        import sqlite3
        from contextlib import closing

        from native_fts_math_replay import (
            build,
            install_literal_sources,
            literal_search,
        )

        rows = [("a b", "a ≤ b"), ("a", "≥ b"), ("", "a ≥ b"), ("", "a ≥ b'")]
        with closing(sqlite3.connect(":memory:")) as db:
            build(db,rows,symbolic=False)
            install_literal_sources(db,rows)
            self.assertEqual(literal_search(db,"a ≥ b",1),[3])

    def test_formal_query_keeps_operators_in_literal_not_lexical_query(self):
        from native_fts_formal import formal_query

        q, pattern = formal_query("a ≥ b")
        self.assertEqual(q, '"a" & "b"')
        self.assertIn("≥", pattern)
        self.assertNotEqual(pattern, formal_query("a ≤ b")[1])
        q, pattern = formal_query("Nat.Prime (n + 1)")
        self.assertEqual(q, '"Nat" & "Prime" & "n" & "1"')
        self.assertIn(r"Nat\.Prime \(n \+ 1\)", pattern)
        with self.assertRaises(ValueError):
            formal_query("≥")

    def test_literal_prefilter_preserves_exact_pattern_and_binding_order(self):
        from native_fts_formal import formal_query, literal_filter_args

        expression = "a ≥ b'"
        _, pattern = formal_query(expression)
        self.assertEqual(literal_filter_args(expression, pattern),
                         (expression, pattern, expression, pattern))

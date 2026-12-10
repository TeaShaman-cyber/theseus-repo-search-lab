"""Runtime scorer must bound remote postings without changing canonical scorer.sql."""
import unittest

from pg_reader.reader import _ranked_statement, _runtime_terms


class RuntimeScorerPushdownTests(unittest.TestCase):
    def test_runtime_sql_filters_postings_by_bound_query_terms(self):
        statement = _ranked_statement()
        self.assertIn("candidate_postings AS MATERIALIZED", statement)
        self.assertIn("FROM postings WHERE term = ANY(%s::text[])", statement)
        self.assertIn("JOIN candidate_postings p", statement)
        self.assertIn("FROM candidate_postings next", statement)

    def test_runtime_terms_are_deduplicated_in_first_seen_order(self):
        phrases = [["alpha"], ["beta", "alpha"], ["beta", "gamma"]]
        self.assertEqual(_runtime_terms(phrases), ["alpha", "beta", "gamma"])


if __name__ == "__main__":
    unittest.main()

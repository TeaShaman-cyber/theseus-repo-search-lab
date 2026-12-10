"""Research-only scorer transformation; actual parity runs in hosted PostgreSQL."""
import unittest
from pathlib import Path

from packed_trial import packed_statement

SCORER = (Path(__file__).resolve().parents[1] /
          "stateless-serving/pg_reader/scorer.sql").read_text()


class PackedTrialTests(unittest.TestCase):
    def test_expands_only_query_terms_and_preserves_canonical_scorer(self):
        actual = packed_statement(SCORER)
        self.assertIn("query_terms AS MATERIALIZED", actual)
        self.assertIn("trial_postings AS MATERIALIZED", actual)
        self.assertIn("JOIN pg_temp.rs_packed_trial", actual)
        self.assertIn("jsonb_to_recordset", actual)
        self.assertNotIn("rs_postings_candidate.postings", actual)
        expected_tail = SCORER[SCORER.index("stats AS MATERIALIZED"):].replace(
            "rs_postings_candidate.postings", "trial_postings")
        self.assertTrue(actual.endswith(expected_tail))

    def test_unknown_scorer_layout_fails_explicitly(self):
        with self.assertRaises(ValueError):
            packed_statement("SELECT 1")
        with self.assertRaises(ValueError):
            packed_statement(SCORER.replace("rs_postings_candidate.postings", "other"))

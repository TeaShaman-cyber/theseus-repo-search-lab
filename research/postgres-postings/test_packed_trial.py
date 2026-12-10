"""Research-only scorer transformation; actual parity runs in hosted PostgreSQL."""
import unittest
from pathlib import Path
from types import SimpleNamespace

from packed_trial import fixture_target, packed_statement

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

    def test_only_exact_local_ci_connection_is_admitted(self):
        target = {"host": "127.0.0.1", "hostaddr": "127.0.0.1", "port": 32768,
                  "dbname": "repo_search_ci", "user": "postgres"}
        self.assertTrue(fixture_target(SimpleNamespace(**target), "32768"))
        for key, value in (("host", "remote.invalid"), ("hostaddr", "192.0.2.1"),
                           ("port", 5432), ("dbname", "repo_search"), ("user", "reader")):
            with self.subTest(key=key):
                self.assertFalse(fixture_target(SimpleNamespace(**{**target, key: value}), "32768"))

    def test_native_arrays_expand_same_query_terms_without_jsonb_records(self):
        actual = packed_statement(SCORER, layout="array")
        self.assertIn("JOIN pg_temp.rs_array_trial", actual)
        self.assertIn("unnest(b.docs,b.fields,b.starts,b.ends)", actual)
        self.assertIn("b.positions[p.lo:p.hi]", actual)
        self.assertNotIn("jsonb_to_recordset", actual)
        self.assertNotIn("rs_postings_candidate.postings", actual)
        with self.assertRaises(ValueError):
            packed_statement(SCORER, layout="unknown")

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

    def test_narrow_ranking_hydrates_only_selected_docs_in_rank_order(self):
        from unittest.mock import Mock

        from pg_reader.reader import ranked_hydrated
        conn = Mock()
        keys = [(7, -2.0, "B.lean", 2), (3, -1.0, "A.lean", 1)]
        docs = [(3, "a", "rev", "A.lean", 1, 3, None, "A"),
                (7, "b", "rev", "B.lean", 2, 4, "lemma", "B")]
        conn.execute.side_effect = [Mock(fetchall=Mock(return_value=keys)), Mock(fetchall=Mock(return_value=docs))]
        self.assertEqual(ranked_hydrated(conn, [["theorem"]], "OR", 2),
                         [(*docs[1][1:], -2.0), (*docs[0][1:], -1.0)])
        self.assertEqual(conn.execute.call_args.args[1], ([7, 3],))
        self.assertNotIn("s.text", _ranked_statement(keys_only=True))

    def test_hydration_fails_closed_on_missing_duplicate_extra_or_changed_keys(self):
        from unittest.mock import Mock

        from pg_reader.reader import ranked_hydrated

        from theseus_repo_search.errors import RepoSearchError
        keys = [(7, -2.0, "B.lean", 2)]
        row = (7, "b", "rev", "B.lean", 2, 4, None, "B")
        for docs in ([], [row,row], [row,(8,*row[1:])], [(7,"b","rev","C.lean",2,4,None,"B")]):
            with self.subTest(docs=docs):
                conn = Mock()
                conn.execute.side_effect = [Mock(fetchall=Mock(return_value=keys)), Mock(fetchall=Mock(return_value=docs))]
                with self.assertRaises(RepoSearchError):
                    ranked_hydrated(conn, [["theorem"]], "OR", 1)
        conn = Mock()
        conn.execute.return_value.fetchall.return_value = []
        self.assertEqual(ranked_hydrated(conn, [["theorem"]], "OR", 1), [])
        self.assertEqual(conn.execute.call_count, 1)

    def test_search_generation_uses_bounded_hydration_for_lexical_read(self):
        from contextlib import nullcontext
        from unittest.mock import Mock, patch

        from pg_reader.reader import search_generation
        conn, item, lookup, provenance = Mock(), Mock(), Mock(), Mock()
        rows = [("id", "rev", "path", 1, 2, None, "text", -1.0)]
        def lexical_control(_lookup, _query, **kwargs):
            return kwargs["lexical_reader"](["theorem"], "OR", 1)
        with (patch("pg_reader.reader.open_generation", return_value=nullcontext((lookup, provenance))),
              patch("pg_reader.reader.search_connection", side_effect=lexical_control),
              patch("pg_reader.reader.ranked_hydrated", return_value=rows) as hydrated):
            self.assertEqual(search_generation(conn, item, "identity", "theorem", limit=1), rows)
            hydrated.assert_called_once_with(conn, [["theorem"]], "OR", 1)
            conn.execute.assert_not_called()

    def test_runtime_terms_are_deduplicated_in_first_seen_order(self):
        phrases = [["alpha"], ["beta", "alpha"], ["beta", "gamma"]]
        self.assertEqual(_runtime_terms(phrases), ["alpha", "beta", "gamma"])


if __name__ == "__main__":
    unittest.main()

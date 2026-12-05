"""Remote compact graph seam; no provider credentials in tests."""
import unittest
from contextlib import contextmanager
from unittest.mock import Mock, patch

from federation_tools import Federation
from remote_frontier import RemoteGraphConnection, compact_graph_tables
from runtime_federation import request_federation
from test_runtime_federation import CATALOG, ITEM

from theseus_repo_search.errors import RepoSearchError

FORWARD = ("SELECT source_id, target_id, relation, evidence_grade, producer "
           "FROM edges WHERE source_id IN (?,?) "
           "ORDER BY relation, target_id, source_id, producer LIMIT ?")
REVERSE = FORWARD.replace("WHERE source_id", "WHERE target_id")
EDGE = ("lean:A", "lean:B", "value_dependency", "ELABORATED_DEPENDENCY", "lean")


class RemoteFrontierTests(unittest.TestCase):
    def setUp(self):
        self.search = Mock()
        self.rows = Mock(side_effect=[
            [(ITEM.artifact_identity, ITEM.split_projection_sha256)], [EDGE],
        ])

    def test_default_remote_backend_provenance(self):
        conn = RemoteGraphConnection(self.search, ITEM, self.rows)
        self.assertEqual(conn.graph_backend, "remote")

    def test_exact_metadata_then_bounded_parameterized_frontier(self):
        conn = RemoteGraphConnection(self.search, ITEM, self.rows)
        self.assertEqual(conn.execute(FORWARD, ("lean:A", "lean:C", 5)).fetchall(), [EDGE])
        sql, params = self.rows.call_args.args
        n, e, m = compact_graph_tables(ITEM)
        self.assertIn("public." + n, sql)
        self.assertIn("public." + e, sql)
        self.assertIn("WHERE a.id IN (%s,%s)", sql)
        self.assertEqual(params, ("lean:A", "lean:C", 5))
        self.assertIn("public." + m, self.rows.call_args_list[0].args[0])
        self.assertIs(conn.execute("SELECT key, value FROM meta"), self.search.execute.return_value)
        self.assertEqual(self.rows.call_count, 2)

    def test_reverse_and_empty_frontier_result(self):
        self.rows.side_effect = [[(ITEM.artifact_identity, ITEM.split_projection_sha256)], []]
        conn = RemoteGraphConnection(self.search, ITEM, self.rows)
        self.assertEqual(conn.execute(REVERSE, ("lean:B", "lean:C", 3)).fetchall(), [])
        self.assertIn("WHERE b.id IN (%s,%s)", self.rows.call_args.args[0])

    def test_wrong_identity_or_duplicate_meta_rejected(self):
        for result in ([("wrong", ITEM.split_projection_sha256)], [], [(ITEM.artifact_identity, ITEM.split_projection_sha256)]*2):
            with self.subTest(result=result), self.assertRaises(RepoSearchError) as error:
                RemoteGraphConnection(self.search, ITEM, Mock(return_value=result))
            self.assertEqual(error.exception.code, "BLOCKED_GRAPH_INTEGRITY")

    def test_bad_frontier_does_not_issue_query(self):
        conn = RemoteGraphConnection(self.search, ITEM, self.rows)
        for sql, params in [
            (FORWARD, ("lean:A", "lean:B", 502)),
            (FORWARD, ("lean:A", "lean:B", True)),
            (FORWARD, ("lean:A", 2, 5)),
            (FORWARD, ("lean:A", 5)),
            ("SELECT * FROM edges", ()),
        ]:
            with self.subTest(sql=sql, params=params), self.assertRaises(RepoSearchError):
                conn.execute(sql, params)
        self.assertEqual(self.rows.call_count, 1)
        self.search.execute.assert_not_called()

    def test_invalid_remote_rows_rejected(self):
        for result in [[EDGE, EDGE], [("lean:A",)], [("lean:A", "lean:B", None, "grade", "lean")]]:
            with self.subTest(result=result):
                read = Mock(side_effect=[[(ITEM.artifact_identity, ITEM.split_projection_sha256)], result])
                conn = RemoteGraphConnection(self.search, ITEM, read)
                with self.assertRaises(RepoSearchError):
                    conn.execute(FORWARD, ("lean:A", "lean:C", 1))

    def test_federation_uses_remote_seam_without_opening_local_graph(self):
        graph = Mock()
        connection = Mock()
        opened = []

        @contextmanager
        def factory(item, reader):
            opened.append((item, reader))
            yield connection

        base = Federation(CATALOG, self.search, graphs=graph, graph_connection=factory)
        with patch("runtime_federation.request_graph_client"), patch("federation_tools.verify_corpus_connection") as verify, patch("federation_tools.query_graph", return_value={"status":"FOUND"}) as query, patch("federation_tools._turso_graph_payload", side_effect=lambda result,*args:result):
            fed = request_federation(base, {}, ())
            self.assertEqual(fed.context(ITEM.source_id, "lean:A"), {"status":"FOUND"})
            self.assertEqual(opened, [(ITEM, verify.return_value)])
            self.assertIs(query.call_args.args[0], connection)
            graph.open_graph.assert_not_called()

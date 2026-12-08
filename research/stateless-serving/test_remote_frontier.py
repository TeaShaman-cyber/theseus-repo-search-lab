"""Remote compact graph seam; no provider credentials in tests."""
import hashlib
import sqlite3
import unittest
from contextlib import contextmanager
from unittest.mock import Mock, patch

from federation_tools import Federation
from remote_frontier import RemoteGraphConnection, compact_graph_tables
from runtime_federation import request_federation
from test_runtime_federation import CATALOG, ITEM

from tests import test_generated_source_links
from theseus_repo_search.accepted_catalog import AcceptedCatalog, AcceptedCorpus
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.split_projection import PROFILE
from theseus_repo_search.turso_query import ReadConnection, query_graph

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


class RemoteSourceLinkContextTests(unittest.TestCase):
    def test_hosted_remote_context_uses_only_trusted_injected_sidecar(self):
        fixture = test_generated_source_links.GeneratedSourceLinksTest(
            "test_recovers_exact_chunks_without_changing_graph_or_database"
        )
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        links = fixture.load()
        artifact = fixture.payload["artifact_identity"]
        split_pin = "d" * 64
        with sqlite3.connect(fixture.db) as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO meta VALUES (?, ?)",
                [
                    ("projection_profile", PROFILE),
                    ("split_projection_sha256", split_pin),
                ],
            )

        item = AcceptedCorpus(
            "fixture", "fixture-tag", "fixture.zip", "receipt.json",
            "producer/sources/fixture.json", artifact, "b" * 64,
            split_projection_sha256=split_pin,
        )
        catalog = AcceptedCatalog(
            "theseus.repo-search.accepted-catalog.v1", "example/repo", (item,)
        )
        readonly_uri = fixture.db.as_uri() + "?mode=ro"

        class SQLiteRows:
            def query_rows(self, _hostname, _token, sql, parameters=()):
                with sqlite3.connect(readonly_uri, uri=True) as conn:
                    return conn.execute(sql, parameters).fetchall()

        sqlite_reader = SQLiteRows()

        def reader(_item):
            return ReadConnection(sqlite_reader, "fixture", "synthetic")

        layerbase_calls = []

        def layerbase_rows(sql, parameters):
            layerbase_calls.append(sql)
            if "artifact_identity,split_projection_sha256" in sql:
                return [(artifact, split_pin)]
            if "FROM public." in sql and "_edges" in sql:
                endpoint = "source_id" if "WHERE a.id IN" in sql else "target_id"
                node_ids, limit = parameters[:-1], parameters[-1]
                placeholders = ",".join("?" for _ in node_ids)
                statement = (
                    "SELECT source_id,target_id,relation,evidence_grade,producer "
                    f"FROM edges WHERE {endpoint} IN ({placeholders}) "
                    "ORDER BY relation,target_id,source_id,producer LIMIT ?"
                )
                with sqlite3.connect(readonly_uri, uri=True) as conn:
                    return conn.execute(statement, (*node_ids, limit)).fetchall()
            raise AssertionError("unexpected remote graph statement")

        @contextmanager
        def graph_connection(_item, search):
            yield RemoteGraphConnection(
                search, item, layerbase_rows, graph_backend="layerbase"
            )

        service = Federation(
            catalog, reader, graph_connection=graph_connection
        )
        ordinary_reader_calls = []

        def unexpected_ordinary_reader(_selected, _missing_node_ids):
            ordinary_reader_calls.append("called")
            raise RepoSearchError(
                "BLOCKED_SOURCE_LINK_INTEGRITY",
                "ordinary context must not need reviewed links",
            )

        service.source_link_reader = unexpected_ordinary_reader
        with patch("federation_tools.CONTEXT_DEPTH", 0):
            ordinary = service.context(item.source_id, fixture.parent)
        self.assertEqual(ordinary["status"], "FOUND")
        self.assertEqual(ordinary["missing_source"], [])
        self.assertEqual(ordinary_reader_calls, [])
        service.source_link_reader = None

        before_digest = hashlib.sha256(fixture.db.read_bytes()).hexdigest()
        baseline = service.context(item.source_id, fixture.parent)
        self.assertEqual(baseline["status"], "DEGRADED")
        self.assertEqual(len(baseline["missing_source"]), 2)

        recovered = service.context(
            item.source_id, fixture.parent, source_links=links
        )
        after_digest = hashlib.sha256(fixture.db.read_bytes()).hexdigest()
        self.assertEqual(recovered["status"], "FOUND")
        self.assertEqual(recovered["missing_source"], [])
        self.assertEqual(recovered["graph_backend"], "layerbase")
        self.assertEqual(recovered["graph_edges"], baseline["graph_edges"])
        self.assertEqual(len(recovered["graph_edges"]), 2)
        linked = [
            chunk for chunk in recovered["chunks"] if "source_link" in chunk
        ]
        self.assertEqual(
            {chunk["declaration_id"] for chunk in linked},
            {fixture.field, fixture.eq},
        )
        self.assertEqual(before_digest, after_digest)

        # The public context call has no sidecar parameters; only the trusted
        # configuration can supply them.
        reader_calls = []

        def reviewed_reader(selected, missing_node_ids):
            reader_calls.append(missing_node_ids)
            return links if selected == item else None

        service.source_link_reader = reviewed_reader
        self.assertEqual(service.context(item.source_id, fixture.parent), recovered)
        self.assertEqual(reader_calls, [frozenset({fixture.field, fixture.eq})])

        fixture.payload["links"][1]["chunk_id"] = "src:Pkg.lean:missing"
        bad_links = fixture.load()
        reader_calls = []

        def unexpected_reader(_selected, _missing_node_ids):
            reader_calls.append("called")
            return bad_links

        service.source_link_reader = unexpected_reader
        explicit_wins = service.context(
            item.source_id, fixture.parent, source_links=links
        )
        self.assertEqual(explicit_wins, recovered)
        self.assertEqual(reader_calls, [])

        service.source_link_reader = lambda _selected, _missing_node_ids: bad_links
        self.assertEqual(service.context(item.source_id, fixture.parent)["code"],
                         "BLOCKED_SOURCE_LINK_INTEGRITY")
        blocked = service.context(
            item.source_id, fixture.parent, source_links=bad_links
        )
        self.assertEqual(blocked["status"], "BLOCKED")
        self.assertEqual(blocked["code"], "BLOCKED_SOURCE_LINK_INTEGRITY")
        self.assertEqual(
            hashlib.sha256(fixture.db.read_bytes()).hexdigest(), before_digest
        )
        self.assertGreaterEqual(len(layerbase_calls), 6)

    def test_source_links_rejected_for_non_context_operations(self):
        fixture = test_generated_source_links.GeneratedSourceLinksTest(
            "test_recovers_exact_chunks_without_changing_graph_or_database"
        )
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        links = fixture.load()
        for operation, kwargs in [("deps", {}), ("rdeps", {}), ("path", {"target": fixture.eq})]:
            for link_args in (
                {"source_links": links},
                {"source_links_loader": lambda _missing_node_ids: links},
            ):
                with (
                    self.subTest(operation=operation, link_argument=next(iter(link_args))),
                    self.assertRaisesRegex(RepoSearchError, "source links are supported only for context"),
                ):
                    query_graph(Mock(), operation, fixture.parent, **link_args, **kwargs)

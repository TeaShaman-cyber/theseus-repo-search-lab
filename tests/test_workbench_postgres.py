import os
import unittest
from contextlib import nullcontext
from unittest.mock import Mock, patch

from theseus_repo_search import cli
from theseus_repo_search.accepted_catalog import AcceptedCatalog, AcceptedCorpus
from theseus_repo_search.errors import RepoSearchError

ITEM = AcceptedCorpus("sample", "tag", "asset", "receipt", "descriptor", "a"*64, "b"*64,
                      split_projection_sha256="c"*64)
CATALOG = AcceptedCatalog("theseus.repo-search.accepted-catalog.v1", "owner/repo", (ITEM,))


class WorkbenchPostgresTests(unittest.TestCase):
    def invoke(self, *args, reader=None):
        capture = Mock()
        capture.capture_postgres.return_value = nullcontext(Mock(receipt=lambda: {"retry_count": 0, "status": "NOT_OBSERVED"}))
        with patch.object(cli, "import_module", return_value=capture), \
                patch.dict(os.environ, {"REPO_SEARCH_CATALOG": "/fixture/catalog.json",
                                     "REPO_SEARCH_LEXICAL_BACKEND": "postgres"}, clear=True), \
                patch.object(cli, "load_accepted_catalog", return_value=CATALOG), \
                patch.object(cli, "_workbench_postgres_reader", return_value=reader), \
                patch.object(cli, "_turso_client") as turso, \
                patch.object(cli, "_emit") as emit:
            rc = cli.main(["query", *args])
            turso.assert_not_called()
        return rc, emit.call_args.args[0]

    def test_postgres_search_and_discover_use_shared_reader(self):
        reader = Mock()
        result = Mock(catalog_sha256="d"*64, searched_corpora=1, unavailable_corpora=[],
                      hits=[], groups=None, ranking=None, lexical_retry=None)
        reader.search_catalog.return_value = result
        for op in ("search", "graph-search", "discover"):
            with self.subTest(op=op):
                rc, payload = self.invoke(op, "query", reader=reader)
                self.assertEqual(rc, 0)
                data = payload.get("discovery", payload)
                self.assertEqual(data["searched_corpora"], 1)
                self.assertTrue(data["backend"].startswith("postgres"))
        self.assertEqual(reader.search_catalog.call_count, 3)

    def test_missing_postgres_route_does_not_fall_back(self):
        with patch.dict(os.environ, {"REPO_SEARCH_CATALOG": "/fixture/catalog.json",
                                     "REPO_SEARCH_LEXICAL_BACKEND": "postgres"}, clear=True), \
                patch.object(cli, "load_accepted_catalog", return_value=CATALOG), \
                patch.object(cli, "_workbench_postgres_reader", side_effect=RepoSearchError("UNAVAILABLE_POSTGRES_AUTH", "missing")), \
                patch.object(cli, "_turso_client") as turso:
            self.assertNotEqual(cli.main(["query", "search", "query"]), 0)
            turso.assert_not_called()

    def test_context_uses_pinned_postgres_and_local_graph(self):
        reader = Mock()
        conn = Mock()
        reader.open.return_value = nullcontext(conn)
        with patch.object(cli, "ensure_serving_graph", return_value="/fixture/graph.duckdb"), \
                patch.object(cli, "query_graph", return_value={"complete_within_scope": True}), \
                patch.object(cli, "_turso_graph_payload", return_value={"status": "FOUND"}) as payload:
            rc, data = self.invoke("context", "sample", "theorem", reader=reader)
        self.assertEqual(rc, 0)
        self.assertEqual(data["status"], "FOUND")
        reader.open.assert_called_once_with(ITEM)
        self.assertIs(payload.call_args.args[1].search, conn)

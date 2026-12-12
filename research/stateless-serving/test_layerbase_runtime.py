"""Fixed catalog authority, explicit hosted graph configuration and failure."""
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

from runtime_federation import configured_federation, request_federation
from runtime_layerbase import CATALOG_URL, layerbase_connection, load_catalog
from test_runtime_federation import CATALOG, ITEM

from theseus_repo_search.accepted_catalog import corpus_payload
from theseus_repo_search.errors import RepoSearchError

REPOSITORY = "TeaShaman-cyber/theseus-repo-search-lab"
FIRST = replace(CATALOG, release_repository=REPOSITORY,
                corpora=(replace(ITEM, source_descriptor="producer/sources/sample.json"),))
SECOND = replace(FIRST, corpora=(*FIRST.corpora, replace(
    FIRST.corpora[0], source_id="second", release_tag="second",
    artifact_identity="d"*64, split_projection_sha256="e"*64)))
ENV = {"REPO_SEARCH_GRAPH_BACKEND": "layerbase",
       "REPO_SEARCH_LAYERBASE_DSN": "postgresql://fixture:synthetic@fixture.cloud.layerbase.dev:5432/db?sslmode=require"}


def payload(catalog):
    return {"schema": catalog.schema, "release_repository": catalog.release_repository,
            "corpora": [corpus_payload(item) for item in catalog.corpora]}


class LayerbaseRuntimeTests(unittest.TestCase):
    def test_fixed_catalog_request_and_exact_schema(self):
        read = Mock(return_value=payload(FIRST))
        self.assertEqual(load_catalog(read), FIRST)
        request = read.call_args.args[0]
        self.assertEqual(request.full_url, CATALOG_URL)
        self.assertFalse(read.call_args.kwargs["follow_redirects"])
        self.assertEqual(read.call_args.kwargs["max_bytes"], 1024*1024)
        self.assertNotIn("Authorization", request.headers)

    def test_wrong_repository_or_missing_pin_rejected(self):
        bad = replace(FIRST, release_repository="other/repo")
        for catalog in (bad, replace(FIRST, corpora=(replace(FIRST.corpora[0], split_projection_sha256=None),))):
            with self.subTest(catalog=catalog), self.assertRaises(RepoSearchError):
                load_catalog(Mock(return_value=payload(catalog)))

    def test_requests_select_new_generation_without_bundle_or_fallback(self):
        with patch("runtime_federation.load_catalog", side_effect=[FIRST, SECOND]) as read, patch("runtime_federation.request_graph_client"):
            self.assertIsNone(configured_federation(Path("/unused"), ENV))
            read.assert_not_called()
            a = request_federation(None, ENV, ())
            b = request_federation(None, ENV, ())
        self.assertEqual(a.catalog, FIRST)
        self.assertEqual(b.catalog, SECOND)
        self.assertIsNone(a.graphs)
        self.assertIsNotNone(b.graph_connection)
        self.assertEqual(read.call_count, 2)

    def test_gce_uses_deployment_catalog_not_mutable_main(self):
        env = {**ENV, "REPO_SEARCH_LEXICAL_BACKEND": "postgres",
               "REPO_SEARCH_POSTGRES_PROFILE": "gce-https", "VERCEL_ENV": "preview"}
        with (patch("runtime_federation.load_catalog", return_value=SECOND) as live,
              patch("runtime_federation.load_bundled_catalog", return_value=FIRST) as pinned,
              patch("runtime_federation.configured_catalog_reader") as reader,
              patch("runtime_federation.request_graph_client")):
            result = request_federation(None, env, ())
        self.assertEqual(result.catalog, FIRST)
        reader.assert_called_once_with(FIRST, env)
        pinned.assert_called_once_with()
        live.assert_not_called()

    def test_missing_secret_and_invalid_host_fail_closed(self):
        for dsn in ("", "postgresql://u:p@other.invalid/db", "postgresql://u:p@fixture.cloud.layerbase.dev:5433/db", "postgresql://u:p@fixture.cloud.layerbase.dev/db?host=other.invalid"):
            with self.subTest(dsn=dsn), self.assertRaises(RepoSearchError):
                layerbase_connection(dsn)

    def test_provider_pooled_url_accepts_application_name_without_forwarding(self):
        from runtime_layerbase import connection_options
        dsn = ENV["REPO_SEARCH_LAYERBASE_DSN"] + "&application_name=layerbase"
        options = connection_options(dsn)
        self.assertNotIn("application_name", options)
        self.assertEqual(options["host"], "fixture.cloud.layerbase.dev")

    def test_tls_and_session_closed(self):
        factory = layerbase_connection(ENV["REPO_SEARCH_LAYERBASE_DSN"])
        connect = MagicMock()
        session = connect.return_value.__enter__.return_value
        session.execute.return_value.fetchall.return_value = [(ITEM.artifact_identity, ITEM.split_projection_sha256)]
        with patch("runtime_layerbase.connect_database", connect), factory(ITEM, Mock()) as graph:
            self.assertEqual(graph.graph_backend, "layerbase")
        self.assertEqual(connect.call_args.kwargs["sslmode"], "verify-full")
        self.assertEqual(connect.call_args.kwargs["connect_timeout"], 8)
        self.assertEqual(connect.call_args.kwargs["prepare_threshold"], None)
        connect.return_value.__exit__.assert_called_once()

    def test_explicit_backend_does_not_fall_back_on_catalog_failure(self):
        with (
            patch("runtime_federation.load_catalog", side_effect=RepoSearchError("UNAVAILABLE_CATALOG", "offline")),
            self.assertRaises(RepoSearchError),
        ):
            request_federation(Mock(), ENV, ())

    def test_workbench_shared_adapter_closes_session_and_verifies_identity(self):
        from workbench_postgres import workbench_graph_connection

        context = MagicMock()
        conn = context.__enter__.return_value
        conn.execute.return_value.fetchall.return_value = [(ITEM.artifact_identity, ITEM.split_projection_sha256)]
        lexical = Mock()
        with patch("layerbase_intake.connect", return_value=context) as connect:
            with workbench_graph_connection(ITEM, lexical) as view:
                self.assertEqual(view.graph_backend, "layerbase")
                self.assertIs(view.search, lexical)
            connect.assert_called_once_with()
            context.__exit__.assert_called_once()
            conn.execute.return_value.fetchall.return_value = [("wrong", "wrong")]
            with self.assertRaises(RepoSearchError), workbench_graph_connection(ITEM, lexical):
                self.fail("mismatched graph admitted")
        self.assertEqual(conn.execute.call_count, 2)

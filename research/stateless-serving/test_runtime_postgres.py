"""Operator selection and strict endpoint contract without cloud I/O."""
import unittest
from unittest.mock import Mock, patch

from runtime_postgres import configured_postgres, connection_options
from test_runtime_federation import CATALOG, ITEM

from theseus_repo_search.errors import RepoSearchError

DSN = "postgresql://fixture:synthetic@ep-fixture-pooler.c-1.eu-central-1.aws.neon.tech/repo_search?sslmode=require&channel_binding=require"


class RuntimePostgresTests(unittest.TestCase):
    def test_only_neon_data_plane_with_tls(self):
        options = connection_options(DSN)
        self.assertEqual(options["host"], "ep-fixture-pooler.c-1.eu-central-1.aws.neon.tech")
        self.assertEqual(options["dbname"], "repo_search")
        self.assertEqual(options["sslmode"], "verify-full")
        self.assertEqual(options["channel_binding"], "require")

    def test_rejects_non_neon_or_unexpected_options(self):
        for dsn in (DSN.replace("neon.tech", "example.invalid"),
                    DSN.replace("sslmode=require", "sslmode=disable"),
                    DSN + "&options=-csearch_path=public",
                    DSN + "&sslmode=require",
                    DSN.replace("/repo_search", "/repo_search/other")):
            with self.subTest(dsn=dsn), self.assertRaises(RepoSearchError):
                connection_options(dsn)

    def test_missing_configuration_is_explicit(self):
        with self.assertRaisesRegex(RepoSearchError, "not configured"):
            configured_postgres(CATALOG, {})

    def test_operator_generation_map_only(self):
        env = {"REPO_SEARCH_POSTGRES_READ_DSN": DSN,
               "REPO_SEARCH_POSTGRES_GENERATIONS": '{"sample":"' + "d"*64 + '"}'}
        with patch("runtime_postgres.build_reader") as build:
            self.assertIs(configured_postgres(CATALOG, env), build.return_value)
            self.assertEqual(build.call_args.args[0], CATALOG)
            self.assertEqual(build.call_args.args[1], {ITEM.source_id: "d"*64})
        for raw in ('{"other":"' + "d"*64 + '"}', '{"sample":"bad"}',
                    '{"sample":"' + "d"*64 + '","sample":"' + "e"*64 + '"}', '[]'):
            with self.subTest(raw=raw), self.assertRaises(RepoSearchError):
                configured_postgres(CATALOG, {**env, "REPO_SEARCH_POSTGRES_GENERATIONS": raw})

    def test_runtime_selection_never_calls_legacy_reader(self):
        from runtime_federation import _configured_reader, request_federation
        backend = Mock()
        with patch("runtime_federation.configured_postgres", return_value=backend), \
             patch("runtime_federation.TursoGroupReader") as legacy, \
             patch("runtime_federation.request_graph_client", return_value=Mock()):
            federation = _configured_reader(CATALOG, Mock(),
                                             {"REPO_SEARCH_LEXICAL_BACKEND": "postgres"}, "duckdb")
            selected = request_federation(federation, {}, [])
            self.assertEqual(selected.lexical_backend, "postgres")
            self.assertIs(selected.catalog_search, backend.search_catalog)
            self.assertIs(selected.search_connection_factory, backend.open)
            legacy.assert_not_called()
        with self.assertRaises(RepoSearchError):
            _configured_reader(CATALOG, Mock(), {"REPO_SEARCH_LEXICAL_BACKEND": "invalid"}, "duckdb")

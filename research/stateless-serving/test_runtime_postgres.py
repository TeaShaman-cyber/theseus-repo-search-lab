"""Operator selection and strict endpoint contract without cloud I/O."""
import unittest
from dataclasses import replace
from unittest.mock import Mock, patch

from runtime_postgres import configured_postgres, connection_options
from test_runtime_federation import CATALOG, ITEM

from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.pg_generation import generation_id, generation_schema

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

    def test_dsn_alone_configures_dynamic_reader(self):
        env = {"REPO_SEARCH_POSTGRES_READ_DSN": DSN}
        with patch("runtime_postgres.build_reader") as build:
            self.assertIs(configured_postgres(CATALOG, env), build.return_value)
            self.assertEqual(build.call_args.args, (CATALOG, connection_options(DSN)))

    def test_pressure_policy_strict_explicit_period_and_no_implicit_fallback(self):
        from datetime import UTC, datetime

        from pg_reader.pressure import parse_pressure
        now = datetime(2026,12,11,tzinfo=UTC)
        good = '{"until":"2027-01-01T00:00:00Z","blocked":["05","10"],"scoped_only":["02"]}'
        policy = parse_pressure(good, now=now)
        self.assertEqual(policy.blocked, frozenset({"shard-05", "shard-10"}))
        self.assertEqual(policy.scoped_only, frozenset({"shard-02"}))
        self.assertIsNone(parse_pressure(good, now=datetime(2027,1,1,tzinfo=UTC)))
        self.assertIsNone(parse_pressure(None, now=now))
        for bad in ("", "{}", good + " "*1024, good.replace('"05"','"01"'), good.replace('"10"','"05"'),
                    good.replace('"02"','"05"'), good.replace('"02"','2'),
                    good.replace('Z',''), good.replace('2027-01-01','2028-01-01'),
                    good.replace('"blocked":','"extra":'), good.replace('"02"','"99"'),
                    good.replace('"until":','"until":"2027-01-01T00:00:00Z","until":')):
            with self.subTest(bad=bad), self.assertRaises(RepoSearchError):
                parse_pressure(bad, now=now)

    def test_operator_policy_bound_to_gateway_only(self):
        from pg_reader.pressure import ReadPressure
        env = {"REPO_SEARCH_POSTGRES_READ_DSN": DSN, "REPO_SEARCH_POSTGRES_READ_PRESSURE": "fixture"}
        policy = ReadPressure(frozenset({"shard-05"}),frozenset())
        with patch("runtime_postgres.parse_pressure",return_value=policy), patch("runtime_postgres.build_reader") as build:
            self.assertIs(configured_postgres(CATALOG,env),build.return_value)
            self.assertEqual(build.call_args.kwargs, {"pressure":policy})
            with self.assertRaises(RepoSearchError):
                configured_postgres(CATALOG,{**env,"REPO_SEARCH_POSTGRES_READ_DSN_02":DSN.replace("ep-fixture-pooler","ep-second")})

    def test_additional_shard_is_configuration_not_corpus_map(self):
        second = DSN.replace("ep-fixture-pooler", "ep-second")
        with patch("runtime_postgres.build_shard_reader") as build:
            self.assertIs(configured_postgres(CATALOG, {
                "REPO_SEARCH_POSTGRES_READ_DSN": DSN,
                "REPO_SEARCH_POSTGRES_READ_DSN_02": second,
            }), build.return_value)
            self.assertEqual(build.call_args.args,
                             (CATALOG, (connection_options(DSN), connection_options(second))))

    def test_invalid_or_duplicate_additional_shards_rejected(self):
        for suffix, dsn in (("02", DSN), ("02", ""), ("99", DSN),
                            ("01", DSN), ("bad", DSN)):
            with self.subTest(suffix=suffix), self.assertRaises(RepoSearchError):
                configured_postgres(CATALOG, {"REPO_SEARCH_POSTGRES_READ_DSN": DSN,
                    "REPO_SEARCH_POSTGRES_READ_DSN_" + suffix: dsn})

    def test_cross_shard_discovery_and_ambiguous_generation(self):
        from runtime_postgres import merge_shard_pins
        self.assertEqual(merge_shard_pins([
            ({"sample": "a"*64}, frozenset()),
            ({"second": "b"*64}, frozenset()),
        ]), ({"sample": "a"*64, "second": "b"*64}, frozenset(),
             {"sample": 0, "second": 1}))
        self.assertEqual(merge_shard_pins([
            ({"sample": "a"*64}, frozenset()),
            ({"sample": "a"*64, "second": "b"*64}, frozenset()),
        ]), ({"second": "b"*64}, frozenset({"sample"}), {"second": 1}))
        self.assertEqual(merge_shard_pins([
            ({"sample": "a"*64}, frozenset()),
            ({}, frozenset({"sample"})),
        ]), ({}, frozenset({"sample"}), {}))

    def test_static_map_is_not_a_steady_state_configuration(self):
        env = {"REPO_SEARCH_POSTGRES_READ_DSN": DSN,
               "REPO_SEARCH_POSTGRES_GENERATIONS": '{"sample":"' + "d"*64 + '"}'}
        with patch("runtime_postgres.build_reader") as build, self.assertRaises(RepoSearchError):
            configured_postgres(CATALOG, env)
        build.assert_not_called()

    @staticmethod
    def receipt(item, layout="d"*64):
        manifest = {"profile": "repo-search-postings-generation-v1",
                    "source_id": item.source_id, "artifact_identity": item.artifact_identity,
                    "split_pin": item.split_projection_sha256, "layout_sha256": layout,
                    "files": {name + ".csv": {"bytes": 1, "sha256": "0"*64}
                              for name in ("meta", "nodes", "sources", "lengths", "postings")}}
        identity = generation_id(manifest)
        return (generation_schema(identity), identity, manifest, "VERIFIED")

    def test_data_only_addition_and_replacement(self):
        from runtime_postgres import select_generation_pins

        second = replace(ITEM, source_id="second", artifact_identity="e"*64)
        expanded = replace(CATALOG, corpora=(ITEM, second))
        old = self.receipt(ITEM)
        added = self.receipt(second)
        self.assertEqual(select_generation_pins(CATALOG, [old, added]),
                         ({"sample": old[1]}, frozenset()))
        self.assertEqual(select_generation_pins(expanded, [old, added]),
                         ({"sample": old[1], "second": added[1]}, frozenset()))
        updated = replace(ITEM, artifact_identity="f"*64, split_projection_sha256="1"*64)
        refreshed = replace(expanded, corpora=(updated, second))
        self.assertEqual(select_generation_pins(refreshed, [old, added]),
                         ({"second": added[1]}, frozenset()))
        new = self.receipt(updated)
        self.assertEqual(select_generation_pins(refreshed, [old, new, added]),
                         ({"sample": new[1], "second": added[1]}, frozenset()))

    def test_multiple_matching_generations_are_not_selected(self):
        from runtime_postgres import select_generation_pins

        second = replace(ITEM, source_id="second")
        expanded = replace(CATALOG, corpora=(ITEM, second))
        added = self.receipt(second)
        self.assertEqual(select_generation_pins(expanded, [
            self.receipt(ITEM), self.receipt(ITEM, "e"*64), added]),
            ({"second": added[1]}, frozenset({"sample"})))

    def test_invalid_receipt_cannot_be_selected(self):
        from runtime_postgres import select_generation_pins

        schema, identity, manifest, _ = self.receipt(ITEM)
        for row in ((schema, identity, manifest, "LOADING"),
                    (generation_schema("f"*64), identity, manifest, "VERIFIED"),
                    (schema, identity, {**manifest, "layout_sha256": "f"*64}, "VERIFIED")):
            with self.subTest(row=row), self.assertRaisesRegex(RepoSearchError, "receipt"):
                select_generation_pins(CATALOG, [row])
        invalid = {**manifest, "files": {}}
        invalid_id = generation_id(invalid)
        with self.assertRaisesRegex(RepoSearchError, "receipt"):
            select_generation_pins(CATALOG, [(generation_schema(invalid_id), invalid_id, invalid, "VERIFIED")])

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

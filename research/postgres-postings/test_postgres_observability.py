"""Synthetic transient and permanent failures on the read-only request path."""
import unittest
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from unittest.mock import patch

import psycopg
from pg_reader.federated_reader import PostgresFederatedReader
from pg_reader.observations import ReadBudget, capture_postgres, pg_failure

from theseus_repo_search.accepted_catalog import AcceptedCatalog, AcceptedCorpus
from theseus_repo_search.errors import RepoSearchError

ITEM = AcceptedCorpus("sample", "tag", "asset", "receipt", "descriptor",
                      "a"*64, "b"*64, split_projection_sha256="c"*64)
CATALOG = AcceptedCatalog("theseus.repo-search.accepted-catalog.v1", "owner/repo", (ITEM,))
SECOND = replace(ITEM, source_id="second")
THIRD = replace(ITEM, source_id="third")
CAT = replace(CATALOG, corpora=(ITEM, SECOND, THIRD))
PINS = {i.source_id: str(n)*64 for n, i in enumerate(CAT.corpora, 1)}
LOCATIONS = {"sample": "shard-02", "second": "shard-02", "third": "shard-01"}


@contextmanager
def connection(_):
    yield object()


class PostgresObservabilityTests(unittest.TestCase):
    def reader(self):
        return PostgresFederatedReader(CAT, PINS, connection, locations=LOCATIONS)

    def test_operator_pressure_preserves_roster_and_never_opens_vetoed_corpora(self):
        from pg_reader.pressure import ReadPressure

        calls = []
        @contextmanager
        def connect(item):
            calls.append(item.source_id)
            yield object()
        reader = PostgresFederatedReader(CAT, PINS, connect,
            locations={**LOCATIONS, "second": "shard-05"},
            pressure=ReadPressure(frozenset({"shard-05"}), frozenset({"shard-02"})))
        with capture_postgres() as capture, patch("pg_reader.federated_reader.search_generation", return_value=[]):
            broad = reader.search_catalog(CAT, query="x")
            scoped = reader.search_catalog(CAT, query="x", source_id="sample")
            denied = reader.search_catalog(CAT, query="x", source_id="second")
            with self.assertRaises(RepoSearchError) as caught, reader.open(SECOND):
                self.fail("vetoed context must not open")
        self.assertEqual(caught.exception.transport_class, "SHARD_PRESSURE_VETO")
        with self.assertRaises(RepoSearchError) as broad_error, reader.open(ITEM, scoped=False):
            self.fail("broad overlap must not open a scoped-only shard")
        self.assertEqual(broad_error.exception.transport_class, "SHARD_PRESSURE_SCOPED_ONLY")
        self.assertEqual(broad.searched_corpora, 1)
        self.assertEqual({r.source_id for r in broad.unavailable_corpora}, {"sample", "second"})
        self.assertEqual(scoped.searched_corpora, 1)
        self.assertEqual(denied.searched_corpora, 0)
        self.assertEqual(calls, ["third", "sample"])
        receipt = capture.receipt()
        self.assertEqual(receipt["retry_count"], 0)
        self.assertEqual(receipt["skipped"], 4)
        self.assertEqual({a["error_class"] for a in receipt["attempts"] if a["outcome"]=="SKIPPED"},
                         {"SHARD_PRESSURE_VETO", "SHARD_PRESSURE_SCOPED_ONLY"})

    def test_explicit_context_remains_admitted_on_scoped_only_shard(self):
        from pg_reader.pressure import ReadPressure

        reader = PostgresFederatedReader(CAT, PINS, connection, locations=LOCATIONS,
            pressure=ReadPressure(frozenset(), frozenset({"shard-02"})))
        with patch("pg_reader.federated_reader.open_generation",
                   return_value=nullcontext((object(), None))) as opened:
            with reader.open(ITEM) as context_reader:
                self.assertIsNotNone(context_reader)
            opened.assert_called_once()

    def test_active_pressure_unknown_placement_fails_closed(self):
        from pg_reader.pressure import ReadPressure

        reader = PostgresFederatedReader(CAT, PINS, connection,
            pressure=ReadPressure(frozenset({"shard-05"}), frozenset()))
        with capture_postgres() as capture, patch("pg_reader.federated_reader.search_generation") as search:
            result = reader.search_catalog(CAT, query="x", source_id="sample")
            search.assert_not_called()
        self.assertEqual(result.searched_corpora, 0)
        self.assertEqual(capture.receipt()["attempts"][0]["error_class"], "SHARD_PRESSURE_UNKNOWN")

    def test_timeout_retry_same_generation_and_visible_recovery(self):
        calls = []
        def search(conn, item, identity, *args, **kwargs):
            calls.append((item.source_id, identity))
            if len(calls) == 1:
                raise psycopg.errors.QueryCanceled("canceling statement due to statement timeout")
            return []
        with capture_postgres() as capture, patch("pg_reader.federated_reader.search_generation", search):
            result = self.reader().search_catalog(CAT, query="x", source_id="sample")
        self.assertEqual(result.searched_corpora, 1)
        self.assertEqual(calls, [("sample", PINS["sample"])] * 2)
        receipt = capture.receipt()
        self.assertEqual(receipt["retry_count"], 1)
        self.assertEqual([a["outcome"] for a in receipt["attempts"]], ["ERROR", "OK"])
        self.assertEqual(receipt["attempts"][0]["error_class"], "TIMEOUT")
        self.assertEqual(receipt["attempts"][1]["generation_id"], PINS["sample"])

    def test_one_retry_budget_per_physical_shard_and_healthy_corpus_preserved(self):
        calls = []
        def search(conn, item, identity, *args, **kwargs):
            calls.append(item.source_id)
            if item.source_id != "third":
                raise psycopg.errors.ConnectionFailure("private")
            return []
        with capture_postgres() as capture, patch("pg_reader.federated_reader.search_generation", search):
            result = self.reader().search_catalog(CAT, query="x")
        self.assertEqual(result.searched_corpora, 1)
        self.assertEqual({i.source_id for i in result.unavailable_corpora}, {"sample", "second"})
        self.assertLessEqual(len([s for s in calls if s != "third"]), 3)
        self.assertEqual(capture.receipt()["retry_count"], 1)
        self.assertNotIn("private", str(capture.receipt()))

    def test_auth_integrity_and_unknown_connection_are_not_retried(self):
        for exc in (psycopg.errors.InvalidPassword("private"), psycopg.OperationalError("private"),
                    RepoSearchError("BLOCKED_PROJECTION_INTEGRITY", "private")):
            with self.subTest(exc=type(exc)), capture_postgres() as capture, \
                    patch("pg_reader.federated_reader.search_generation", side_effect=exc) as search:
                result = self.reader().search_catalog(CAT, query="x", source_id="sample")
                self.assertEqual(result.searched_corpora, 0)
                search.assert_called_once()
                self.assertEqual(capture.receipt()["retry_count"], 0)

    def test_deadline_denies_retry_without_sleep(self):
        clock = [0.0]
        budget = ReadBudget(clock=lambda: clock[0])
        clock[0] = 20.0
        self.assertFalse(budget.claim_retry("shard-02", pg_failure(psycopg.errors.QueryCanceled("statement timeout"), "QUERY")))
        clock[0] = 23.0
        self.assertFalse(budget.may_start("shard-02"))

    def test_inventory_failure_is_shared_and_distinct(self):
        def discover():
            raise psycopg.errors.ConnectionFailure("private")
        with capture_postgres() as capture, patch("pg_reader.federated_reader.search_generation") as search:
            result = PostgresFederatedReader(CAT, None, connection, discover=discover).search_catalog(CAT, query="x")
        self.assertEqual(result.searched_corpora, 0)
        search.assert_not_called()
        receipt = capture.receipt()
        self.assertEqual(receipt["started"], 1)
        self.assertEqual(receipt["skipped"], 3)
        self.assertEqual(receipt["attempts"][0]["stage"], "INVENTORY")
        self.assertEqual(receipt["attempts"][0]["shard_id"], "gateway")

    def test_unknown_placement_never_guesses_or_retries(self):
        with capture_postgres() as capture, patch("pg_reader.federated_reader.search_generation",
                side_effect=psycopg.errors.QueryCanceled("statement timeout")) as search:
            reader = PostgresFederatedReader(CAT, PINS, connection)
            reader.search_catalog(CAT, query="x", source_id="sample")
        search.assert_called_once()
        self.assertEqual(capture.receipt()["attempts"][0]["shard_id"], "unknown")

    def test_physical_placement_from_actual_relation_metadata(self):
        from runtime_postgres import physical_locations

        from theseus_repo_search.pg_generation import TABLES, generation_schema
        rows = [(generation_schema(PINS["sample"]), table, "f", "repo_search_shard_10") for table in TABLES]
        rows += [(generation_schema(PINS["third"]), table, "r", None) for table in TABLES]
        self.assertEqual(physical_locations(PINS, rows), {"sample": "shard-10", "third": "shard-01"})
        rows[0] = (rows[0][0], rows[0][1], "f", "repo_search_shard_09")
        self.assertEqual(physical_locations(PINS, rows), {"third": "shard-01"})

    def test_gateway_connect_failure_shares_one_budget_across_physical_shards(self):
        calls = []
        @contextmanager
        def failed(item):
            calls.append(item.source_id)
            raise pg_failure(psycopg.errors.ConnectionFailure(), "CONNECT")
            yield
        with capture_postgres() as capture:
            reader = PostgresFederatedReader(CAT, PINS, failed, locations=LOCATIONS, gateway_connect=True)
            result = reader.search_catalog(CAT, query="x")
        self.assertEqual(result.searched_corpora, 0)
        self.assertEqual(len(result.unavailable_corpora), 3)
        self.assertLessEqual(len(calls), 4)
        self.assertEqual(capture.receipt()["retry_count"], 1)
        self.assertTrue(all(a["connection_scope"] == "gateway" for a in capture.receipt()["attempts"]
                            if a["outcome"] == "ERROR"))

    def test_budget_is_shared_across_searches_in_same_request(self):
        with capture_postgres() as capture, patch("pg_reader.federated_reader.search_generation",
                side_effect=psycopg.errors.QueryCanceled("statement timeout")) as search:
            reader = self.reader()
            reader.search_catalog(CAT, query="x", source_id="sample")
            reader.search_catalog(CAT, query="x", source_id="second")
        self.assertEqual(search.call_count, 3)
        self.assertEqual(capture.receipt()["retry_count"], 1)

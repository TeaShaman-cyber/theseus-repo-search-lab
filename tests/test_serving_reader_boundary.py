"""Research branch: separate retrieval from platform authorization."""
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import test_retrieval
from test_http_response_contract import kusto_frames

from theseus_repo_search.accepted_catalog import AcceptedCatalog, AcceptedCorpus
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.kusto_query import KustoQueryClient
from theseus_repo_search.retrieval import search
from theseus_repo_search.turso_query import (
    ReadConnection,
    search_reader_catalog,
    verify_corpus_connection,
)


class ServingReaderTests(unittest.TestCase):
    def item(self, source, pin=None):
        return AcceptedCorpus(source, "tag", "asset", "receipt", "descriptor",
                              "a"*64, "b"*64, split_projection_sha256=pin)

    def test_explicit_reader_preserves_retrieval_and_partial_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            db, _ = test_retrieval.RetrievalTests().build_db(Path(tmp))
            good, missing = self.item("good"), self.item("missing")
            catalog = AcceptedCatalog("theseus.repo-search.accepted-catalog.v1",
                                      "owner/repo", (good, missing))
            with sqlite3.connect(db) as local:
                local.execute("INSERT OR REPLACE INTO meta VALUES ('artifact_identity', ?)", (good.artifact_identity,))
                local.commit()

            class QueryOnly:
                def query_rows(self, host, token, sql, args=()):
                    with sqlite3.connect(db) as conn:
                        return conn.execute(sql, args).fetchall()

            def reader(item):
                if item == missing:
                    raise RepoSearchError("UNAVAILABLE_TURSO_CORPUS", "reader not configured")
                return ReadConnection(QueryOnly(), "fixture.invalid", "synthetic-read")

            actual = search_reader_catalog(catalog, reader, query="moment", limit=3)
            self.assertEqual(actual.searched_corpora, 1)
            self.assertEqual([x.hit for x in actual.hits], search(db, "moment", limit=3))
            self.assertEqual([x.source_id for x in actual.unavailable_corpora], ["missing"])
            snapshot = search_reader_catalog(catalog, reader, query="moment", limit=1,
                                             snapshot_budget=3)
            self.assertEqual(snapshot.hits, actual.hits)
            self.assertEqual(snapshot.unavailable_corpora, actual.unavailable_corpora)
            self.assertEqual(snapshot.candidate_limit_per_corpus, 3)


    def test_explicit_reader_still_checks_split_pin(self):
        item = self.item("good", "c"*64)
        client = Mock(spec=["query_rows"])
        client.query_rows.return_value = [
            ("artifact_identity", item.artifact_identity),
            ("projection_profile", "repo-search-split-v1"), ("split_projection_sha256", "d"*64),
        ]
        with self.assertRaisesRegex(RepoSearchError, "receipt"):
            verify_corpus_connection(item, ReadConnection(client, "fixture.invalid", "synthetic-read"))
        self.assertEqual(client.query_rows.call_count, 1)

    def test_explicit_reader_wrong_identity_stops_before_retrieval(self):
        item = self.item("good")
        catalog = AcceptedCatalog("theseus.repo-search.accepted-catalog.v1", "owner/repo", (item,))
        client = Mock(spec=["query_rows"])
        client.query_rows.return_value = [("wrong",)]
        result = search_reader_catalog(catalog, lambda _: ReadConnection(client, "fixture.invalid", "synthetic-read"),
                                       query="moment", limit=3)
        self.assertEqual(result.searched_corpora, 0)
        self.assertEqual(result.unavailable_corpora[0].code, "TURSO_DATABASE_IDENTITY_MISMATCH")
        self.assertEqual(client.query_rows.call_count, 1)

    def test_kusto_reader_uses_existing_query_contract_without_azure_cli(self):
        import io
        import json
        with patch("subprocess.check_output", side_effect=AssertionError("operator CLI not allowed")), \
             patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps(kusto_frames()).encode())):
            client = KustoQueryClient("https://cluster.region.kusto.windows.net", "db",
                                      token="synthetic-read")
            self.assertEqual(client.query("print n=1"), [[1]])

    def test_kusto_missing_reader_fails_closed(self):
        with self.assertRaises(RepoSearchError):
            KustoQueryClient("https://cluster.region.kusto.windows.net", "db", token="")

    def test_transport_failure_reports_actual_stage_without_changing_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            db, _ = test_retrieval.RetrievalTests().build_db(Path(tmp))
            item = self.item("fixture")
            catalog = AcceptedCatalog("theseus.repo-search.accepted-catalog.v1",
                                      "owner/repo", (item,))
            with sqlite3.connect(db) as local:
                local.execute("INSERT OR REPLACE INTO meta VALUES ('artifact_identity', ?)",
                              (item.artifact_identity,))
            for sql_fragment, stage in (
                ("key='artifact_identity'", "CONNECT_IDENTITY"),
                ("SELECT key, value FROM meta", "PROVENANCE"),
                ("FROM nodes WHERE id = ?", "EXACT_LOOKUP"),
                ("sources_fts MATCH", "FTS_MATCH_RANK"),
                ("FROM nodes WHERE name IN", "BIND_HITS"),
            ):
                with self.subTest(stage=stage):
                    class QueryOnly:
                        def __init__(self, fragment):
                            self.fragment = fragment

                        def query_rows(self, host, token, sql, args=()):
                            if self.fragment in sql:
                                raise RepoSearchError("TURSO_HTTP_ERROR", "Turso transport failure",
                                                      transport_class="TIMEOUT")
                            with sqlite3.connect(db) as conn:
                                return conn.execute(sql, args).fetchall()
                    result = search_reader_catalog(
                        catalog, lambda _, fragment=sql_fragment: ReadConnection(QueryOnly(fragment), "fixture.invalid", "synthetic-read"),
                        query="moment", limit=3)
                    self.assertEqual(result.searched_corpora, 0)
                    failure = result.unavailable_corpora[0]
                    self.assertEqual(failure.transport_class, "TIMEOUT")
                    self.assertEqual(failure.failure_stage, stage)
                    self.assertGreaterEqual(failure.stage_elapsed_ms, 0)
                    self.assertLessEqual(failure.stage_elapsed_ms, failure.elapsed_ms)

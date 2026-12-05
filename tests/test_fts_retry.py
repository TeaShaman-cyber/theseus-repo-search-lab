"""Retry only the known slow immutable-corpus FTS read; never rerun a search."""
import sqlite3
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import test_retrieval

from theseus_repo_search.accepted_catalog import AcceptedCatalog, AcceptedCorpus
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.retrieval import search
from theseus_repo_search.turso_query import ReadConnection, search_reader_catalog


class FtsRetryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db, _ = test_retrieval.RetrievalTests().build_db(Path(tmp.name))
        self.item = AcceptedCorpus("poincare-proof-endpoints", "tag", "asset", "receipt", "descriptor",
                                   "a"*64, "b"*64)
        with sqlite3.connect(self.db) as conn:
            conn.execute("INSERT OR REPLACE INTO meta VALUES ('artifact_identity', ?)", (self.item.artifact_identity,))

    def run_search(self, failures, *, source=None, enabled=True, fragment="sources_fts MATCH"):
        item = replace(self.item, source_id=source) if source else self.item
        catalog = AcceptedCatalog("theseus.repo-search.accepted-catalog.v1", "owner/repo", (item,))
        calls = []
        remaining = iter(failures)
        db = self.db

        class Reader:
            def query_rows(self, host, token, sql, args=()):
                calls.append((sql, args))
                if fragment in sql:
                    failure = next(remaining, None)
                    if failure:
                        raise failure
                with sqlite3.connect(db) as conn:
                    return conn.execute(sql, args).fetchall()

        result = search_reader_catalog(catalog, lambda _: ReadConnection(Reader(), "fixture.invalid", "fixture"),
                                       query="moment", limit=3, retry_timeout=enabled)
        return result, calls

    def timeout(self):
        return RepoSearchError("TURSO_HTTP_ERROR", "PRIVATE", transport_class="TIMEOUT")

    def test_recovered_preserves_exact_hits_and_only_repeats_fts(self):
        baseline, normal = self.run_search([])
        actual, calls = self.run_search([self.timeout()])
        self.assertEqual([h.hit for h in actual.hits], search(self.db, "moment", limit=3))
        self.assertEqual(actual.hits, baseline.hits)
        self.assertEqual(actual.searched_corpora, 1)
        index = next(i for i, (sql, _) in enumerate(normal) if "sources_fts MATCH" in sql)
        self.assertEqual(calls, [*normal[:index], normal[index], *normal[index:]])
        self.assertEqual(actual.lexical_retry.outcome, "RECOVERED")
        self.assertEqual(actual.lexical_retry.first_transport_class, "TIMEOUT")
        self.assertIsNone(baseline.lexical_retry)

    def test_second_timeout_preserves_failure_and_does_not_retry_again(self):
        result, calls = self.run_search([self.timeout(), self.timeout(), self.timeout()])
        self.assertEqual(sum("sources_fts MATCH" in sql for sql, _ in calls), 2)
        self.assertEqual(result.searched_corpora, 0)
        self.assertEqual(result.unavailable_corpora[0].failure_stage, "FTS_MATCH_RANK")
        self.assertEqual(result.lexical_retry.outcome, "FAILED")
        self.assertEqual(result.lexical_retry.second_transport_class, "TIMEOUT")

    def test_scope_disabled_and_other_failures_are_not_retried(self):
        for error, options in (
            (self.timeout(), {"enabled": False}),
            (self.timeout(), {"source": "other"}),
            (self.timeout(), {"fragment": "key='artifact_identity'"}),
            (RepoSearchError("UNAVAILABLE_TURSO_AUTH", "PRIVATE", transport_class="HTTP_AUTH", http_status=401), {}),
            (RepoSearchError("TURSO_HTTP_ERROR", "PRIVATE", transport_class="HTTP_RATE_LIMIT", http_status=429), {}),
            (RepoSearchError("TURSO_SQL_ERROR", "PRIVATE"), {}),
        ):
            with self.subTest(options=options, code=error.code):
                result, calls = self.run_search([error], **options)
                self.assertEqual(result.searched_corpora, 0)
                self.assertIsNone(result.lexical_retry)
                self.assertEqual(len(calls), len(set(calls)))

    def test_recovered_retry_is_visible_in_public_payload(self):
        from argparse import Namespace

        from theseus_repo_search.cli import _multicorpus_payload
        result, _ = self.run_search([self.timeout()])
        catalog = AcceptedCatalog("theseus.repo-search.accepted-catalog.v1", "owner/repo", (self.item,))
        payload = _multicorpus_payload(Namespace(query="moment", mode="discovery", limit=3,
                                              source_id=self.item.source_id), result, catalog=catalog)
        self.assertEqual(payload["lexical_retry"]["outcome"], "RECOVERED")
        self.assertEqual(payload["unavailable_corpora"], 0)
        self.assertNotIn("PRIVATE", str(payload["lexical_retry"]))

    def test_expired_admission_budget_does_not_retry(self):
        from theseus_repo_search.fts_retry import FtsRetry
        retry = FtsRetry(deadline=0)
        calls = []
        def fail():
            calls.append(1)
            raise self.timeout()
        with self.assertRaises(RepoSearchError):
            retry.execute(fail)
        self.assertEqual(calls, [1])
        self.assertIsNone(retry.receipt)
